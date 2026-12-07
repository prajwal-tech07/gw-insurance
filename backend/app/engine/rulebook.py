"""A policy explained as a rulebook: what it covers, its limits, your share, waiting periods,
exclusions, when you can claim, the protections IRDAI gives you, and the policy's change history.
Terms that go against an IRDAI rule are flagged.
"""

from datetime import date

from app.engine.calculator import per_day_limit, sub_limit_cap
from app.engine.changes import copay_text, room_text
from app.engine.cover import age_on, cover_layers
from app.engine.dates import add_months, months_between
from app.engine.renewal import grace_days
from app.extraction.parsing import inr
from app.models import PolicyTerms, Rulebook, RulebookItem, RulebookSection
from app.rules import rule_for

KIND = {"individual": "Individual", "family_floater": "Family floater (one sum insured shared by the family)",
        "group": "Group / employer policy", "top_up": "Top-up (pays above a deductible, per claim)",
        "super_top_up": "Super top-up (pays once the year's bills pass the deductible)"}


def _fmt(d: date | None) -> str:
    return d.strftime("%d %b %Y") if d else "not set"


def _ids(group: str, on: date) -> list[str]:
    rule = rule_for(group, on)
    return [rule.id] if rule else []


def build_rulebook(terms: PolicyTerms, today: date | None = None) -> Rulebook:
    today = today or date.today()
    t, w = terms, terms.waiting
    I = RulebookItem  # noqa: E741

    # 1. What is covered
    layers = cover_layers(t)
    cover = [I(title="Sum insured", value=inr(t.sum_insured), status="ok" if t.sum_insured > 0 else "warn",
               meaning="The most the insurer pays in a policy year for all claims together."
               if t.sum_insured > 0 else "Missing: add it, or no claim can be worked out.")]
    if len(layers) > 1:
        cover.append(I(title="How the cover was built up", rule_ids=_ids("si_enhancement", today),
                       value="; ".join(f"{inr(l.amount)} since {_fmt(l.since)}" for l in layers),
                       meaning="Each increase has its own waiting periods, counted from the day it was added."))
    if t.cumulative_bonus_amount:
        cover.append(I(title="Cumulative (no-claim) bonus", value=inr(t.cumulative_bonus_amount),
                       meaning="Extra cover earned for claim-free years, added to the sum insured."))
    cover.append(I(title="Policy type", value=KIND[t.policy_kind], meaning=(
        f"Pays only after {inr(t.deductible)} of bills." if t.policy_kind in ("top_up", "super_top_up") else
        "Pays from the first rupee of an admissible claim, after any co-pay or deductible.")))
    if t.annual_premium:
        cover.append(I(title="Premium", value=f"{inr(t.annual_premium)} a year",
                       meaning=("Set by the plan's rating: age bands, sum insured, zone, family size, co-pay and add-ons."
                                if t.plan_id else "What you pay each year for this cover.")))
    cover.append(I(title="Policy period", value=f"{_fmt(t.period_start)} to {_fmt(t.period_end)}",
                   status="info" if t.period_end else "warn", rule_ids=_ids("health_grace", today), meaning=(
                       f"Renew by the end date; a {grace_days(t.premium_mode)}-day grace period keeps every credit."
                       if t.period_end else "Add the period to get renewal reminders and check cover on a date.")))
    if t.pre_hospitalisation_days or t.post_hospitalisation_days:
        cover.append(I(title="Before and after hospitalisation",
                       value=f"{t.pre_hospitalisation_days or 0} days before, {t.post_hospitalisation_days or 0} days after",
                       meaning="Tests, medicines and visits in these windows are paid as part of the hospital claim."))

    # 2. Limits
    limits = []
    room = per_day_limit(t.room_rent, t.sum_insured)
    limits.append(I(title="Room rent", value="Waived by add-on" if t.room_rent_waiver else room_text(t.room_rent, t.sum_insured),
                    rule_ids=_ids("proportionate_scope", today), status="ok" if t.room_rent_waiver or t.room_rent.kind == "none" else "info",
                    meaning=("No room limit." if t.room_rent_waiver or t.room_rent.kind == "none" else
                             f"Choose a room within {inr(room)}/day. " if room else "Choose a room in this category. ")
                    + ("" if t.room_rent_waiver or t.room_rent.kind == "none" else
                       "A pricier room cuts doctor, nursing and OT charges in the same proportion, not just the rent.")))
    if t.icu_limit.kind != "none":
        limits.append(I(title="ICU", value=room_text(t.icu_limit, t.sum_insured), rule_ids=_ids("proportionate_icu", today),
                        meaning="ICU charges above this per day are not paid; other charges are not cut because of it."))
    for s in t.sub_limits:
        cap = sub_limit_cap(s, t.sum_insured)
        limits.append(I(title=f"Sub-limit: {s.name}", value=inr(cap) if cap else "set",
                        meaning=f"The most paid for {s.name.lower()} treatment, whatever the bill."))
    limits.append(I(title="Consumables (gloves, masks...)", value="Covered by add-on" if t.consumables_cover else "Not covered",
                    rule_ids=_ids("standard_lists", today), status="ok" if t.consumables_cover else "info",
                    meaning="IRDAI List I items are paid only with a consumables add-on; List II-IV items must be "
                            "included in other charges, never billed separately."))

    # 3. Your share
    share = [I(title="Co-pay", value=copay_text(t), meaning=(
        f"You pay {t.copay_percent:g}% of every admissible amount." if t.copay_percent else "None: the insurer pays the full admissible amount."))]
    if t.deductible and t.policy_kind not in ("top_up", "super_top_up"):
        share.append(I(title="Deductible", value=inr(t.deductible), meaning=f"You bear the first {inr(t.deductible)} of a claim."))

    # 4. Waiting periods
    start = t.first_inception_date
    waiting = []

    def ends(months: int | None) -> str:
        return f"; over on {_fmt(add_months(start, months))}" if start and months else ""

    waiting.append(I(title="Initial waiting", value=f"{w.initial_days} days" + (f"; over on {_fmt(date.fromordinal(start.toordinal() + w.initial_days))}" if start else ""),
                     rule_ids=_ids("accident_waiting", today),
                     meaning="Only accidents are covered in the first days of a new policy."))
    cap = rule_for("ped_max_waiting", t.period_start or today)
    over_cap = bool(cap and cap.months and w.pre_existing_months and w.pre_existing_months > cap.months)
    waiting.append(I(title="Pre-existing diseases", value=(f"{w.pre_existing_months} months" + ends(w.pre_existing_months))
                     if w.pre_existing_months else "not found", status="warn" if over_cap or not w.pre_existing_months else "info",
                     rule_ids=[cap.id] if cap else [], meaning=(
                         f"Longer than IRDAI's cap of {cap.months} months for policies from {_fmt(cap.effective_from)}: ask the insurer."
                         if over_cap else "Illnesses you had before the policy are covered only after this.")))
    if w.specific_disease_months:
        waiting.append(I(title="Specific diseases", value=f"{w.specific_disease_months} months" + ends(w.specific_disease_months),
                         rule_ids=_ids("accident_waiting", today),
                         meaning=f"Applies to: {', '.join(w.specific_diseases) or 'the policy list'}. Not to accidents."))
    if w.maternity_months:
        waiting.append(I(title="Maternity", value=f"{w.maternity_months} months" + ends(w.maternity_months),
                         meaning="Delivery and pregnancy costs are covered only after this."))
    mora = rule_for("moratorium", today)
    if mora and mora.months:
        done = start and months_between(start, today) >= mora.months
        waiting.append(I(title="Moratorium", rule_ids=[mora.id], status="ok" if done else "info",
                         value=(f"reached on {_fmt(add_months(start, mora.months))}" if done else
                                f"from {_fmt(add_months(start, mora.months))}" if start else "add the start date"),
                         meaning=f"After {mora.months} months of continuous cover, a claim cannot be refused for "
                                 "non-disclosure, except proven fraud."))

    # 5. Exclusions
    exclusions = [I(title=e, value="Excluded", meaning="Not paid. A rejection must quote the exact clause.",
                    rule_ids=_ids("rejection_process", today)) for e in t.exclusions[:15]]
    if not exclusions:
        exclusions.append(I(title="Exclusions", value="none saved", status="warn",
                            meaning="Add the policy's exclusions so claims can be checked against them."))

    # 6. When you can claim
    conditions = [
        I(title="Hospitalisation", value="24 hours or more, or day care", rule_ids=_ids("hospitalisation_definition", today),
          meaning="At least 24 consecutive hours as an in-patient, except listed day-care treatments."),
        I(title="Policy in force", value="on the admission date", rule_ids=_ids("health_grace", today),
          meaning="Cover in the grace period is guaranteed only if you pay the premium in instalments."),
        I(title="Waiting periods over", value="for this illness", rule_ids=_ids("accident_waiting", today),
          meaning="Accidents are covered from day one; illnesses after the waiting periods above."),
        I(title="Cashless approval", value="within 1 hour; discharge within 3 hours", rule_ids=_ids("cashless_timelines", today),
          meaning="If discharge approval is late, extra hospital charges are the insurer's."),
        I(title="Documents", value="collected by the insurer", rule_ids=_ids("documents", today),
          meaning="The insurer or TPA must collect documents from the hospital; a claim cannot be rejected for want of documents."),
    ]

    # 7. Protections
    protections = [
        I(title="Renewal", value="cannot be refused for claims", rule_ids=_ids("health_renewal", today),
          meaning="No fresh underwriting at renewal unless you raise the sum insured, and then only on the increase."),
        I(title="Porting / migration", value="credits move with you", rule_ids=_ids("portability_credits", today),
          meaning="Waiting periods served, bonus and moratorium months carry over, up to the old sum insured."),
        I(title="Free look", value="30 days", rule_ids=_ids("free_look", today),
          meaning="Review a new policy's terms and cancel within 30 days of receiving it."),
        I(title="Rejection", value="needs a committee and a clause", rule_ids=_ids("rejection_process", today),
          meaning="A claim can be rejected only with the Claims Review Committee's approval, quoting the policy clause."),
    ]

    members = [I(title=f"{m.name} ({m.relation})", value=f"age {age_on(m.birth_date, today)}, covered since "
                  f"{_fmt(m.since or t.first_inception_date)}", status="info", meaning=(
                      ("Joined after the policy began: waiting periods count from the joining date. "
                       if m.since and t.first_inception_date and m.since > t.first_inception_date else "")
                      + ("Declared: " + ", ".join(c.name + (f" (diagnosed {_fmt(c.since)})" if c.since else "")
                                                   for c in m.conditions) + "." if m.conditions else
                         "No illness declared."))) for m in t.members]

    sections = [RulebookSection(key="cover", title="What is covered", items=cover),
                RulebookSection(key="limits", title="Limits on what is paid", items=limits),
                RulebookSection(key="share", title="Your share of each claim", items=share),
                RulebookSection(key="waiting", title="Waiting periods", items=waiting),
                RulebookSection(key="exclusions", title="Not covered", items=exclusions),
                RulebookSection(key="conditions", title="When you can claim", items=conditions),
                RulebookSection(key="protections", title="Your protections under IRDAI rules", items=protections)]
    if members:
        sections.insert(1, RulebookSection(key="members", title="Who is covered", items=members))
    if t.history:
        sections.append(RulebookSection(key="history", title="Changes to this policy", items=[
            I(title=f"{_fmt(h.on)} ({h.via.replace('_', ' ')})", value=f"{len(h.summary)} change(s)",
              meaning="; ".join(h.summary) or "No term changed.") for h in t.history]))
    warns = sum(i.status == "warn" for s in sections for i in s.items)
    summary = (f"{t.policy_name}: {inr(t.sum_insured)} of cover, {KIND[t.policy_kind].split(' (')[0].lower()} policy"
               + (f" with {t.insurer}" if t.insurer else "") + ". "
               + (f"{warns} point(s) need attention." if warns else "No term conflicts with the IRDAI rules checked."))
    return Rulebook(policy_name=t.policy_name, summary=summary, sections=sections)
