"""Renewal guard for health policies: when to renew, the grace period and what a lapse would cost."""

from datetime import date

import pytest

from app.engine.renewal import renewal_status
from app.models import PolicyBenefit, RenewalInput
from tests.factories import policy


def terms_for_renewal(**overrides):
    base = dict(period_start=date(2026, 4, 1), period_end=date(2027, 3, 31), cumulative_bonus_amount=50_000,
                benefits=[PolicyBenefit(key="health_checkup", limit="Rs 1,500 once every policy year"),
                          PolicyBenefit(key="teleconsultation")])
    base.update(overrides)
    return policy(**base)


@pytest.mark.parametrize("today, status, days_left", [
    (date(2026, 11, 3), "active", 148),
    (date(2027, 2, 14), "due_soon", 45),
    (date(2027, 3, 31), "due_soon", 0),
    (date(2027, 4, 1), "grace", -1),
    (date(2027, 4, 30), "grace", -30),
    (date(2027, 5, 1), "lapsed", -31),
])
def test_renewal_status_by_date(today, status, days_left):
    r = renewal_status(RenewalInput(terms=terms_for_renewal()), today)
    assert (r.status, r.days_left) == (status, days_left)
    assert r.grace_until == date(2027, 4, 30)


def test_monthly_premium_grace_is_15_days():
    r = renewal_status(RenewalInput(terms=terms_for_renewal(premium_mode="monthly")), date(2027, 4, 10))
    assert r.status == "grace" and r.grace_until == date(2027, 4, 15)
    assert "instalments" in r.notes[0].text and r.notes[0].rule_ids == ["GRACE-HEALTH"]


def test_yearly_grace_warns_about_cover_gap():
    r = renewal_status(RenewalInput(terms=terms_for_renewal()), date(2027, 4, 10))
    assert r.notes[0].level == "warn" and "may not be covered" in r.notes[0].text


def test_credits_at_stake():
    r = renewal_status(RenewalInput(terms=terms_for_renewal()), date(2027, 3, 1))
    text = " | ".join(r.at_stake)
    assert "59 months of continuous cover" in text
    assert "Pre-existing disease waiting period (36 months): fully served on 01 Apr 2025" in text
    assert "Moratorium: 59 of 60 months done" in text
    assert "Cumulative bonus of Rs 50,000" in text
    lapsed = renewal_status(RenewalInput(terms=terms_for_renewal()), date(2027, 9, 1))
    assert "59 months of continuous cover" in " | ".join(lapsed.at_stake)  # counted to the end date, not today


def test_unknown_end_date():
    r = renewal_status(RenewalInput(terms=policy()), date(2026, 11, 3))
    assert r.status == "unknown" and r.renew_by is None


def test_premium_check():
    terms = terms_for_renewal()
    senior = renewal_status(RenewalInput(terms=terms, current_premium=40_000, renewal_premium=46_000,
                                         oldest_member_age=67), date(2027, 3, 1)).premium_check
    assert senior.level == "warn" and senior.rule_ids == ["SENIOR-PREM-10"] and "15.0%" in senior.text
    young = renewal_status(RenewalInput(terms=terms, current_premium=40_000, renewal_premium=46_000,
                                        oldest_member_age=40), date(2027, 3, 1)).premium_check
    assert young.level == "info" and not young.rule_ids
    small = renewal_status(RenewalInput(terms=terms, current_premium=40_000, renewal_premium=43_000,
                                        oldest_member_age=67), date(2027, 3, 1)).premium_check
    assert small.level == "info"  # 7.5% is within the cap
    lower = renewal_status(RenewalInput(terms=terms, current_premium=40_000, renewal_premium=38_000), date(2027, 3, 1))
    assert lower.premium_check.level == "good"
    assert renewal_status(RenewalInput(terms=terms), date(2027, 3, 1)).premium_check is None
