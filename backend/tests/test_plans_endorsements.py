"""Insurer plans and premiums, purchase, member-aware claims, endorsements with versions, cover adequacy, journey."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.engine.adequacy import check_adequacy
from app.engine.calculator import calculate_claim
from app.engine.cover import usable_cover
from app.engine.eligibility import check_eligibility
from app.engine.endorse import endorse
from app.engine.journey import build_journey
from app.engine.premium import issue_policy, quote
from app.main import app
from app.models import (AdequacyInput, BillCategory, BillItem, ClaimInput, EligibilityInput, EndorsementRequest, Member,
                        MemberCondition, QuoteInput, RoomLimit, SiIncrease)
from app.products.plans import default_plans
from factories import policy

ESSENTIAL, FAMILY, SENIOR = default_plans()
PRIYA = Member(name="Priya", relation="self", birth_date=date(1991, 6, 15))
ARJUN = Member(name="Arjun", relation="spouse", birth_date=date(1988, 3, 10),
               conditions=[MemberCondition(name="Hypertension")])


def q_in(members=(PRIYA, ARJUN), **kw):
    base = dict(members=list(members), sum_insured=500_000, zone="A", on=date(2026, 4, 1))
    base.update(kw)
    return QuoteInput(**base)


# --- premium ------------------------------------------------------------------------------------

def test_floater_premium_with_loading_steps():
    q = quote(ESSENTIAL, q_in())
    # Both in band 26-35 / 36-40; Arjun +10% for hypertension; eldest-rate member in full, the other at 50%.
    rates = {m.name: m for m in q.members}
    assert rates["Arjun"].loading_percent == 10 and rates["Arjun"].decision == "load"
    arjun = 7_400 * 1.10  # age 38 -> band 36-40
    assert q.net_premium == round(arjun + 6_100 * 0.5)
    assert sum(m.premium for m in q.members) == pytest.approx(q.net_premium, abs=2)
    assert q.gst == 0 and q.decision == "accept"  # GST exempt from 22 Sep 2025
    assert [s.name for s in q.steps][:2] == ["Rate for each member by age", "Family floater"]


def test_gst_before_exemption_and_factors():
    old = quote(ESSENTIAL, q_in(members=[PRIYA], on=date(2024, 4, 1)))
    assert old.gst_percent == 18 and old.gst == round(old.net_premium * 0.18)
    big = quote(ESSENTIAL, q_in(members=[PRIYA], sum_insured=1_000_000, zone="C"))
    assert big.net_premium == round(6_100 * 1.4 * 0.8)
    copay = quote(ESSENTIAL, q_in(members=[PRIYA], copay_percent=20, addons=["room_rent_waiver"]))
    assert copay.net_premium == round(6_100 * 0.8 * 1.08)
    assert copay.terms.room_rent_waiver and copay.terms.copay_percent == 20


def test_underwriting_decisions():
    cancer = Member(name="Ravi", birth_date=date(1980, 1, 1), conditions=[MemberCondition(name="Cancer (2019)")])
    assert quote(ESSENTIAL, q_in(members=[cancer])).decision == "decline"
    odd = Member(name="Meena", birth_date=date(1980, 1, 1), conditions=[MemberCondition(name="Migraine")])
    assert quote(ESSENTIAL, q_in(members=[odd])).decision == "refer"
    old = Member(name="Dadi", birth_date=date(1955, 1, 1))
    assert quote(ESSENTIAL, q_in(members=[old])).decision == "decline"  # 71 > entry age 65
    young = Member(name="Ishaan", birth_date=date(1990, 1, 1))
    assert quote(SENIOR, q_in(members=[young])).decision == "decline"  # senior plan is 56+
    s = quote(SENIOR, q_in(members=[old]))
    assert s.decision == "accept" and s.terms.copay_percent == 20  # compulsory co-pay applied
    with pytest.raises(ValueError):
        quote(ESSENTIAL, q_in(addons=["teleport"]))


def test_issue_policy_sets_period_and_members():
    t, q, doc = issue_policy(ESSENTIAL, q_in(on=date(2021, 4, 1)))
    assert t.period_start == t.first_inception_date == date(2021, 4, 1) and t.period_end == date(2022, 3, 31)
    assert all(m.since == date(2021, 4, 1) for m in t.members) and t.plan_id == "essential-care"
    assert t.annual_premium == q.total_premium and "POLICY SCHEDULE" in doc
    with pytest.raises(ValueError):
        issue_policy(ESSENTIAL, q_in(members=[Member(name="X", birth_date=date(1950, 1, 1))]))


# --- member-aware claims ------------------------------------------------------------------------

def bill(amount=100_000):
    return [BillItem(description="Treatment", amount=amount, category=BillCategory.other)]


def test_member_who_joined_later_serves_own_waiting():
    t = policy(members=[Member(name="Old", birth_date=date(1990, 1, 1)),
                        Member(name="Baby", birth_date=date(2025, 11, 1), since=date(2026, 4, 1))])
    early = calculate_claim(t, ClaimInput(admission_date=date(2026, 4, 15), diagnosis="pneumonia", member="Baby",
                                          is_pre_existing=False, room_days=0, items=bill()))
    assert early.blocked
    assert not calculate_claim(t, ClaimInput(admission_date=date(2026, 4, 15), diagnosis="pneumonia", member="Old",
                                             is_pre_existing=False, room_days=0, items=bill())).blocked
    el = check_eligibility(EligibilityInput(terms=t, admission_date=date(2026, 4, 15), member="Nobody", stay_hours=30))
    assert el.verdict == "not_eligible"


def test_diagnosis_date_decides_pre_existing_per_cover_part():
    t = policy(sum_insured=1_000_000, si_increases=[SiIncrease(amount=500_000, since=date(2026, 4, 1))])
    # Diagnosed in 2025: after the policy began (2022) but before the increase (2026).
    usable, _ = usable_cover(t, date(2026, 9, 1), "diabetes", False, None, condition_since=date(2025, 2, 10))
    assert usable == 500_000
    assert usable_cover(t, date(2029, 4, 2), "diabetes", False, None, condition_since=date(2025, 2, 10))[0] == 1_000_000
    # The member record supplies it.
    t2 = t.model_copy(update={"members": [Member(name="Priya", birth_date=date(1991, 1, 1), conditions=[
        MemberCondition(name="Diabetes", since=date(2025, 2, 10))])]})
    r = calculate_claim(t2, ClaimInput(admission_date=date(2026, 9, 1), diagnosis="diabetes complication",
                                       member="Priya", room_days=0, items=bill(800_000)))
    assert r.insurer_pays == 500_000 and not r.blocked


# --- endorsements -------------------------------------------------------------------------------

def bought(on=date(2025, 4, 1)):
    t, _, _ = issue_policy(ESSENTIAL, q_in(on=on))
    return t


def test_endorsement_waterfall_adds_up_and_follows_rules():
    t = bought()
    req = EndorsementRequest(on=date(2026, 4, 1), sum_insured=1_000_000, claims_last_year=2,
                             add_members=[Member(name="Anaya", relation="daughter", birth_date=date(2025, 11, 20))],
                             new_conditions={"Priya": [MemberCondition(name="Diabetes", since=date(2025, 9, 1))]},
                             addons=["room_rent_waiver"])
    e = endorse(t, req, ESSENTIAL)
    assert e.approved
    assert e.old_premium + sum(c.change for c in e.premium_changes) == pytest.approx(e.new_premium, abs=3)
    zero = [c for c in e.premium_changes if c.change == 0]
    assert any("RENEW-LOAD" in c.rule_ids for c in zero) and any("claim(s)" in c.reason for c in zero)
    extra = next(d for d in e.underwriting if d.member == "Priya" and d.applies_to == "the extra cover only")
    assert extra.decision == "load"
    assert next(d for d in e.underwriting if d.member == "Anaya").applies_to == "whole cover"
    n = e.new_terms
    assert n.period_start == date(2026, 4, 1) and n.period_end == date(2027, 3, 31)
    assert [m.name for m in n.members] == ["Priya", "Arjun", "Anaya"] and n.members[-1].since == date(2026, 4, 1)
    assert n.si_increases[-1].amount == 500_000 and n.room_rent_waiver and n.annual_premium == e.new_premium
    assert "ENDORSEMENT" in e.document and "previous version" in e.document


def test_illness_from_before_joining_is_a_late_declaration():
    t = bought()  # issued 1 Apr 2025
    req = EndorsementRequest(on=date(2026, 4, 1), new_conditions={"Priya": [MemberCondition(name="Diabetes",
                                                                                            since=date(2024, 6, 1))]})
    e = endorse(t, req, ESSENTIAL)
    assert not e.approved and any(d.decision == "refer" and d.member == "Priya" for d in e.underwriting)
    late = next(c for c in e.change.changes if c.field == "members.conditions")
    assert late.label.startswith("Illness declared late") and late.effect == "worse"
    assert any("rated as at purchase" in c.reason and c.change > 0 for c in e.premium_changes)
    assert e.old_premium + sum(c.change for c in e.premium_changes) == pytest.approx(e.new_premium, abs=3)
    # The same illness diagnosed after joining: covered, no loading, approved.
    ok = endorse(t, EndorsementRequest(on=date(2026, 4, 1), new_conditions={"Priya": [
        MemberCondition(name="Diabetes", since=date(2025, 9, 1))]}), ESSENTIAL)
    assert ok.approved and not any(c.change > 0 and "Diabetes" in c.reason for c in ok.premium_changes)


def test_mid_term_change_is_pro_rata_and_raise_needs_review():
    t = bought()
    baby = Member(name="Kabir", relation="son", birth_date=date(2025, 6, 1))
    e = endorse(t, EndorsementRequest(on=date(2025, 10, 1), via="mid_term", add_members=[baby]), ESSENTIAL)
    days_left = (date(2026, 3, 31) - date(2025, 10, 1)).days + 1
    assert e.approved and e.premium_due_now == round((e.new_premium - e.old_premium) * days_left / 365)
    assert e.new_terms.period_start == date(2025, 4, 1)  # mid-term: same period
    raise_mid = endorse(t, EndorsementRequest(on=date(2025, 10, 1), via="mid_term", sum_insured=1_000_000), ESSENTIAL)
    assert not raise_mid.approved


def test_endorsement_without_plan_and_declined_increase():
    plain = policy(period_start=date(2025, 4, 1), period_end=date(2026, 3, 31))
    e = endorse(plain, EndorsementRequest(on=date(2026, 4, 1), sum_insured=800_000), None)
    assert e.new_premium is None and e.approved and e.new_terms.sum_insured == 800_000
    t = bought()
    t.members[0].conditions.append(MemberCondition(name="Cancer", since=date(2025, 12, 1)))
    e2 = endorse(t, EndorsementRequest(on=date(2026, 4, 1), sum_insured=1_000_000), ESSENTIAL)
    assert not e2.approved and any(d.decision == "decline" for d in e2.underwriting)


# --- adequacy and journey -----------------------------------------------------------------------

def test_adequacy_detects_room_cut_and_shortfall():
    t = policy(room_rent=RoomLimit(kind="percent_of_si", percent=1))
    r = check_adequacy(AdequacyInput(terms=t, on=date(2026, 4, 1), room_rent_per_day=7_500, major_treatment_cost=600_000))
    status = {c.name: c.status for c in r.checks}
    assert r.verdict == "underinsured" and status["Room rent"] == "bad" and status["A big claim today"] == "bad"
    assert r.recommended_sum_insured >= 800_000 and r.room_cut_example.proportion_applied == pytest.approx(2 / 3, abs=0.01)
    ok = check_adequacy(AdequacyInput(terms=t.model_copy(update={"sum_insured": 2_500_000}), on=date(2026, 4, 1),
                                      room_rent_per_day=7_500, major_treatment_cost=600_000, years_ahead=3))
    assert ok.verdict == "adequate"


def test_journey_numbers():
    j = build_journey(ESSENTIAL)
    assert len(j.steps) == 9
    facts = {k: v for s in j.steps for k, v in s.facts}
    assert facts["Claim settlement"].startswith("insurer pays Rs 4,60,000")
    assert facts["Priya, diabetes, 15 Sep 2026"].startswith("insurer pays Rs 5,00,000")
    assert facts["Same claim on 10 May 2029"].startswith("insurer pays Rs 6,00,000")
    assert "not payable" in facts["Anaya, pneumonia, 20 Apr 2026"]
    assert "meets every condition" in facts["Anaya, pneumonia, 10 Jun 2026"]


# --- API ----------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def client():
    c = TestClient(app)
    c.post("/api/plans/reset")
    return c


def test_plans_crud(client):
    plans = client.get("/api/plans").json()
    assert [p["id"] for p in plans] == ["essential-care", "family-shield", "senior-secure"]
    p = plans[0]
    p["description"] = "Edited by the insurer"
    assert client.put("/api/plans/essential-care", json=p).json()["description"] == "Edited by the insurer"
    assert client.post("/api/plans", json=p).status_code == 409
    assert client.put("/api/plans/essential-care", json={**p, "id": "other"}).status_code == 400
    assert client.post("/api/plans/reset").json()[0]["description"] != "Edited by the insurer"
    assert client.get("/api/plans/nope").status_code == 404


def test_buy_endorse_versions_and_claim_on_old_version(client):
    members = [m.model_dump(mode="json") for m in (PRIYA, ARJUN)]
    r = client.post("/api/plans/essential-care/buy", json={"members": members, "sum_insured": 500000, "zone": "A",
                                                           "on": "2025-04-01", "policy_name": "Family policy"})
    assert r.status_code == 200, r.text
    pid = r.json()["policy"]["id"]
    assert [v["kind"] for v in client.get(f"/api/policies/{pid}/versions").json()] == ["issued"]
    preview = client.post("/api/plans/essential-care/quote", json={"members": members, "sum_insured": 500000,
                                                                   "on": "2025-04-01"}).json()
    assert preview["total_premium"] == r.json()["quote"]["total_premium"]

    e = client.post(f"/api/policies/{pid}/endorse", json={"on": "2026-04-01", "sum_insured": 1000000,
                                                          "addons": ["room_rent_waiver"]})
    assert e.status_code == 200, e.text
    assert e.json()["version"] == 2 and e.json()["endorsement"]["number"] == f"END-{pid:04d}-02"
    versions = client.get(f"/api/policies/{pid}/versions").json()
    assert [v["kind"] for v in versions] == ["issued", "endorsement"] and versions[0]["terms"]["sum_insured"] == 500000

    facts = {"diagnosis": "appendicitis", "is_pre_existing": False, "stay_hours": 48, "estimated_bill": 50000}
    before = client.post(f"/api/policies/{pid}/eligibility", json={**facts, "admission_date": "2026-03-20"}).json()
    after = client.post(f"/api/policies/{pid}/eligibility", json={**facts, "admission_date": "2026-06-20"}).json()
    assert "version 1" in before["version_note"] and "version 2" in after["version_note"]

    backdated = client.post(f"/api/policies/{pid}/endorse", json={"on": "2026-01-01", "via": "mid_term",
                                                                  "copay_percent": 10})
    assert backdated.status_code == 400 and "on or after" in backdated.json()["detail"]
    declined = client.post(f"/api/policies/{pid}/endorse", json={"on": "2026-10-01", "via": "mid_term",
                                                                 "sum_insured": 1500000})
    assert declined.status_code == 409
    bad = client.post("/api/plans/essential-care/buy", json={"members": [{"name": "X", "birth_date": "1950-01-01"}],
                                                             "sum_insured": 500000, "on": "2025-04-01"})
    assert bad.status_code == 400


def test_adequacy_endorse_preview_journey_endpoints(client):
    t = policy().model_dump(mode="json")
    a = client.post("/api/policy/adequacy", json={"terms": t, "on": "2026-04-01", "room_rent_per_day": 7500,
                                                  "major_treatment_cost": 600000})
    assert a.status_code == 200 and a.json()["verdict"] == "underinsured"
    p = client.post("/api/policy/endorse", json={"terms": t, "request": {"on": "2026-04-01", "sum_insured": 800000}})
    assert p.status_code == 200 and p.json()["number"] == "PREVIEW"
    j = client.get("/api/plans/essential-care/journey")
    assert j.status_code == 200 and len(j.json()["steps"]) == 9
    rules = {r["id"] for r in client.get("/api/rules").json()}
    assert {"GST-HEALTH", "RENEW-LOAD"} <= rules


def test_plans_seed_safely_when_first_requests_arrive_together():
    # On a fresh database the first page load asks for the plans from several requests at once.
    from concurrent.futures import ThreadPoolExecutor

    from app import db

    with db.connect() as conn:
        conn.execute("DELETE FROM plans")
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: [p.id for p in db.list_plans()], range(16)))
    assert all(r == ["essential-care", "family-shield", "senior-secure"] for r in results)
