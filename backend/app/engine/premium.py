"""Premium for a plan, worked out in steps the customer can follow, and the policy a purchase issues.

Steps: each member's age-band rate (plus any loading for a declared illness) -> family floater (eldest in full,
others at a share) -> sum-insured factor -> zone -> co-pay discount -> add-ons -> GST. Underwriting decides, for
each member joining, whether the insurer accepts, loads the premium, declines, or needs to review.
"""

from datetime import date, timedelta

from app.engine.changes import copay_text, room_text
from app.engine.cover import age_on
from app.engine.dates import add_months
from app.extraction.parsing import inr
from app.models import Member, MemberQuote, Note, Plan, PolicyTerms, PremiumStep, Quote, QuoteInput, UnderwritingRule
from app.rules import rule_for

ZONE_TEXT = {"A": "zone A (metro cities)", "B": "zone B (other large cities)", "C": "zone C (rest of India)"}


def band_for(plan: Plan, age: int) -> tuple[str, float]:
    lo = 0
    bands = sorted(plan.age_bands, key=lambda b: b.max_age)
    for b in bands:
        if age <= b.max_age:
            return (f"{lo}-{b.max_age}" if b.max_age < 120 else f"{lo}+"), b.premium
        lo = b.max_age + 1
    return f"{bands[-1].max_age}+", bands[-1].premium


def si_factor(plan: Plan, si: float) -> float:
    pts = sorted((f.sum_insured, f.factor) for f in plan.si_factors)
    if not pts:
        return (si / plan.base_sum_insured) ** 0.6
    if si <= pts[0][0]:
        return pts[0][1] * (si / pts[0][0]) ** 0.6
    for (s1, f1), (s2, f2) in zip(pts, pts[1:]):
        if si <= s2:
            return f1 + (f2 - f1) * (si - s1) / (s2 - s1)
    s, f = pts[-1]
    return f * (si / s) ** 0.5


def match_rule(plan: Plan, condition: str) -> UnderwritingRule | None:
    text = condition.lower()
    return next((r for r in plan.underwriting if any(k in text for k in r.keywords)), None)


def copay_for(plan: Plan, copay: float) -> tuple[float, float, str]:
    """The co-pay used, its discount, and a note if the plan forced a different co-pay."""
    options = {float(k): v for k, v in plan.copay_discounts.items()}
    if copay in options:
        return copay, options[copay], ""
    if copay == 0 and options:
        forced = min(options)
        return forced, options[forced], f"This plan has a compulsory {forced:g}% co-pay."
    raise ValueError(f"{plan.name} offers a co-pay of {', '.join(f'{k:g}%' for k in sorted(options))} only.")


def underwrite(plan: Plan, member: Member, age: int, on: date, joining: bool,
               conditions: list[str] | None = None) -> tuple[str, float, list[str]]:
    """Decision, loading % and notes for one member. `conditions` limits which declared illnesses are looked at."""
    decision, loading, notes = "accept", 0.0, []
    if joining:
        if age > plan.max_entry_age:
            return "decline", 0, [f"Age {age} is above this plan's entry age of {plan.max_entry_age}."]
        if age < plan.min_entry_age:
            return "decline", 0, [f"This plan is for people aged {plan.min_entry_age} or more."]
        if (on - member.birth_date).days < plan.min_entry_age_days:
            decision = "refer"
            notes.append(f"Children can join from {plan.min_entry_age_days} days old; the insurer reviews earlier cover "
                         "(some plans cover a newborn under maternity cover).")
        if age >= plan.medical_tests_from_age:
            notes.append(f"Aged {plan.medical_tests_from_age} or more: a medical check-up is needed before cover starts.")
    names = conditions if conditions is not None else [c.name for c in member.conditions]
    for name in names:
        rule = match_rule(plan, name)
        if rule is None:
            if decision != "decline":
                decision = "refer"
            notes.append(f"{name}: not on the insurer's standard list, so an underwriter reviews it.")
        elif rule.action == "decline":
            decision = "decline"
            notes.append(f"{name}: {rule.label} is not accepted by this plan.")
        elif rule.action == "load":
            loading += rule.loading_percent
            if decision == "accept":
                decision = "load"
            notes.append(f"{name}: premium +{rule.loading_percent:g}%; covered after the pre-existing disease waiting.")
        else:
            notes.append(f"{name}: accepted; covered after the pre-existing disease waiting.")
    return decision, loading, notes


def quote(plan: Plan, inp: QuoteInput, joining: set[str] | None = None,
          conditions: dict[str, list[str]] | None = None, join_on: date | None = None) -> Quote:
    """Premium for these members. `joining` = names underwritten as new joiners (None: everyone, as at purchase).
    `conditions` = per member, the declared illnesses to underwrite (None: all of a joiner's, none of others').
    `join_on` = the day joiners join, if not the rating date (a mid-term change is rated at the period start)."""
    on = inp.on
    copay, copay_disc, copay_note = copay_for(plan, inp.copay_percent)
    addon_map = {a.key: a for a in plan.addons}
    unknown = [a for a in inp.addons if a not in addon_map]
    if unknown:
        raise ValueError(f"{plan.name} does not offer the add-on(s): {', '.join(unknown)}.")

    rows = []
    for m in inp.members:
        is_joining = joining is None or m.name in joining
        when = (join_on or on) if is_joining else on
        age = age_on(m.birth_date, when)
        band, base = band_for(plan, age)
        conds = (conditions or {}).get(m.name) if conditions is not None else None
        if conds is None and not is_joining:
            conds = []
        decision, loading, notes = underwrite(plan, m, age, when, is_joining, conds)
        rows.append([m, age, band, base, loading, decision, notes, base * (1 + loading / 100)])

    steps: list[PremiumStep] = []
    total = sum(r[7] for r in rows)
    steps.append(PremiumStep(name="Rate for each member by age", amount=round(total), detail="; ".join(
        f"{r[0].name} (age {r[1]}, band {r[2]}): {inr(r[3])}" + (f" +{r[4]:g}% loading" if r[4] else "") for r in rows)
        + f". Rates are for {inr(plan.base_sum_insured)} of cover in zone A."))

    order = sorted(range(len(rows)), key=lambda i: -rows[i][7])
    weights = [0.0] * len(rows)
    for rank, i in enumerate(order):
        weights[i] = 1.0 if rank == 0 else plan.extra_member_percent / 100
    floater = sum(rows[i][7] * weights[i] for i in range(len(rows)))
    if len(rows) > 1:
        steps.append(PremiumStep(name="Family floater", amount=round(floater), detail=(
            f"One sum insured shared by {len(rows)} people: {rows[order[0]][0].name} (highest rate) in full, each other "
            f"member at {plan.extra_member_percent:g}% of their rate.")))

    f_si = si_factor(plan, inp.sum_insured)
    f_zone = plan.zone_factors.get(inp.zone, 1.0)
    f_copay = 1 - copay_disc / 100
    addon_pct = sum(addon_map[a].loading_percent for a in inp.addons)
    f_addon = 1 + addon_pct / 100
    running = floater * f_si
    steps.append(PremiumStep(name="Sum insured", amount=round(running),
                             detail=f"{inr(inp.sum_insured)} of cover: x{f_si:.2f} of the {inr(plan.base_sum_insured)} rate."))
    running *= f_zone
    steps.append(PremiumStep(name="Where you live", amount=round(running),
                             detail=f"{ZONE_TEXT[inp.zone]}: x{f_zone:.2f}. Hospital costs are higher in metros."))
    if copay:
        running *= f_copay
        steps.append(PremiumStep(name="Co-pay discount", amount=round(running),
                                 detail=f"You pay {copay:g}% of every claim: premium -{copay_disc:g}%."))
    if inp.addons:
        running *= f_addon
        steps.append(PremiumStep(name="Add-ons", amount=round(running), detail="; ".join(
            f"{addon_map[a].name} +{addon_map[a].loading_percent:g}%" for a in inp.addons)))
    net = round(running)
    gst_rule = rule_for("health_gst", on)
    gst_pct = 0.0 if gst_rule else 18.0
    gst = round(net * gst_pct / 100)
    steps.append(PremiumStep(name="GST", amount=net + gst, rule_ids=[gst_rule.id] if gst_rule else [], detail=(
        "0%: individual and family health policies are exempt from GST from 22 Sep 2025." if gst_rule else
        "18% GST (premiums paid before 22 Sep 2025).")))

    common = f_si * f_zone * f_copay * f_addon
    members = [MemberQuote(name=r[0].name, age=r[1], band=r[2], premium=round(r[7] * weights[i] * common),
                           loading_percent=r[4], decision=r[5], notes=r[6]) for i, r in enumerate(rows)]
    decisions = {m.decision for m in members}
    decision = "decline" if "decline" in decisions else "refer" if "refer" in decisions else "accept"
    notes = [Note(level="info", text=f"{plan.insurer}: rates are examples for this demonstration, not a real insurer's.")]
    if copay_note:
        notes.append(Note(level="info", text=copay_note))
    for m in members:
        if m.decision in ("decline", "refer"):
            notes.append(Note(level="bad" if m.decision == "decline" else "warn",
                              text=f"{m.name}: " + " ".join(m.notes)))
    inp2 = inp.model_copy(update={"copay_percent": copay})
    return Quote(plan_id=plan.id, plan_name=plan.name, sum_insured=inp.sum_insured, zone=inp.zone, members=members,
                 steps=steps, net_premium=net, gst_percent=gst_pct, gst=gst, total_premium=net + gst,
                 decision=decision, notes=notes, terms=build_terms(plan, inp2, net + gst))


def build_terms(plan: Plan, inp: QuoteInput, premium: float) -> PolicyTerms:
    t = plan.terms.model_copy(deep=True)
    t.policy_name = plan.name
    t.insurer = plan.insurer
    t.sum_insured = inp.sum_insured
    t.policy_kind = "family_floater" if len(inp.members) > 1 else "individual"
    t.copay_percent = inp.copay_percent
    t.consumables_cover = t.consumables_cover or "consumables" in inp.addons
    t.room_rent_waiver = t.room_rent_waiver or "room_rent_waiver" in inp.addons
    t.plan_id, t.zone, t.addons, t.annual_premium = plan.id, inp.zone, list(inp.addons), premium
    t.members = [m.model_copy(deep=True) for m in inp.members]
    t.si_increases, t.history = [], []
    return t


def issue_policy(plan: Plan, inp: QuoteInput) -> tuple[PolicyTerms, Quote, str]:
    """The policy a purchase creates (one-year period from `inp.on`) and its schedule as a document."""
    q = quote(plan, inp)
    if q.decision != "accept" and any(m.decision in ("decline", "refer") for m in q.members):
        reasons = " ".join(n.text for n in q.notes if n.level in ("bad", "warn"))
        raise ValueError(f"The insurer cannot issue this policy as asked. {reasons}")
    start = inp.on
    t = q.terms
    t.first_inception_date = t.period_start = start
    t.period_end = add_months(start, 12) - timedelta(days=1)
    for m in t.members:
        m.since = m.since or start
    return t, q, schedule(t, q, plan)


def _fmt(d: date | None) -> str:
    return d.strftime("%d %b %Y") if d else "-"


def schedule(t: PolicyTerms, q: Quote, plan: Plan) -> str:
    w = t.waiting
    lines = [
        "POLICY SCHEDULE",
        f"{plan.name} - {plan.insurer}",
        f"Policy period: {_fmt(t.period_start)} to {_fmt(t.period_end)}",
        f"Type: {t.policy_kind.replace('_', ' ')}   Sum insured: {inr(t.sum_insured)}   Premium zone: {t.zone}",
        "",
        "Insured members:",
        *[f"  - {m.name} ({m.relation}), born {_fmt(m.birth_date)}, age {mq.age}"
          + (f"; declared: {', '.join(c.name for c in m.conditions)}" if m.conditions else "")
          for m, mq in zip(t.members, q.members)],
        "",
        "Premium:",
        *[f"  {s.name}: {inr(s.amount)} ({s.detail})" for s in q.steps],
        f"  Total premium: {inr(q.total_premium)} a year",
        "",
        "Key terms:",
        f"  Room rent: {'no limit (waiver add-on)' if t.room_rent_waiver else room_text(t.room_rent, t.sum_insured)}",
        f"  Co-pay: {copay_text(t)}",
        f"  Waiting periods: {w.initial_days} days initial; {w.pre_existing_months} months pre-existing; "
        f"{w.specific_disease_months} months listed illnesses"
        + (f"; {w.maternity_months} months maternity" if w.maternity_months else ""),
        f"  Add-ons: {', '.join(t.addons) or 'none'}",
        f"  Exclusions: {len(t.exclusions)} listed in the policy wording",
        "",
        "Free look: you may review the policy and cancel it within 30 days of receiving it (IRDAI rule FREELOOK-01).",
    ]
    return "\n".join(lines)
