"""A worked story through a health policy's life, computed by the same engines the app uses:
plan defined -> bought -> claim -> life changes -> underinsured? -> reassessed -> endorsement -> later claims.

It is the health version of "Rahul insures his house, claims for a fire, renovates, and updates his policy".
"""

from datetime import date, timedelta

from app.engine.adequacy import check_adequacy, sample_bill
from app.engine.calculator import calculate_claim
from app.engine.changes import copay_text, room_text
from app.engine.cover import age_on
from app.engine.dates import add_months
from app.engine.eligibility import check_eligibility
from app.engine.endorse import _quote_total, endorse
from app.engine.premium import issue_policy
from app.extraction.parsing import inr
from app.models import (AdequacyInput, BillCategory, BillItem, ClaimInput, EligibilityInput, EndorsementRequest, Journey,
                        JourneyStep, Member, MemberCondition, Plan, PolicyTerms, QuoteInput)

START = date(2021, 4, 1)
CHANGE = date(2026, 4, 1)


def _fmt(d: date) -> str:
    return d.strftime("%d %b %Y")


def _renewed(t: PolicyTerms, start: date, plan: Plan) -> PolicyTerms:
    """The same policy renewed for the year starting `start`: credits carry on, the premium is re-rated."""
    out = t.model_copy(update={"period_start": start, "period_end": add_months(start, 12) - timedelta(days=1)})
    out.annual_premium, _ = _quote_total(plan, out, start, set(), {})
    return out


def build_journey(plan: Plan) -> Journey:
    steps: list[JourneyStep] = []
    t0 = plan.terms
    w = t0.waiting

    # 1. The insurer defines the plan
    steps.append(JourneyStep(stage="1. Policy creation", title=f"The insurer defines '{plan.name}'", text=(
        f"{plan.insurer} sets the cover rules and how the premium is priced. Every later step is decided by these "
        "rules."), facts=[
        ("Room rent", room_text(t0.room_rent, plan.base_sum_insured) + f" (for {inr(plan.base_sum_insured)} cover)"),
        ("Co-pay", copay_text(t0)),
        ("Waiting periods", f"{w.initial_days} days for any illness, {w.specific_disease_months} months for listed "
                            f"illnesses, {w.pre_existing_months} months for pre-existing illnesses; none for accidents"),
        ("Exclusions", f"{len(t0.exclusions)}, e.g. {t0.exclusions[0].lower()}" if t0.exclusions else "none"),
        ("Premium", f"by age band, e.g. {inr(plan.age_bands[2].premium)} a year at age 26-35 for "
                    f"{inr(plan.base_sum_insured)}; x sum-insured factor x zone; family members after the first at "
                    f"{plan.extra_member_percent:g}%"),
        ("Underwriting", "; ".join(f"{u.label}: {u.action}" + (f" +{u.loading_percent:g}%" if u.loading_percent else "")
                                   for u in plan.underwriting[:4])),
    ], rule_ids=["WAIT-ACCIDENT", "PED-36"]))

    # 2. Purchase
    priya = Member(name="Priya", relation="self", birth_date=date(1991, 6, 15))
    arjun = Member(name="Arjun", relation="spouse", birth_date=date(1988, 3, 10),
                   conditions=[MemberCondition(name="Hypertension")])
    buy = QuoteInput(members=[priya, arjun], sum_insured=500_000, zone="A", on=START)
    terms, q, _ = issue_policy(plan, buy)
    steps.append(JourneyStep(stage="2. Policy purchase", title="Priya and Arjun buy a family floater", text=(
        f"They live in Bengaluru and choose {inr(500_000)} of cover from {_fmt(START)}. Arjun declares high blood "
        "pressure, so the insurer accepts him with a loading and a waiting period for it."), facts=[
        *[(s.name, f"{inr(s.amount)}: {s.detail}") for s in q.steps],
        ("Underwriting", "; ".join(f"{m.name}: {m.decision}" + (f" ({' '.join(m.notes)})" if m.notes else "")
                                   for m in q.members)),
        ("Premium", f"{inr(q.total_premium)} a year"),
    ], tone="good", rule_ids=["GST-HEALTH", "FREELOOK-01"]))

    # 3. First claim
    adm = date(2021, 10, 12)
    bill = [BillItem(description="Room rent", amount=13_500, category=BillCategory.room_rent),
            BillItem(description="Medicines and tests", amount=46_500, category=BillCategory.pharmacy),
            BillItem(description="Surgeon, nursing and OT charges", amount=100_000, category=BillCategory.professional_fees)]
    el = check_eligibility(EligibilityInput(terms=terms, admission_date=adm, diagnosis="appendicitis", member="Arjun",
                                            is_pre_existing=False, stay_hours=72))
    paid = calculate_claim(terms, ClaimInput(admission_date=adm, diagnosis="appendicitis", member="Arjun",
                                             is_pre_existing=False, room_days=3, items=bill))
    steps.append(JourneyStep(stage="3. Claim submission", title="Six months later: Arjun's appendix surgery", text=(
        f"Admitted on {_fmt(adm)} for 3 days in a {inr(4_500)}/day room; the bill is {inr(paid.total_billed)}. "
        "The system checks each condition, then works out the payout."), facts=[
        *[(c.name, f"{c.status}: {c.explanation}") for c in el.conditions],
        ("Settlement", f"insurer pays {inr(paid.insurer_pays)}, family pays {inr(paid.you_pay)}"),
    ], tone="good" if el.verdict != "not_eligible" else "bad", rule_ids=["HOSP-24"]))

    # 4. Five years on: life changes
    anaya = Member(name="Anaya", relation="daughter", birth_date=date(2025, 11, 20))
    diabetes = MemberCondition(name="Diabetes", since=date(2025, 2, 10))
    current = _renewed(terms, add_months(CHANGE, -12), plan)
    steps.append(JourneyStep(stage="4. Property modification", title="Five years later, the family has changed", text=(
        "In health insurance the 'property' is the family. Since buying the policy they renewed it every year without "
        "a change, but:"), facts=[
        ("New illness", f"Priya was diagnosed with diabetes on {_fmt(diabetes.since)}, after the policy began"),
        ("New member", f"Their daughter Anaya was born on {_fmt(anaya.birth_date)}"),
        ("Older", f"Priya is now {age_on(priya.birth_date, CHANGE)}, Arjun {age_on(arjun.birth_date, CHANGE)}"),
        ("Costs", f"A single room near them now costs {inr(7_500)}/day; a big surgery about {inr(600_000)}"),
    ], tone="info"))

    # 5. Underinsurance
    ad = check_adequacy(AdequacyInput(terms=_renewed(current, CHANGE, plan), on=CHANGE, room_rent_per_day=7_500,
                                      major_treatment_cost=600_000))
    big = ClaimInput(admission_date=date(2026, 9, 15), diagnosis="diabetes complication", member="Priya", room_days=5,
                     items=sample_bill(600_000, 7_500))
    not_updated = calculate_claim(_renewed(current, CHANGE, plan), big)
    steps.append(JourneyStep(stage="5. What if they do not update?", title=ad.headline, text=(
        "The same policy, renewed unchanged, against today's costs. Priya is admitted on 15 Sep 2026 for a diabetes "
        f"complication: 5 days in a {inr(7_500)} room, a {inr(600_000)} bill."), facts=[
        *[(c.name, c.explanation) for c in ad.checks],
        ("Claim settlement", f"insurer pays {inr(not_updated.insurer_pays)}; the family pays {inr(not_updated.you_pay)}"
                             + (f" (room above the limit: other charges paid at {not_updated.proportion_applied:.0%})"
                                if not_updated.proportion_applied else "")),
    ], tone="bad", rule_ids=["PROP-01"]))

    # 6. Reassessment
    req = EndorsementRequest(on=CHANGE, via="renewal", sum_insured=1_000_000, add_members=[anaya],
                             addons=["room_rent_waiver"], new_conditions={"Priya": [diabetes]}, claims_last_year=0)
    e = endorse(current, req, plan, number="END-DEMO-02")
    steps.append(JourneyStep(stage="6. Policy reassessment", title="They ask to update the policy at renewal", text=(
        f"Raise the cover to {inr(1_000_000)}, add Anaya, add the room-rent waiver, and declare Priya's diabetes. "
        "The insurer re-rates the premium and underwrites only what the rules allow."), facts=[
        *[(p.reason, (("+" if p.change > 0 else "-") + inr(abs(p.change))) if p.change else "no change")
          for p in e.premium_changes],
        ("New premium", f"{inr(e.old_premium)} -> {inr(e.new_premium)} a year"),
        *[(f"Underwriting: {u.member} ({u.applies_to})", f"{u.decision}. {u.explanation}") for u in e.underwriting],
    ], tone="warn", rule_ids=["RENEW-01", "RENEW-LOAD", "SI-ENHANCE"]))

    # 7. Endorsement
    new = e.new_terms
    layers = e.change.layers
    steps.append(JourneyStep(stage="7. Policy endorsement", title=f"Endorsement {e.number} is issued", text=(
        "The insurer approves the changes and issues an endorsement. The old version is kept: a claim for an "
        f"admission before {_fmt(CHANGE)} is still judged on it."), facts=[
        *[(f"Cover part: {l.label}", f"{inr(l.amount)}; illness from {_fmt(l.initial_until)}, pre-existing illness "
                                     f"from {_fmt(l.ped_until)}") for l in layers if l.initial_until and l.ped_until],
        ("Anaya", f"covered from {_fmt(CHANGE)}; her waiting periods start that day"),
        ("Status", "approved" if e.approved else "needs review"),
    ], tone="good", rule_ids=["SI-ENHANCE"]))

    # 8. Future claims
    after = calculate_claim(new, big)
    later = calculate_claim(new, big.model_copy(update={"admission_date": date(2029, 5, 10)}))
    baby_early = check_eligibility(EligibilityInput(terms=new, admission_date=date(2026, 4, 20), diagnosis="pneumonia",
                                                    member="Anaya", is_pre_existing=False, stay_hours=48))
    baby_late = check_eligibility(EligibilityInput(terms=new, admission_date=date(2026, 6, 10), diagnosis="pneumonia",
                                                   member="Anaya", is_pre_existing=False, stay_hours=48,
                                                   estimated_bill=80_000))
    accident = calculate_claim(new, ClaimInput(admission_date=date(2026, 5, 1), diagnosis="fracture", is_accident=True,
                                               member="Arjun", room_days=5, items=sample_bill(900_000, 7_500)))
    steps.append(JourneyStep(stage="8. Future claim settlement", title="Later claims use the updated policy", text=(
        "The same rules engine, now with the endorsed terms and their dates."), facts=[
        ("Priya, diabetes, 15 Sep 2026", f"insurer pays {inr(after.insurer_pays)} (was {inr(not_updated.insurer_pays)}): "
         "no room cut any more, but only the original cover can be used because diabetes began before the increase"),
        ("Same claim on 10 May 2029", f"insurer pays {inr(later.insurer_pays)}: the pre-existing waiting on the extra "
                                      "cover is over"),
        ("Anaya, pneumonia, 20 Apr 2026", baby_early.headline),
        ("Anaya, pneumonia, 10 Jun 2026", baby_late.headline),
        ("Arjun, accident, 1 May 2026", f"{inr(accident.total_billed)} bill: insurer pays {inr(accident.insurer_pays)}; "
                                        "accidents can use all the cover at once"),
    ], tone="good", rule_ids=["SI-ENHANCE", "WAIT-ACCIDENT"]))

    steps.append(JourneyStep(stage="Takeaway", title="A policy is not static", text=(
        "The rules decide eligibility and payout at each point, and change when the family changes. Updating the "
        "policy on time, and knowing when each part of the new cover starts, is what protects the family."),
        tone="info"))
    return Journey(title="A family's health policy, from purchase to endorsement", steps=steps)
