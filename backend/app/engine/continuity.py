"""Cover continuity: keep a family covered when employer cover ends (new job, retirement) or when porting.

Employer (group) cover usually ends on the last working day. A fresh personal policy then starts every waiting
period again, so an illness the family already has can go without cover for years. This compares the ways out,
with the date each kind of illness is covered again and the gaps in between:

- convert the group cover to the same insurer's individual policy (credit for the time already covered)
- buy a personal policy now, while the employer cover still runs (its waiting periods run in the meantime)
- buy a personal policy after the employer cover ends
- port a personal policy to another insurer (credit up to the old sum insured)
"""

from datetime import date, timedelta

from app.engine.cover import age_on
from app.engine.dates import add_months
from app.engine.disclosure import as_members
from app.engine.premium import quote
from app.extraction.parsing import inr
from app.models import ContinuityInput, ContinuityOption, ContinuityResult, Note, Plan, QuoteInput, WaitDate
from app.rules import rule_for

SENIOR_AGE = 60


def _fmt(d: date) -> str:
    return d.strftime("%d %b %Y")


def _waits(inp: ContinuityInput, plan: Plan, start: date, credit_since: date | None, credit_si: float,
           old_ends: date | None) -> list[WaitDate]:
    """When each kind of illness is covered under a policy starting on `start`. With credit, waiting periods count
    from `credit_since` (continuous earlier cover) up to `credit_si`."""
    w = plan.terms.waiting
    base = credit_since or start
    covered_until = old_ends  # the old cover protects the family until this day
    out: list[WaitDate] = []

    def add(label: str, covered_from: date, can_gap: bool = True) -> None:
        covered_from = max(covered_from, start)
        gap = can_gap and covered_until is not None and covered_from > covered_until + timedelta(days=1)
        out.append(WaitDate(label=label, covered_from=covered_from, gap=gap))

    add("Accidents", start)
    initial = start if credit_since else start + timedelta(days=w.initial_days)
    add(f"Any new illness (first {w.initial_days} days)" if not credit_since else "Any new illness (no initial waiting with credit)",
        initial)
    if w.specific_disease_months:
        names = ", ".join(w.specific_diseases[:4]) or "listed illnesses"
        add(f"Listed illnesses such as {names} ({w.specific_disease_months} months)",
            add_months(base, w.specific_disease_months))
    for m in inp.people:
        for c in m.conditions:
            if c.since is not None and c.since >= start:
                continue
            if w.pre_existing_months is None:
                continue
            if credit_since and c.since is not None and c.since >= credit_since:
                add(f"{m.name}: {c.name} (began during the earlier cover, so not pre-existing)", start)
            else:
                add(f"{m.name}: {c.name} (pre-existing, {w.pre_existing_months} months)",
                    add_months(base, w.pre_existing_months))
    if credit_since and inp.sum_insured > credit_si > 0:
        # The credited amount still covers in the meantime, so this is less cover, not no cover.
        add(f"Pre-existing illnesses above {inr(credit_si)} (the extra {inr(inp.sum_insured - credit_si)} waits afresh)",
            add_months(start, w.pre_existing_months or 0), can_gap=False)
    return out


def _uncovered(waits: list[WaitDate], old_ends: date) -> list[str]:
    out = []
    for wd in waits:
        if wd.gap:
            days = (wd.covered_from - old_ends).days - 1
            out.append(f"{wd.label}: no cover from {_fmt(old_ends + timedelta(days=1))} to "
                       f"{_fmt(wd.covered_from - timedelta(days=1))} ({days} days)")
    return out


def _gap_days(waits: list[WaitDate], old_ends: date) -> int:
    return sum((wd.covered_from - old_ends).days - 1 for wd in waits if wd.gap)


def _quote(inp: ContinuityInput, plan: Plan, start: date):
    try:
        return quote(plan, QuoteInput(members=inp.people, sum_insured=inp.sum_insured, zone=inp.zone, on=start))
    except ValueError:
        return None


def plan_continuity(inp: ContinuityInput, plan: Plan) -> ContinuityResult:
    ends = inp.cover_ends
    day_after = ends + timedelta(days=1)
    if inp.family and not inp.people:
        # Judge the look-back from the earliest start any option has, so no illness is missed.
        inp = inp.model_copy(update={"people": as_members(inp.family, min(inp.on, day_after))})
    days_left = (ends - inp.on).days
    options: list[ContinuityOption] = []
    notes: list[Note] = []
    group = inp.event in ("leaving_job", "retiring")
    since_text = f" since {_fmt(inp.cover_since)}" if inp.cover_since else ""

    def priced(key, title, start, credit_since, credit_si, points, rule_ids, decision=None, with_quote=True):
        waits = _waits(inp, plan, start, credit_since, credit_si, ends)
        q = _quote(inp, plan, start) if with_quote else None
        dec = decision or (q.decision if q else None)
        gaps = _uncovered(waits, ends)
        tone = "bad" if dec == "decline" else "warn" if gaps or dec == "refer" else "good"
        options.append(ContinuityOption(key=key, title=title, start=start, premium=q.total_premium if q else None,
                                        decision=dec, waits=waits, uncovered=gaps, tone=tone, points=points,
                                        rule_ids=rule_ids))
        if q:
            for n in q.notes:
                if n.level in ("bad", "warn") and n not in notes:
                    notes.append(n)

    if group:
        convert_points = [
            f"Ask HR and the insurer today for the conversion form and the deadline in writing; apply before {_fmt(ends)}."
            if days_left >= 0 else
            f"The group cover ended on {_fmt(ends)}. Ask the insurer at once whether conversion is still possible.",
            "Only with the same insurer, on its own individual plan: compare its price with the plan below.",
            "The insurer can underwrite you afresh: declare every illness (use the Disclosure check).",
        ]
        if inp.cover_since:
            years = round((ends - inp.cover_since).days / 365.25, 1)
            convert_points.insert(1, f"Waiting periods count from {_fmt(inp.cover_since)}: {years} years of group cover "
                                     f"are credited, up to the group sum insured of {inr(inp.cover_sum_insured)}.")
        else:
            convert_points.insert(1, "Add the date your group cover began to see the waiting-period credit.")
        priced("convert", "Convert the group cover to an individual policy (same insurer)", day_after,
               inp.cover_since, inp.cover_sum_insured, convert_points, ["GROUP-MIGRATE", "PORT-01"], decision="refer",
               with_quote=False)
        if days_left > 0:
            ran = min(days_left, 3650)
            priced("buy_now", f"Buy {plan.name} now, while the employer cover still runs", inp.on, None, 0, [
                f"Its waiting periods run for {ran} days while the employer cover still protects you.",
                "You pay both for a while, but illnesses are covered sooner after the job ends.",
                "Keep it when you join a new employer: a personal policy stays yours, and its credits build up.",
            ], [])
        priced("buy_after", f"Buy {plan.name} after the employer cover ends", day_after, None, 0, [
            "Every waiting period starts on the first day of the new policy.",
            "Illnesses the family already has wait the full pre-existing period with no cover from the old policy.",
        ], [])
    else:
        priced("port", f"Port to {plan.name} at renewal", day_after, inp.cover_since, inp.cover_sum_insured, [
            f"Apply to the new insurer well before {_fmt(ends)}: starting about 45 days ahead leaves time for underwriting.",
            "If the port is not approved in time, renew the old policy: never let it lapse. You can port next year.",
            f"Credit for your cover{since_text} carries over up to your old sum insured of {inr(inp.cover_sum_insured)}.",
        ], ["PORT-01", "SI-ENHANCE"])
        priced("buy_after", f"Buy {plan.name} as a fresh policy instead", day_after, None, 0, [
            "Every waiting period and the moratorium start again: only sensible if porting is refused.",
        ], [])

    def key_fn(o: ContinuityOption):
        order = {"convert": 0, "port": 0, "buy_now": 1, "buy_after": 2}
        decline = 1 if o.decision == "decline" else 0
        return (decline, _gap_days(o.waits, ends), order[o.key])

    best = min(options, key=key_fn)
    checklist = ([
        "Ask HR for the exact last day of the group cover, whether conversion is offered, and its deadline, in writing.",
        "Keep the group policy number, your member ID and a letter showing the dates you were covered: they prove continuity.",
        "Finish planned treatment or check-ups the group cover pays for before it ends.",
        "Declare every illness on the new proposal form (see the Disclosure check).",
        "Start the new cover no later than the day after the old one ends.",
    ] if group else [
        "Apply to the new insurer about 45 days before renewal, with your current policy and claim history.",
        "Declare every illness again on the new insurer's form (see the Disclosure check).",
        "Until the new insurer confirms the port in writing, keep the old policy ready to renew on time.",
    ])
    oldest = max(age_on(m.birth_date, day_after) for m in inp.people)
    if oldest >= SENIOR_AGE:
        senior = rule_for("senior_premium_cap", inp.on)
        notes.append(Note(level="info", rule_ids=[senior.id] if senior else [], text=(
            f"The eldest member will be {oldest}. Plans for older people often have a co-pay and need medical tests; "
            "after you buy, a rise of more than 10% a year in the premium for senior citizens needs IRDAI consultation.")))
    if inp.event == "retiring":
        notes.append(Note(level="info", text=(
            "Some employers offer retiree health cover: ask HR before you leave. It usually costs less to keep cover "
            "running than to buy at a higher age.")))
    if days_left < 0:
        headline = f"The cover ended {-days_left} days ago, on {_fmt(ends)}. Act now."
    else:
        what = "employer cover" if group else "current policy's renewal"
        headline = f"Your {what} {'ends' if group else 'is due'} on {_fmt(ends)}: {days_left} days left."
    return ContinuityResult(headline=headline, days_left=days_left, plan_name=plan.name, options=options,
                            best=best.key, checklist=checklist, notes=notes)
