"""Is my cover still enough? The health version of a house that is worth more after renovation.

Home insurance cuts a claim by the "average clause" when the house is insured for less than its value. Indian
retail health policies do not do that; underinsurance shows up in two other ways, both worked out here with the
claim engine:
  1. the room-rent limit is tied to the sum insured, so when hospital rents rise the proportionate cut hits
     doctor, nursing and OT charges on every claim;
  2. the sum insured runs out on a big claim, more so as medical costs rise and family members share a floater.
"""

import math
from datetime import date

from app.engine.calculator import calculate_claim, per_day_limit
from app.extraction.parsing import inr
from app.models import (AdequacyCheck, AdequacyInput, AdequacyResult, BillCategory, BillItem, ClaimInput, Note)
from app.rules import rule_for


def _ids(group: str, on: date) -> list[str]:
    rule = rule_for(group, on)
    return [rule.id] if rule else []


def sample_bill(total: float, rent: float, days: int = 5) -> list[BillItem]:
    """A big hospital bill: the room for `days`, medicines and tests (30%), the rest doctor, nursing and OT."""
    room = min(rent * days, total * 0.25)
    medicines = round(total * 0.3)
    return [BillItem(description="Room rent", amount=room, category=BillCategory.room_rent),
            BillItem(description="Medicines and tests", amount=medicines, category=BillCategory.pharmacy),
            BillItem(description="Doctor, nursing and OT charges", amount=total - room - medicines,
                     category=BillCategory.professional_fees)]


def _round_up(amount: float, step: float = 100_000) -> float:
    return math.ceil(amount / step) * step


def check_adequacy(inp: AdequacyInput) -> AdequacyResult:
    t, on = inp.terms, inp.on
    cover = t.sum_insured + t.cumulative_bonus_amount
    checks: list[AdequacyCheck] = []
    needed = [t.sum_insured]
    prop = _ids("proportionate_scope", on)

    # 1. Room rent against today's rents
    if t.room_rent_waiver or t.room_rent.kind == "none":
        checks.append(AdequacyCheck(name="Room rent", status="ok",
                                    explanation="No room-rent limit, so no proportionate cut whatever room you take."))
    else:
        limit = per_day_limit(t.room_rent, t.sum_insured, None)
        if limit is None:
            checks.append(AdequacyCheck(name="Room rent", status="warn", rule_ids=prop, explanation=(
                f"Your limit is a room category ({t.room_rent.category or 'set by the policy'}). Ask the hospital what "
                "that category costs; a bigger room cuts other charges in proportion.")))
        elif inp.room_rent_per_day > limit:
            ratio = limit / inp.room_rent_per_day
            fix = ""
            if t.room_rent.kind == "percent_of_si" and t.room_rent.percent:
                need = _round_up(inp.room_rent_per_day / (t.room_rent.percent / 100))
                needed.append(need)
                fix = f" A sum insured of {inr(need)} would cover this room, or a room-rent waiver add-on removes the limit."
            checks.append(AdequacyCheck(name="Room rent", status="bad", rule_ids=prop, explanation=(
                f"Your limit is {inr(limit)}/day but a single room costs {inr(inp.room_rent_per_day)}/day. Taking it, "
                f"doctor, nursing and OT charges on every claim are paid at only {ratio:.0%}.{fix}")))
        else:
            checks.append(AdequacyCheck(name="Room rent", status="ok", rule_ids=prop, explanation=(
                f"Your limit of {inr(limit)}/day covers a {inr(inp.room_rent_per_day)}/day room.")))

    # 2. One big claim today
    if inp.major_treatment_cost > cover:
        checks.append(AdequacyCheck(name="A big claim today", status="bad", explanation=(
            f"A {inr(inp.major_treatment_cost)} hospitalisation is {inr(inp.major_treatment_cost - cover)} more than "
            f"your cover of {inr(cover)}. The family pays the rest.")))
    else:
        checks.append(AdequacyCheck(name="A big claim today", status="ok", explanation=(
            f"Your cover of {inr(cover)} pays a {inr(inp.major_treatment_cost)} hospitalisation, with "
            f"{inr(cover - inp.major_treatment_cost)} to spare.")))

    # 3. The same claim in a few years
    future = inp.major_treatment_cost * (1 + inp.medical_inflation_percent / 100) ** inp.years_ahead
    needed.append(_round_up(future))
    checks.append(AdequacyCheck(
        name=f"The same claim in {inp.years_ahead} years", status="warn" if future > cover else "ok", explanation=(
            f"At {inp.medical_inflation_percent:g}% a year medical inflation it would cost about {inr(future)}"
            + (f", {inr(future - cover)} more than your cover. Cover bought today buys less each year."
               if future > cover else ", still within your cover."))))

    # 4. A family sharing one sum insured
    people = len(t.members) or (2 if t.policy_kind == "family_floater" else 1)
    if t.policy_kind == "family_floater" and people >= 3:
        two = 2 * inp.major_treatment_cost
        needed.append(_round_up(min(two, future * 1.5)))
        checks.append(AdequacyCheck(name="Family sharing one cover", status="warn" if two > cover else "ok",
                                    explanation=(
            f"{people} people share {inr(cover)}. Two big claims in one year would need {inr(two)}"
            + (": the second one may find the cover used up." if two > cover else ", which your cover can pay."))))

    recommended = max(needed)
    bad = [c for c in checks if c.status != "ok"]
    verdict = "underinsured" if bad else "adequate"
    headline = (f"Underinsured: {len(bad)} of {len(checks)} checks fail. Consider about {inr(recommended)} of cover."
                if bad else "Your cover is enough for the costs you entered.")

    example = None
    if t.sum_insured > 0:
        claim = ClaimInput(admission_date=on, diagnosis="planned surgery", is_pre_existing=False, room_days=5,
                           items=sample_bill(inp.major_treatment_cost, inp.room_rent_per_day))
        example = calculate_claim(t, claim)

    notes = [
        Note(level="info", text=(
            "Home insurance uses an 'average clause': insure a house for less than its value and every claim is cut in "
            "proportion. Retail health policies do not; instead the room-rent limit and the sum insured do the cutting, "
            "as the example claim shows.")),
        Note(level="info", text=(
            "Ways to fix it: a higher sum insured at renewal (the increase has its own waiting periods), a room-rent "
            "waiver add-on, or a super top-up, which pays big bills above a deductible for a smaller premium.")),
        Note(level="info", text=(
            f"Medical inflation ({inp.medical_inflation_percent:g}% a year) and the costs entered are assumptions: "
            "change them to your city's figures.")),
    ]
    return AdequacyResult(verdict=verdict, headline=headline, checks=checks, recommended_sum_insured=recommended,
                          room_cut_example=example, notes=notes)
