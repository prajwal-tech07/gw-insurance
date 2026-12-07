"""Policy rules: cover layers after a sum-insured increase, claim eligibility, policy changes, and the rulebook."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.engine.calculator import calculate_claim
from app.engine.changes import apply_change, simulate_change
from app.engine.cover import cover_layers, usable_cover
from app.engine.eligibility import check_eligibility
from app.engine.rulebook import build_rulebook
from app.main import app
from app.models import (BillItem, ChangeInput, ChangeScenario, EligibilityInput, RoomLimit, SiIncrease,
                        WaitingPeriods)
from factories import claim, policy

RAISED = policy(sum_insured=1_000_000, period_start=date(2026, 4, 1), period_end=date(2027, 3, 31),
                si_increases=[SiIncrease(amount=500_000, since=date(2026, 4, 1))])


def big_bill(**kw):
    return claim(admission_date=date(2026, 7, 1), room_days=0,
                 items=[BillItem(description="Surgery package", amount=800_000)], **kw)


# --- cover layers -------------------------------------------------------------------------------

def test_layers_split_base_and_increase():
    layers = cover_layers(RAISED)
    assert [(l.amount, l.since) for l in layers] == [(500_000, date(2022, 4, 1)), (500_000, date(2026, 4, 1))]


def test_pre_existing_claim_limited_to_old_cover_while_increase_waits():
    usable, issues = usable_cover(RAISED, date(2026, 7, 1), "diabetes complication", False, True)
    assert usable == 500_000
    assert "si_increase_waiting" in {i.code for i in issues}
    result = calculate_claim(RAISED, big_bill(diagnosis="diabetes complication", is_pre_existing=True))
    assert result.insurer_pays == 500_000


def test_accident_gets_full_raised_cover():
    result = calculate_claim(RAISED, big_bill(diagnosis="fracture", is_accident=True))
    assert result.insurer_pays == 800_000


def test_new_illness_waits_only_initial_days_on_increase():
    # Appendicitis is not pre-existing or on the specific list: the increase is usable after 30 days.
    assert usable_cover(RAISED, date(2026, 4, 15), "appendicitis", False, False)[0] == 500_000
    assert usable_cover(RAISED, date(2026, 7, 1), "appendicitis", False, False)[0] == 1_000_000


def test_increase_after_admission_is_ignored():
    usable, issues = usable_cover(RAISED, date(2026, 1, 10), "appendicitis", False, False)
    assert usable == 500_000
    assert "si_increase_later" in {i.code for i in issues}


def test_unknown_pre_existing_status_is_flagged():
    _, issues = usable_cover(RAISED, date(2026, 7, 1), "appendicitis", False, None)
    assert "si_increase_unsure" in {i.code for i in issues}


# --- eligibility --------------------------------------------------------------------------------

def elig(terms=RAISED, **kw):
    base = dict(terms=terms, admission_date=date(2026, 7, 1), diagnosis="appendicitis", is_pre_existing=False,
                stay_hours=48)
    base.update(kw)
    return check_eligibility(EligibilityInput(**base))


def by_name(result, prefix):
    return next(c for c in result.conditions if c.name.startswith(prefix))


def test_eligible_with_estimated_payout():
    r = elig(estimated_bill=200_000)
    assert r.verdict == "eligible", [(c.name, c.status) for c in r.conditions]
    assert r.payout and r.payout.insurer_pays == 200_000
    assert "Rs 2,00,000" in r.headline


def test_short_stay_not_eligible_but_day_care_is():
    assert elig(stay_hours=10).verdict == "not_eligible"
    assert by_name(elig(stay_hours=10, is_day_care=True), "Hospital stay").status == "pass"
    assert by_name(elig(stay_hours=None), "Hospital stay").status == "check"


def test_policy_period_and_grace():
    assert by_name(elig(admission_date=date(2027, 4, 10)), "Policy in force").status == "check"  # yearly, in grace
    monthly = RAISED.model_copy(update={"premium_mode": "monthly"})
    assert by_name(elig(terms=monthly, admission_date=date(2027, 4, 10)), "Policy in force").status == "pass"
    late = elig(admission_date=date(2027, 7, 1))
    assert by_name(late, "Policy in force").status == "fail" and late.verdict == "not_eligible"
    assert by_name(elig(admission_date=date(2021, 1, 1)), "Policy in force").status == "fail"


def test_waiting_period_failure_and_increase_check():
    early = elig(terms=policy(first_inception_date=date(2026, 6, 20), period_end=date(2027, 6, 19)))
    assert early.verdict == "not_eligible"
    ped = elig(diagnosis="diabetes complication", is_pre_existing=True)
    assert by_name(ped, "Cover added later").status == "check"
    assert ped.cover_usable == 500_000


def test_cover_used_up_and_exclusion():
    used = elig(si_already_used=1_000_000)
    assert by_name(used, "Cover left").status == "fail"
    excl = elig(terms=RAISED.model_copy(update={"exclusions": ["Cosmetic surgery"]}), diagnosis="cosmetic surgery of nose")
    assert by_name(excl, "Not a policy exclusion").status == "check"


# --- policy changes -----------------------------------------------------------------------------

OLD = policy(period_start=date(2026, 4, 1), period_end=date(2027, 3, 31))


def change(new, via="renewal", **scenario):
    return simulate_change(ChangeInput(terms=OLD, new_terms=new, on=date(2026, 4, 1), via=via,
                                       scenario=ChangeScenario(**scenario)))


def test_apply_change_adds_and_removes_layers():
    up = apply_change(OLD, OLD.model_copy(update={"sum_insured": 800_000}), date(2026, 4, 1))
    assert [(i.amount, i.since) for i in up.si_increases] == [(300_000, date(2026, 4, 1))]
    assert up.first_inception_date == OLD.first_inception_date
    down = apply_change(up, up.model_copy(update={"sum_insured": 600_000}), date(2027, 4, 1))
    assert [i.amount for i in down.si_increases] == [100_000]
    gone = apply_change(up, up.model_copy(update={"sum_insured": 400_000}), date(2027, 4, 1))
    assert gone.si_increases == []


def test_raise_for_pre_existing_shows_when_extra_cover_works():
    r = change(OLD.model_copy(update={"sum_insured": 1_000_000}), diagnosis="diabetes complication",
               is_pre_existing=True, bill_amount=800_000, admission_date=date(2026, 7, 1))
    assert r.before.insurer_pays == 500_000 and r.after.insurer_pays == 500_000
    si = next(c for c in r.changes if c.field == "sum_insured")
    assert si.effect == "better" and "SI-ENHANCE" in si.rule_ids
    assert r.layers[-1].ped_until == date(2029, 4, 1)
    late = [p for p in r.timeline if p.admission_date >= date(2029, 4, 1)]
    assert late and all(p.after == 800_000 for p in late)
    assert any("01 Apr 2029" in n.text for n in r.notes)
    assert r.new_terms.history and r.new_terms.history[-1].via == "renewal"


def test_port_with_worse_terms():
    ported = OLD.model_copy(update={"insurer": "Other Insurer", "room_rent": RoomLimit(kind="fixed", amount=3000),
                                    "copay_percent": 10})
    r = change(ported, via="port", diagnosis="appendicitis", bill_amount=200_000)
    effects = {c.field: c.effect for c in r.changes}
    assert effects.get("copay") == "worse"
    assert any("PORT-01" in n.rule_ids for n in r.notes)
    assert any("FREELOOK-01" in n.rule_ids for n in r.notes)
    assert r.after.insurer_pays < r.before.insurer_pays


def test_new_member_has_no_cover_before_and_fresh_waiting_after():
    r = change(OLD, diagnosis="hernia", for_new_member=True, bill_amount=100_000)
    assert r.before.insurer_pays == 0
    first = r.timeline[0]
    assert first.after == 0 and first.after_blocked  # hernia is on the 24-month list for the new member
    assert any(p.after > 0 for p in r.timeline)


def test_renewal_adding_exclusion_without_raise_is_flagged():
    r = change(OLD.model_copy(update={"exclusions": ["Bariatric surgery"]}))
    excl = next(c for c in r.changes if c.field == "exclusions")
    assert excl.effect == "worse" and "RENEW-01" in excl.rule_ids


def test_longer_waiting_on_port_flags_credit_rule():
    longer = OLD.model_copy(update={"insurer": "Other", "waiting": WaitingPeriods(
        initial_days=30, pre_existing_months=48, specific_disease_months=24, maternity_months=24)})
    r = change(longer, via="port")
    ped = next(c for c in r.changes if c.field == "waiting.pre_existing_months")
    assert ped.effect == "worse" and "PORT-01" in ped.rule_ids


# --- rulebook -----------------------------------------------------------------------------------

def test_rulebook_sections_and_layers():
    book = build_rulebook(apply_change(OLD, OLD.model_copy(update={"sum_insured": 1_000_000}), date(2026, 4, 1)),
                          today=date(2026, 12, 7))
    keys = [s.key for s in book.sections]
    assert keys[:7] == ["cover", "limits", "share", "waiting", "exclusions", "conditions", "protections"]
    cover = {i.title: i for i in book.sections[0].items}
    assert "since 01 Apr 2026" in cover["How the cover was built up"].value
    rule_ids = {r for s in book.sections for i in s.items for r in i.rule_ids}
    assert {"RENEW-01", "PORT-01", "FREELOOK-01", "SI-ENHANCE"} <= rule_ids


def test_rulebook_flags_ped_over_cap():
    long_ped = policy(period_start=date(2025, 4, 1), waiting=WaitingPeriods(initial_days=30, pre_existing_months=48))
    ped = next(i for s in build_rulebook(long_ped, today=date(2026, 12, 7)).sections for i in s.items
               if i.title == "Pre-existing diseases")
    assert ped.status == "warn" and "36" in ped.meaning


# --- API ----------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def test_policy_endpoints(client):
    terms = OLD.model_dump(mode="json")
    book = client.post("/api/policy/rulebook", json=terms)
    assert book.status_code == 200 and book.json()["sections"]
    el = client.post("/api/policy/eligibility", json={"terms": terms, "admission_date": "2026-07-01",
                                                       "diagnosis": "appendicitis", "stay_hours": 30,
                                                       "estimated_bill": 100000})
    assert el.status_code == 200 and el.json()["payout"]["insurer_pays"] > 0
    new = {**terms, "sum_insured": 1000000}
    ch = client.post("/api/policy/change", json={"terms": terms, "new_terms": new, "on": "2026-04-01"})
    body = ch.json()
    assert ch.status_code == 200 and body["new_terms"]["si_increases"][0]["amount"] == 500000
    bad = client.post("/api/policy/change", json={"terms": terms, "new_terms": new, "on": "2026-04-01",
                                                   "scenario": {"bill_amount": 0}})
    assert bad.status_code == 422


def test_lower_room_limit_after_port_cuts_associate_charges():
    ported = OLD.model_copy(update={"insurer": "Other Insurer", "room_rent": RoomLimit(kind="fixed", amount=3000)})
    r = change(ported, via="port", diagnosis="appendicitis", is_pre_existing=False, bill_amount=200_000,
               room_days=3, room_rent_per_day=5000, medicines_and_tests=50_000)
    assert r.before.insurer_pays == 200_000  # Rs 5,000/day is within 1% of Rs 5 lakh
    assert r.after.proportion_applied == 0.6
    # room 15,000 -> 9,000; doctor/nursing/OT 135,000 at 60% -> 81,000; medicines 50,000 in full
    assert r.after.insurer_pays == 140_000
