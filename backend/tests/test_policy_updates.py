"""Changing a policy when the customer's life changes, and renewing it. The sample customers are built by the real
engines on a fixed day, so every figure here can be checked by hand."""

from datetime import date, timedelta

import pytest

from app.engine.customers import build_book, sample_policy
from app.engine.stories import home_renovation_story
from app.engine.updates import NotApproved, apply_update, assess, renew_policy
from app.models import UpdateRequest

TODAY = date(2026, 12, 8)


def sample(product_id: str):
    policy, versions = sample_policy(product_id, "T-1", TODAY)
    return policy, versions[-1].effective_from


def example(product_id: str, event: str):
    from app.products.catalogue import get_product
    return dict(next(e for e in get_product(product_id).events if e.key == event).example)


def change(product_id: str, event: str, inputs: dict | None = None, on: date = TODAY, **kw):
    policy, last = sample(product_id)
    req = UpdateRequest(event=event, on=on, inputs=example(product_id, event) if inputs is None else inputs, **kw)
    return policy, assess(policy, req, last)


# ---------------------------------------------------------------- sample customers

def test_samples_have_years_of_renewals():
    policy, versions = sample_policy("home-shield", "HS-2021-000001", TODAY)
    assert (policy.inception, policy.period_start, policy.period_end) == (date(2021, 12, 1), date(2026, 12, 1),
                                                                         date(2027, 11, 30))
    assert [v.kind for v in versions] == ["issued"] + ["renewal"] * 5
    assert [v.number for v in versions][-1] == "HS-2021-000001-R2026"
    assert policy.claim_free_years == 5 and policy.version == 6
    car, _ = sample_policy("car-secure", "C", TODAY)
    assert car.risk["ncb_percent"] == 35  # three claim-free renewals: 0 -> 20 -> 25 -> 35


# ---------------------------------------------------------------- the home renovation (the brief's example)

def test_home_renovation_raises_the_cover_and_the_premium():
    policy, a = change("home-shield", "renovation")
    assert policy.cover["building_si"] == 2_120_000  # insured at the 2021 rebuild cost, never raised
    assert a.new_cover["building_si"] == 5_100_000  # 1,600 sq ft premium finish + Rs 3 lakh fixtures, at 2026 costs
    assert (a.before.total, a.after.total) == (1133, 3213)
    # pro rata: (3,213 - 1,133) x 358 days left / 365
    assert a.days_left == 358 and a.payable_now == round(2080 * 358 / 365) == 2040
    assert a.decision == "inspect"  # cover raised by more than half: a survey within 30 days
    assert any("survey" in c for c in a.conditions)
    assert any("45 days" in c for c in a.conditions)  # the house stands empty during the work
    # the brief: what the renovation changes, what must change in the policy, the premium, and new benefits
    kinds = [x.kind for x in a.actions]
    assert kinds == sorted(kinds, key=["required", "recommended", "removed", "info"].index)
    assert {x.addon for x in a.actions if x.kind == "recommended"} == {"breakdown", "rent", "inflation"}
    assert any(c.label.startswith("Built-up") for c in a.risk_changes)
    assert a.customer_gains and a.insurer_gains and a.documents
    claim = a.claim_example
    assert (claim.loss, claim.without_update, claim.with_update) == (1_000_000, 410_686, 995_000)


def test_unticking_a_recommended_addon_prices_without_it():
    _, with_all = change("home-shield", "renovation")
    _, without = change("home-shield", "renovation", addons=["inflation"])
    assert without.after.total < with_all.after.total
    assert "breakdown" not in without.new_cover["addons"]
    chosen = {x.addon: x.chosen for x in without.actions if x.addon}
    assert chosen == {"breakdown": False, "rent": False, "inflation": True}


def test_a_change_must_fall_inside_the_current_year_and_after_the_last_change():
    with pytest.raises(ValueError, match="starts on 01 Dec 2026"):
        change("home-shield", "vacancy", on=date(2026, 11, 30))
    with pytest.raises(ValueError, match="ends on 30 Nov 2027"):
        change("home-shield", "vacancy", on=date(2027, 12, 1))
    policy, _ = sample("home-shield")
    with pytest.raises(ValueError, match="last change"):
        assess(policy, UpdateRequest(event="vacancy", on=TODAY, inputs={"vacant_days": 60}), TODAY + timedelta(days=1))
    with pytest.raises(ValueError, match="no change called"):
        assess(policy, UpdateRequest(event="new_pet", on=TODAY))


# ---------------------------------------------------------------- motor

def test_an_undeclared_cng_kit_voids_a_fire_claim():
    _, a = change("car-secure", "cng_kit")
    assert a.decision == "inspect"  # a kit fitted after purchase is inspected once
    assert a.after.total > a.before.total
    assert (a.claim_example.without_update, a.claim_example.with_update) == (0, 200_000)


def test_selling_the_car_transfers_the_policy_and_recovers_the_bonus():
    policy, a = change("car-secure", "sell_vehicle")
    assert a.new_holder == "R. Kumar" and policy.holder == "Vikram Singh"
    assert a.new_risk["ncb_percent"] == 0  # the bonus belongs to the seller, not the car
    assert a.after.total > a.before.total
    assert "buyer" in a.payable_note


def test_commercial_use_is_declined():
    _, a = change("car-secure", "commercial_use")
    assert a.decision == "decline"
    policy, last = sample("car-secure")
    with pytest.raises(NotApproved):
        apply_update(policy, UpdateRequest(event="commercial_use", on=TODAY), last)


def test_motor_renewal_steps_the_bonus_up_or_resets_it():
    policy, _ = sample("car-secure")
    window = policy.period_end - timedelta(days=30)
    _, version, clean = renew_policy(policy, claimed=False, today=window)
    assert clean.policy.risk["ncb_percent"] == 45 and version.number == "T-1-R2027"
    _, _, claimed = renew_policy(policy, claimed=True, today=window)
    assert claimed.policy.risk["ncb_percent"] == 0
    assert claimed.after.total > clean.after.total
    assert any("insured value falls" in n.text for n in clean.notes)


# ---------------------------------------------------------------- life

def test_marriage_adds_cover_without_medicals_and_changes_the_nominee():
    _, a = change("term-life", "marriage")
    assert a.decision == "accept"  # a life-stage increase within 6 months: no medical tests
    assert a.new_risk["nominee"] == "Kavya Mehta (wife)" and a.new_risk["marital"] == "married"
    layer = a.new_cover["layers"][-1]
    assert layer["amount"] == 5_000_000 and layer["life_stage"] is True
    assert (a.claim_example.without_update, a.claim_example.with_update) == (10_000_000, 15_000_000)


def test_a_late_life_stage_request_needs_medicals():
    _, a = change("term-life", "marriage", inputs={"new_nominee": "Kavya Mehta (wife)",
                                                   "event_date": str(TODAY - timedelta(days=200))})
    assert a.decision == "inspect"
    assert a.new_cover["layers"][-1]["life_stage"] is False


def test_cover_beyond_the_income_multiple_is_referred_and_not_applied():
    policy, last = sample("term-life")
    req = UpdateRequest(event="home_loan", on=TODAY, inputs={"loan_amount": 40_000_000, "loan_years": 20})
    assert assess(policy, req, last).decision == "refer"
    with pytest.raises(NotApproved, match="underwriter"):
        apply_update(policy, req, last)


def test_quitting_tobacco_refunds_premium_for_the_days_left():
    _, a = change("term-life", "quit_tobacco")
    assert a.new_risk["tobacco"] is False
    assert a.annual_change < 0 and a.payable_now == round(a.annual_change * 358 / 365)
    assert a.conditions  # a return to tobacco must be declared


def test_life_renewal_keeps_the_premium_level():
    policy, _ = sample("term-life")
    _, _, r = renew_policy(policy, claimed=False, today=policy.period_end)
    assert r.after.total == r.before.total


# ---------------------------------------------------------------- accident and travel

def test_a_riskier_job_must_be_declared_or_claims_are_cut():
    _, a = change("accident-guard", "job_change")
    assert a.new_risk["occupation_class"] == 2
    # undeclared, a claim is paid in the ratio of the premium paid to the premium due: 0.50 / 0.75 of Rs 50 lakh
    assert (a.claim_example.without_update, a.claim_example.with_update) == (3_333_333, 5_000_000)


def test_extending_a_trip_charges_only_the_extra_days():
    policy, _ = sample("travel-safe")
    old_end = date.fromisoformat(policy.risk["trip_end"])
    _, a = change("travel-safe", "extend_trip", inputs={"new_end": str(old_end + timedelta(days=7)),
                                                         "had_claim": False})
    assert a.after.period_end == old_end + timedelta(days=7)
    assert a.payable_now == a.annual_change > 0
    assert "7 extra day" in a.payable_note


def test_cancelling_a_trip_refunds_all_but_the_fee():
    policy, a = change("travel-safe", "cancel_trip")
    assert a.new_status == "cancelled"
    assert a.payable_now == -(policy.premium - 250)
    new, version, _ = apply_update(policy, UpdateRequest(event="cancel_trip", on=TODAY), None)
    assert new.status == "cancelled" and version.charged == a.payable_now
    with pytest.raises(ValueError, match="cancelled"):
        assess(new, UpdateRequest(event="add_traveller", on=TODAY, inputs={"adults": 1}))


# ---------------------------------------------------------------- applying and renewing

def test_applying_a_change_issues_an_endorsement_as_a_new_version():
    policy, last = sample("renters-shield")
    new, version, a = apply_update(policy, UpdateRequest(event="bought_home", on=TODAY,
                                                         inputs=example("renters-shield", "bought_home")), last)
    assert (new.product_id, policy.product_id) == ("home-shield", "renters-shield")
    assert "tenant_liability" not in new.cover["addons"]
    assert new.version == policy.version + 1 and version.kind == "endorsement"
    assert version.number == f"T-1-E{new.version:02d}"
    assert version.charged == a.payable_now and new.premium == a.after.total
    assert "ENDORSEMENT" in version.document and policy.number in version.document


def test_renewal_opens_60_days_before_the_end_and_the_preview_works_any_time():
    policy, _ = sample("home-shield")
    with pytest.raises(ValueError, match="Renewal opens on 01 Oct 2027"):
        renew_policy(policy, claimed=False, today=TODAY)
    _, version, preview = renew_policy(policy, claimed=False, today=TODAY, preview=True)
    assert version is None and preview.policy.period_start == date(2027, 12, 1)
    _, version, _ = renew_policy(policy, claimed=False, today=date(2027, 10, 1))
    assert version.number == "T-1-R2027"
    with pytest.raises(ValueError, match="one trip"):
        renew_policy(sample("travel-safe")[0], claimed=False, today=TODAY, preview=True)


def test_inflation_guard_keeps_the_house_insured_at_rebuild_cost():
    policy, last = sample("home-shield")
    new, _, _ = apply_update(policy, UpdateRequest(event="sum_review", on=TODAY, addons=["inflation"]), last)
    assert new.cover["building_si"] >= 2_640_000  # raised to the rebuild cost
    _, _, r = renew_policy(new, claimed=False, today=new.period_end, preview=True)
    # building costs grow about 5% a year: 2026 -> 2027 index 1.00 -> 1.05
    assert r.policy.cover["building_si"] == pytest.approx(new.cover["building_si"] * 1.05, abs=10_000)
    assert any("Inflation guard" in n.text for n in r.notes)


# ---------------------------------------------------------------- the story and the book

def test_the_home_renovation_story_is_worked_out_by_the_engines():
    story = home_renovation_story(TODAY)
    titles = [s.title for s in story.steps]
    assert titles[0] == "Anita buys Home Shield"
    assert titles.count("Renewal 2024: nothing changed, but building costs did") == 1
    assert "5 years on, Anita renovates" in titles
    assert "Endorsement HS-2021-DEMO01-E07 issued" in titles
    assert titles[-1] == "The next renewal"
    why = next(s for s in story.steps if s.title.startswith("Why it matters"))
    assert [f.amount for f in why.facts] == [410_686, 995_000, 584_314]
    assert len(story.lessons) == 5


def test_the_book_counts_policies_premium_and_changes():
    policies, versions = [], []
    for i, pid in enumerate(["home-shield", "car-secure"], start=1):
        p, vs = sample_policy(pid, f"N-{i}", TODAY)
        policies.append(p.model_copy(update={"id": i}))
        versions += [(i, v) for v in vs]
    book = build_book(policies, versions, [], {})
    assert book.policies == 2
    assert book.premium == sum(p.premium for p in policies)
    assert {line.product_id for line in book.lines} == {"home-shield", "car-secure"}
    assert book.recent and book.recent[0].effective >= book.recent[-1].effective
