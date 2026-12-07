"""Settlement audit, disclosure check, cover continuity; plus alerts, post-hospitalisation bills and duplicates."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import samples
from app.alerts import build_alerts
from app.analyzer.settlement import audit_settlement, classify, parse_settlement
from app.complaints.drafter import draft
from app.engine.continuity import plan_continuity
from app.engine.disclosure import check_disclosure, medicine_condition
from app.extraction.bills import parse_bill_text
from app.main import app
from app.models import (ClaimInput, ComplaintData, ContinuityInput, DisclosureInput, DraftInput, Member,
                        MemberCondition, SavedPolicy, SettlementAuditInput, SettlementDeduction)
from app.products.plans import default_plans
from app.rules import all_rules, rule_for
from tests.factories import policy

TODAY = date(2026, 11, 3)
PLANS = {p.id: p for p in default_plans()}


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


# ---------------------------------------------------------------- settlement audit

def sample_claim(**overrides) -> ClaimInput:
    base = dict(admission_date=date(2026, 9, 11), patient_age=45, diagnosis="appendicitis", room_days=3,
                items=parse_bill_text(samples.SAMPLE_BILL).items)
    base.update(overrides)
    return ClaimInput(**base)


def audit(deductions, paid, claimed=153_900, terms=None, **claim):
    return audit_settlement(SettlementAuditInput(terms=terms or samples.sample_terms(), claim=sample_claim(**claim),
                                                 paid_amount=paid, claimed_amount=claimed, deductions=deductions))


def by_desc(result, text):
    return [c for c in result.checks if text in c.description]


def test_parse_the_sample_deduction_sheet():
    p = parse_settlement(samples.SAMPLE_SETTLEMENT)
    assert p.claimed_amount == 153_900 and p.paid_amount == 107_967 and p.claim_number == "SAMPLE-CL-7781"
    assert len(p.deductions) == 13 and not p.warnings
    first = p.deductions[0]
    assert (first.description, first.billed, first.amount) == ("Room Rent - Single AC Room", 18_000, 3_000)
    assert first.reason.startswith("Room rent exceeds")
    assert sum(d.amount for d in p.deductions) == 43_933
    assert any("Total deductions" in s for s in p.skipped)  # totals are not deductions


def test_parse_free_text_letter_does_not_read_non_payable_as_paid():
    p = parse_settlement(samples.SAMPLE_PARTIAL_LETTER)
    assert p.claimed_amount == 153_900 and p.paid_amount == 112_400
    assert [d.amount for d in p.deductions] == [26_400, 2_200, 12_900]


def test_parse_pipe_table_and_missing_amounts():
    text = ("Claim No: AB-1234\nBill amount: Rs 50,000\nAmount paid: Rs 41,000\n"
            "Item | Deducted | Remarks\nPharmacy | 4,000 | proportionate deduction\nOthers | 5,000 | as per policy terms")
    p = parse_settlement(text)
    assert p.claimed_amount == 50_000 and p.paid_amount == 41_000
    assert [(d.description, d.amount, d.reason) for d in p.deductions] == [
        ("Pharmacy", 4_000, "proportionate deduction"), ("Others", 5_000, "as per policy terms")]
    empty = parse_settlement("Dear Sir, your claim has been processed.")
    assert empty.deductions == [] and len(empty.warnings) == 2


def test_classify_reasons():
    assert classify("Proportionate deduction on all charges including ICU as room rent exceeded the eligible limit") == "proportionate"
    assert classify("Room rent exceeds eligible limit") == "room_rent"
    assert classify("ICU charges above limit") == "icu"
    assert classify("Co-payment 10%") == "copay"
    assert classify("Reasonable and customary charges") == "reasonable_customary"
    assert classify("Non-medical items") == "non_payable"
    assert classify("As per policy terms and conditions") == "no_reason"
    assert classify("Not related to the ailment") == "not_related"


def test_audit_of_the_sample_settlement():
    p = parse_settlement(samples.SAMPLE_SETTLEMENT)
    r = audit(p.deductions, p.paid_amount)
    assert r.expected.insurer_pays == pytest.approx(134_033.33)
    assert r.shortfall == pytest.approx(26_066.33)
    assert r.likely_wrong == pytest.approx(11_167) and r.questionable == pytest.approx(14_900)
    # Every rupee of the shortfall is either wrong or needs justifying.
    assert r.likely_wrong + r.questionable == pytest.approx(r.shortfall, abs=1)
    pharmacy = by_desc(r, "Pharmacy")[0]
    assert pharmacy.verdict == "likely_wrong" and pharmacy.allowed == 0 and "PROP-01" in pharmacy.rule_ids
    assert by_desc(r, "Surgical Consumables")[0].verdict == "likely_wrong"
    assert by_desc(r, "Nursing")[0].verdict == "valid"
    surgeon = by_desc(r, "Surgeon Fees")
    assert [c.verdict for c in surgeon] == ["valid", "questionable"] and surgeon[1].rule_ids == ["RC-DEF", "REASONS-01"]
    kit = by_desc(r, "Admission Kit")[0]
    assert kit.verdict == "valid" and "hospital" in kit.what_to_do  # List II: ask the hospital, not the insurer
    gap = by_desc(r, "not explained")[0]
    assert gap.verdict == "questionable" and gap.at_stake == 2_000
    assert r.analysis.case_strength == "strong"
    assert len([f for f in r.analysis.findings if f.verdict == "likely_wrong"]) == 3


def test_general_proportionate_cut_is_compared_with_the_whole_allowance():
    p = parse_settlement(samples.SAMPLE_PARTIAL_LETTER)
    r = audit(p.deductions, p.paid_amount)
    prop = r.checks[0]
    assert prop.code == "proportionate" and prop.verdict == "likely_wrong"
    assert prop.allowed == pytest.approx(17_666.66, abs=1) and prop.at_stake == pytest.approx(8_733.34, abs=1)
    assert "Pharmacy" in prop.explanation
    assert r.checks[1].verdict == "valid"  # the non-payable items match IRDAI's lists
    assert r.unexplained == 0


def test_no_room_limit_means_no_proportionate_cut():
    terms = samples.sample_terms().model_copy(update={"room_rent_waiver": True})
    r = audit([SettlementDeduction(description="Nursing Charges", amount=1_000, reason="Proportionate deduction")],
              paid=152_900 - 2_200, terms=terms)
    c = r.checks[0]
    assert c.verdict == "likely_wrong" and "room-rent waiver" in c.explanation


def test_copay_checks_and_unexplained_amount_absorbed_by_copay():
    terms = samples.sample_terms().model_copy(update={"copay_percent": 10})
    expected = audit([], paid=0, terms=terms).expected
    copay = next(s.deducted for s in expected.steps if s.name == "Co-pay")
    listed_lines = 3_000 + 14_666.67 + 2_200
    # The insurer cut the correct line amounts and the co-pay without listing it: nothing to challenge.
    r = audit([SettlementDeduction(description="Room Rent - Single AC Room", amount=3_000, reason="room rent limit"),
               SettlementDeduction(description="Proportionate deduction on nursing, doctor and OT", amount=14_666.67,
                                   reason="Proportionate deduction"),
               SettlementDeduction(description="Non-payable items (gloves, admission kit, registration, attendant food)",
                                   amount=2_200, reason="Non-payable items")],
              paid=round(153_900 - listed_lines - copay, 2), terms=terms)
    assert all(c.verdict == "valid" for c in r.checks), [(c.description, c.verdict) for c in r.checks]
    assert any("co-pay" in n.text for n in r.notes)
    # A co-pay above the policy's 10% is likely wrong.
    over = audit([SettlementDeduction(description="Co-payment", amount=copay + 5_000, reason="co-pay 10%")],
                 paid=0, terms=terms)
    assert over.checks[0].verdict == "likely_wrong" and over.checks[0].at_stake == pytest.approx(5_000, abs=1)
    none = audit([SettlementDeduction(description="Co-payment", amount=5_000, reason="co-pay")], paid=0)
    assert none.checks[0].verdict == "likely_wrong" and "no co-pay" in none.checks[0].explanation


def test_line_level_amounts_to_ask_back_are_after_copay():
    terms = samples.sample_terms().model_copy(update={"copay_percent": 20})
    r = audit([SettlementDeduction(description="Pharmacy - Medicines", amount=5_000, reason="Proportionate deduction")],
              paid=100_000, terms=terms)
    assert r.checks[0].at_stake == pytest.approx(4_000)


def test_unverifiable_reasons_are_questionable_and_documents_are_wrong():
    r = audit([SettlementDeduction(description="Pharmacy - Medicines", amount=1_000, reason="Not related to the ailment"),
               SettlementDeduction(description="X-Ray Chest PA", amount=1_200, reason="Documents not submitted"),
               SettlementDeduction(description="Laboratory Investigations", amount=500, reason="")],
              paid=100_000)
    assert [c.verdict for c in r.checks[:3]] == ["questionable", "likely_wrong", "questionable"]
    assert r.checks[1].rule_ids == ["DOCS-01"] and r.checks[2].code == "no_reason"


def test_audit_api_and_complaint_handoff(client):
    p = client.post("/api/settlement/parse", json={"text": samples.SAMPLE_SETTLEMENT}).json()
    body = {"terms": client.get("/api/samples/policy-terms").json(),
            "claim": sample_claim().model_dump(mode="json"),
            "paid_amount": p["paid_amount"], "claimed_amount": p["claimed_amount"], "deductions": p["deductions"]}
    r = client.post("/api/settlement/audit", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["likely_wrong"] == pytest.approx(11_167)
    assert client.post("/api/settlement/audit", json=body | {"paid_amount": -1}).status_code == 422
    assert "SAMPLE" in client.get("/api/samples/settlement").json()["text"]
    # The findings go straight into the complaint letters, asking back only the disputed amount.
    letters = draft(DraftInput(complainant_name="A. Sample", insurer="Suraksha", policy_number="SAMPLE/HS/000123",
                               claimed_amount=153_900, paid_amount=107_967,
                               findings=out["analysis"]["findings"],
                               disputed_amount=out["likely_wrong"] + out["questionable"]))
    assert letters.amount_disputed == pytest.approx(26_067)
    assert "Rs 26,067" in letters.insurer_letter and "Pharmacy - Medicines" in letters.insurer_letter


# ---------------------------------------------------------------- disclosure check

def person(name="Ravi", birth=date(1975, 5, 10), facts=(), relation="self"):
    return {"name": name, "relation": relation, "birth_date": birth, "facts": list(facts)}


def test_medicines_point_to_illnesses():
    assert medicine_condition("Tab. Metformin 500 mg") == "diabetes"
    assert medicine_condition("Telmisartan 40") == "hypertension"
    assert medicine_condition("Vitamin D") is None


def test_disclosure_advice_lookback_and_record():
    inp = DisclosureInput(start_date=date(2026, 12, 15), plan_id="essential-care", people=[
        person(facts=[{"kind": "medicine", "name": "Metformin", "since": date(2023, 6, 1)},
                      {"kind": "condition", "name": "jaundice", "since": date(2018, 2, 1), "ongoing": False},
                      {"kind": "condition", "name": "heart attack", "since": date(2015, 1, 1), "ongoing": False},
                      {"kind": "habit", "name": "smoking"}]),
        person("Meera", date(1980, 1, 1), relation="spouse")])
    r = check_disclosure(inp, PLANS["essential-care"], today=TODAY)
    assert r.lookback_months == 36 and r.lookback_from == date(2023, 12, 15)
    adv = {a.name: a for a in r.advice}
    assert adv["Metformin"].declare == "must" and adv["Metformin"].condition == "diabetes" and adv["Metformin"].pre_existing
    assert adv["jaundice"].declare == "should" and adv["jaundice"].pre_existing is False
    assert adv["heart attack"].declare == "must" and adv["heart attack"].pre_existing is False  # forms ask "ever"
    assert adv["smoking"].declare == "must"
    assert any("no illness like diabetes" in w.text for w in r.warnings)
    assert any("Nothing listed for Meera" in w.text for w in r.warnings)
    ravi = r.decisions[0]
    # Diabetes is underwritten even though only the medicine was listed; the old heart attack is reviewed.
    assert ravi.loading_percent == 15 and ravi.decision in ("load", "refer")
    assert r.ped_covered_from == date(2029, 12, 15) and r.moratorium_from == date(2031, 12, 15)
    assert "MUST DECLARE" in r.record and r.record.endswith(r.record_hash) and len(r.record_hash) == 64
    # Same facts, same fingerprint.
    assert check_disclosure(inp, PLANS["essential-care"], today=TODAY).record_hash == r.record_hash


def test_disclosure_lookback_was_48_months_before_april_2024():
    assert rule_for("ped_definition", date(2024, 3, 31)).months == 48
    r = check_disclosure(DisclosureInput(start_date=date(2024, 3, 1), people=[
        person(facts=[{"kind": "condition", "name": "asthma", "since": date(2020, 6, 1), "ongoing": False}])]), today=TODAY)
    assert r.lookback_months == 48 and r.advice[0].pre_existing is True


def test_porting_carries_the_moratorium_and_declines_are_flagged():
    r = check_disclosure(DisclosureInput(start_date=date(2027, 3, 1), via="port", continuous_since=date(2021, 3, 1),
                                         plan_id="essential-care", people=[
                                             person(facts=[{"kind": "condition", "name": "cancer", "since": date(2025, 1, 1)}])]),
                         PLANS["essential-care"], today=TODAY)
    assert r.moratorium_from == date(2026, 3, 1) and r.ped_covered_from == date(2024, 3, 1)
    assert any("PORT-01" in w.rule_ids or "Porting" in c for w in r.warnings for c in r.checklist)
    assert r.decisions[0].decision == "decline" and any("would not accept" in w.text for w in r.warnings)


def test_disclosure_api(client):
    body = {"start_date": "2026-12-15", "plan_id": "essential-care",
            "people": [{"name": "Ravi", "birth_date": "1975-05-10", "facts": [{"kind": "condition", "name": "diabetes"}]}]}
    r = client.post("/api/disclosure", json=body)
    assert r.status_code == 200 and r.json()["advice"][0]["declare"] == "must"
    assert client.post("/api/disclosure", json=body | {"plan_id": "nope"}).status_code == 404
    assert client.post("/api/disclosure", json=body | {"people": []}).status_code == 422


# ---------------------------------------------------------------- cover continuity

def family():
    return [Member(name="Ravi", birth_date=date(1975, 5, 10), conditions=[
        MemberCondition(name="diabetes", since=date(2023, 6, 1)), MemberCondition(name="hypertension", since=date(2017, 1, 1))]),
        Member(name="Meera", relation="spouse", birth_date=date(1978, 8, 1))]


def test_leaving_a_job_compares_convert_buy_now_and_buy_after():
    r = plan_continuity(ContinuityInput(event="leaving_job", on=date(2026, 12, 7), cover_ends=date(2027, 3, 31),
                                        cover_since=date(2019, 7, 1), cover_sum_insured=500_000, people=family(),
                                        plan_id="essential-care", sum_insured=500_000), PLANS["essential-care"])
    assert r.days_left == 114 and r.best == "convert"
    opts = {o.key: o for o in r.options}
    assert set(opts) == {"convert", "buy_now", "buy_after"}
    assert not opts["convert"].uncovered and opts["convert"].decision == "refer" and opts["convert"].premium is None
    # Diabetes began during the group cover, so the conversion treats it as already covered.
    assert any("diabetes" in w.label and "not pre-existing" in w.label for w in opts["convert"].waits)
    diabetes_now = next(w for w in opts["buy_now"].waits if "diabetes" in w.label)
    diabetes_after = next(w for w in opts["buy_after"].waits if "diabetes" in w.label)
    assert diabetes_now.covered_from == date(2029, 12, 7) and diabetes_after.covered_from == date(2030, 4, 1)
    assert diabetes_now.gap and diabetes_after.gap
    assert opts["buy_now"].premium == opts["buy_after"].premium and opts["buy_now"].premium > 0
    assert len(opts["buy_after"].uncovered) > len(opts["buy_now"].uncovered) - 1


def test_porting_keeps_credit_up_to_the_old_cover():
    r = plan_continuity(ContinuityInput(event="porting", on=date(2026, 12, 7), cover_ends=date(2027, 2, 28),
                                        cover_since=date(2021, 3, 1), cover_sum_insured=300_000,
                                        people=[family()[0]], plan_id="family-shield", sum_insured=1_000_000),
                        PLANS["family-shield"])
    port = next(o for o in r.options if o.key == "port")
    assert r.best == "port" and not port.uncovered
    extra = next(w for w in port.waits if "above Rs 3,00,000" in w.label)
    assert not extra.gap  # the credited Rs 3 lakh still covers in the meantime
    fresh = next(o for o in r.options if o.key == "buy_after")
    assert fresh.uncovered


def test_family_facts_follow_the_disclosure_rules(client):
    # The same family as the Protect page example: Metformin read as diabetes; jaundice cleared in 2018 is not
    # pre-existing (outside the look-back and no longer present), so it gets no waiting period.
    fam = [
        {"name": "Ravi", "relation": "self", "birth_date": "1975-05-10", "facts": [
            {"kind": "medicine", "name": "Metformin 500", "since": "2023-06-01", "ongoing": True},
            {"kind": "condition", "name": "hypertension", "since": "2017-01-01", "ongoing": True},
            {"kind": "habit", "name": "smoking, 5 a day", "since": None, "ongoing": True}]},
        {"name": "Meera", "relation": "spouse", "birth_date": "1978-08-01", "facts": [
            {"kind": "condition", "name": "jaundice", "since": "2018-02-01", "ongoing": False}]},
    ]
    body = {"event": "leaving_job", "on": "2026-12-07", "cover_ends": "2027-03-31", "cover_since": "2019-07-01",
            "cover_sum_insured": 500000, "family": fam, "plan_id": "essential-care", "sum_insured": 500000}
    r = client.post("/api/continuity", json=body)
    assert r.status_code == 200, r.text
    labels = [w["label"] for o in r.json()["options"] for w in o["waits"]]
    assert any(label.startswith("Ravi: diabetes") for label in labels)
    assert any(label.startswith("Ravi: hypertension") for label in labels)
    assert not any("jaundice" in label or "smoking" in label or "Metformin" in label for label in labels)
    # The disclosure check agrees on what is pre-existing.
    d = client.post("/api/disclosure", json={"people": fam, "start_date": "2027-04-01"}).json()
    pre = {a["name"] for a in d["advice"] if a["pre_existing"]}
    assert "jaundice" not in pre and "hypertension" in pre
    assert client.post("/api/continuity", json=body | {"family": []}).status_code == 422


def test_retiring_senior_gets_notes(client):
    body = {"event": "retiring", "on": "2026-12-07", "cover_ends": "2026-11-30", "plan_id": "senior-secure",
            "sum_insured": 500000, "people": [{"name": "Asha", "birth_date": "1964-01-01"}]}
    r = client.post("/api/continuity", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["days_left"] < 0 and "ended" in out["headline"]
    assert {o["key"] for o in out["options"]} == {"convert", "buy_after"}  # too late to buy before it ends
    assert any("retiree" in n["text"] for n in out["notes"]) and any("10%" in n["text"] for n in out["notes"])
    assert client.post("/api/continuity", json=body | {"plan_id": "nope"}).status_code == 404
    bad = client.post("/api/continuity", json=body | {"cover_since": "2027-01-01"})
    assert bad.status_code == 400


# ---------------------------------------------------------------- removed features and rules

def test_removed_features_are_gone(client):
    for path in ("/api/vault", "/api/death-claim", "/api/scam-check"):
        assert client.post(path, json={}).status_code in (404, 405)
    ids = {r.id for r in all_rules()}
    assert not ids & {"LIFE-45", "DEATH-TAT", "SPURIOUS-01", "NOMINEE-01"}
    assert {"PED-DEF-36", "PED-DEF-48", "GROUP-MIGRATE", "REASONS-01", "RC-DEF"} <= ids


# ---------------------------------------------------------------- alerts, post-hospitalisation bills, duplicates

def test_alerts():
    saved = SavedPolicy(id=1, name="Health", created_at="", updated_at="",
                        terms=policy(period_start=date(2025, 12, 1), period_end=date(2026, 11, 30),
                                     benefits=[{"key": "health_checkup"}]))
    complaint = ComplaintData(title="Room rent cut", grievance_filed_on=date(2026, 10, 22))
    out = build_alerts([saved], [(1, complaint)], today=TODAY)
    texts = [(a.tab, a.title, a.text) for a in out]
    assert any(t == "policies" and "renewal" in title for t, title, _ in texts)
    assert any(t == "policies" and "Free health check-up" in text for t, _, text in texts)
    assert any(t == "complaints" and "Insurer must resolve" in text for t, _, text in texts)
    assert [a.level for a in out] == sorted((a.level for a in out), key=["bad", "warn", "info", "good"].index)


def test_post_hospitalisation_tracker():
    from app.engine.post_hosp import track
    from app.models import PostHospData
    data = PostHospData(title="Knee surgery", discharge_date=date(2026, 9, 10), post_days=60, bills=[
        {"on": "2026-09-20", "description": "Physiotherapy", "amount": 4000},
        {"on": "2026-10-15", "description": "Medicines", "amount": 2500.5},
        {"on": "2026-11-20", "description": "Late visit", "amount": 900}])
    t = track(1, data, TODAY)
    assert t.window_ends == date(2026, 11, 9) and t.days_left == 6 and t.status == "closing"
    assert t.claimable == 6500.5 and t.outside == ["Late visit (20 Nov 2026)"]
    assert track(1, data, date(2026, 12, 1)).status == "closed" and track(1, data, date(2026, 9, 11)).status == "open"
    alerts = build_alerts([], [], [(1, data)], today=TODAY)
    assert alerts[0].tab == "bill" and "Knee surgery" in alerts[0].title


def test_duplicate_bill_lines(client):
    from app.engine.bill_checks import overcharges
    from app.models import BillItem
    items = [BillItem(description="CT Scan Brain", amount=6000), BillItem(description="CT  scan brain", amount=6000),
             BillItem(description="CT Scan Brain", amount=3000), BillItem(description="Medicines", amount=500)]
    issues = overcharges(items)
    assert len(issues) == 1 and "billed 2 times" in issues[0].message and "Rs 6,000 should come off" in issues[0].message
    r = client.post("/api/bills/parse-text", json={"text": "X-Ray Chest 1,200.00\nX-Ray Chest 1,200.00\nPharmacy 500.00"}).json()
    assert [i["code"] for i in r["overcharges"]] == ["duplicate_line"]


def test_post_hosp_api(client):
    body = {"title": "Appendix", "discharge_date": "2099-01-01", "post_days": 30,
            "bills": [{"on": "2099-01-05", "description": "Medicines", "amount": 800}]}
    created = client.post("/api/post-hosp", json=body).json()
    assert created["status"] == "open" and created["claimable"] == 800
    tid = created["id"]
    updated = client.put(f"/api/post-hosp/{tid}", json=body | {"post_days": 60}).json()
    assert updated["window_ends"] == "2099-03-02"
    assert any(t["id"] == tid for t in client.get("/api/post-hosp").json())
    assert client.post("/api/post-hosp", json=body | {"post_days": 0}).status_code == 422
    assert client.put("/api/post-hosp/99999", json=body).status_code == 404
    assert client.delete(f"/api/post-hosp/{tid}").status_code == 200
    assert client.delete(f"/api/post-hosp/{tid}").status_code == 404
    assert isinstance(client.get("/api/alerts").json(), list)
