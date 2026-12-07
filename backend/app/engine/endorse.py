"""Policy modification: the health version of "I renovated my house, update my cover".

A request (raise the sum insured, add or remove a member, move city, change co-pay or add-ons, declare a new
illness) is reassessed the way an insurer would:
  - cover: what changes term by term, when each new part of the cover can be used, payouts before/after;
  - underwriting: a new member is underwritten in full; a higher sum insured only on the increase (RENEW-01);
    an illness that began after the policy started is never a reason to load or exclude at renewal (RENEW-LOAD);
  - premium: re-rated step by step (age band, sum insured, members, zone, co-pay, add-ons) so each part of the
    change in premium has a reason; mid-term changes are charged pro rata;
then an endorsement document is drafted. Saving it keeps the old version for claims before the change.
"""

from datetime import date, timedelta

from app.engine.changes import VIA_LABEL, simulate_change
from app.engine.cover import age_on
from app.engine.dates import add_months
from app.engine.premium import match_rule, quote
from app.extraction.parsing import inr
from app.models import (ChangeInput, EndorsementRequest, EndorsementResult, Member, Plan, PolicyTerms, PremiumChange,
                        QuoteInput, TermChange, UnderwritingDecision)
from app.rules import rule_for


def _fmt(d: date | None) -> str:
    return d.strftime("%d %b %Y") if d else "-"


def _ids(*groups: str, on: date) -> list[str]:
    return [r.id for g in groups if (r := rule_for(g, on))]


def target_terms(terms: PolicyTerms, req: EndorsementRequest) -> PolicyTerms:
    """The policy as asked for (before cover layers and history are worked out)."""
    t = (req.new_terms or terms).model_copy(deep=True)
    if req.sum_insured:
        t.sum_insured = req.sum_insured
    removed = {n.strip().lower() for n in req.remove_members}
    members = [m.model_copy(deep=True) for m in terms.members if m.name.strip().lower() not in removed]
    for name, conds in req.new_conditions.items():
        m = next((x for x in members if x.name.strip().lower() == name.strip().lower()), None)
        if m is None:
            raise ValueError(f"{name} is not a member of this policy.")
        m.conditions.extend(c.model_copy() for c in conds)
    for new in req.add_members:
        if any(x.name.strip().lower() == new.name.strip().lower() for x in members):
            raise ValueError(f"{new.name} is already on the policy.")
        members.append(new.model_copy(update={"since": new.since or req.on}, deep=True))
    t.members = members
    if t.members:
        t.policy_kind = "family_floater" if len(t.members) > 1 and t.policy_kind == "individual" else t.policy_kind
    if req.via != "mid_term":
        t.period_start = req.on
        t.period_end = add_months(req.on, 12) - timedelta(days=1)
    if req.zone:
        t.zone = req.zone
    if req.copay_percent is not None:
        t.copay_percent = req.copay_percent
    if req.addons is not None:
        t.addons = list(req.addons)
        t.room_rent_waiver = "room_rent_waiver" in req.addons
        t.consumables_cover = "consumables" in req.addons or (terms.consumables_cover and "consumables" not in terms.addons)
    return t


def _member_changes(old: PolicyTerms, new: PolicyTerms, on: date) -> list[TermChange]:
    out = []
    old_names = {m.name for m in old.members}
    new_names = {m.name for m in new.members}
    for m in new.members:
        if m.name not in old_names:
            out.append(TermChange(field="members", label="Member added", before="-",
                                  after=f"{m.name} ({m.relation}, age {age_on(m.birth_date, on)})", effect="neutral",
                                  explanation=f"Covered from {_fmt(m.since)}. Every waiting period counts from that day for "
                                              f"{m.name}, even though the policy is older."))
    for m in old.members:
        if m.name not in new_names:
            out.append(TermChange(field="members", label="Member removed", before=m.name, after="-", effect="neutral",
                                  explanation=f"{m.name} is no longer covered from {_fmt(on)}."))
    olds = {m.name: m for m in old.members}
    for m in new.members:
        before = olds.get(m.name)
        added, pre = declared_split(old, m)
        if pre:
            out.append(TermChange(
                field="members.conditions", label=f"Illness declared late: {m.name}", before="-",
                after=", ".join(f"{c.name} (since {_fmt(c.since)})" for c in pre), effect="worse",
                rule_ids=_ids("moratorium", on=on), explanation=(
                    f"Diagnosed before {m.name} joined, so it is pre-existing for all of the cover: it is paid only "
                    "after the pre-existing waiting from the joining date, and the insurer reviews the late declaration. "
                    "Declaring it now is still better than a claim rejected later for non-disclosure.")))
        if before and added:
            out.append(TermChange(
                field="members.conditions", label=f"Illness declared: {m.name}", before="-",
                after=", ".join(f"{c.name} (since {_fmt(c.since)})" if c.since else c.name for c in added),
                effect="neutral", rule_ids=_ids("renewal_loading", "health_renewal", on=on), explanation=(
                    "Began after the policy started, so the existing cover pays for it with no new waiting, exclusion or "
                    "loading. Only cover added from now on treats it as pre-existing.")))
    if (old.zone or new.zone) and old.zone != new.zone:
        out.append(TermChange(field="zone", label="Premium zone", before=old.zone or "-", after=new.zone or "-",
                              effect="neutral", explanation="Premiums depend on where you live; hospital costs differ."))
    if old.addons != new.addons:
        out.append(TermChange(field="addons", label="Add-ons", before=", ".join(old.addons) or "none",
                              after=", ".join(new.addons) or "none", effect="neutral",
                              explanation="Add-ons change what is paid and the premium."))
    return out


def declared_split(old: PolicyTerms, new_member: Member):
    """Illnesses newly declared for an existing member: (began after they joined, existed before they joined)."""
    before = next((o for o in old.members if o.name == new_member.name), None)
    if before is None:
        return [], []
    added = new_member.conditions[len(before.conditions):]
    join = before.since or old.first_inception_date
    pre = [c for c in added if c.since is not None and join is not None and c.since < join]
    return [c for c in added if c not in pre], pre


def carried_conditions(t: PolicyTerms, m: Member) -> list[str]:
    """Illnesses declared when the member joined: their loading stays for as long as they are insured."""
    join = m.since or t.first_inception_date
    return [c.name for c in m.conditions if c.since is None or (join is not None and c.since < join)]


def _quote_total(plan: Plan, t: PolicyTerms, on: date, joining: set[str], conditions: dict[str, list[str]],
                 join_on: date | None = None):
    conds = {m.name: carried_conditions(t, m) for m in t.members if m.name not in joining}
    conds.update(conditions)
    q = quote(plan, QuoteInput(members=t.members, sum_insured=t.sum_insured, zone=t.zone or "A",
                               copay_percent=t.copay_percent, addons=t.addons, on=on),
              joining=joining, conditions=conds, join_on=join_on)
    return q.net_premium + q.gst, q


def reprice(plan: Plan, old: PolicyTerms, new: PolicyTerms, req: EndorsementRequest):
    """Premium waterfall from the current premium to the new one, one reason per step; and the underwriting.
    Steps compare the premium before GST; GST is its own last step."""
    on = req.on
    rate_on = (old.period_start or on) if req.via == "mid_term" else on
    old_names = {m.name for m in old.members}
    joining = {m.name for m in new.members if m.name not in old_names}
    changes: list[PremiumChange] = []
    decisions: list[UnderwritingDecision] = []

    old_total, old_q = _quote_total(plan, old, old.period_start or on, set(), {})
    old_premium = old.annual_premium if old.annual_premium is not None else old_total
    if round(old_total - old_premium):
        changes.append(PremiumChange(reason="Product rates revised since the last premium (for all policyholders)",
                                     change=round(old_total - old_premium), rule_ids=_ids("renewal_loading", on=on)))
    # "q": the last full re-rating; "extra": the loading on a sum-insured increase, added on top of it.
    state = {"q": old_q, "extra": 0.0}

    def step(t: PolicyTerms, reason: str, rule_ids=None, joining_now=frozenset(), conds=None):
        _, q = _quote_total(plan, t, rate_on, set(joining_now), conds or {}, join_on=on)
        delta = q.net_premium - state["q"].net_premium
        if round(delta):
            changes.append(PremiumChange(reason=reason, change=round(delta), rule_ids=rule_ids or []))
        state["q"] = q
        return q

    # 1. Same policy, renewed: age bands move on.
    kept = [m for m in old.members if m.name in {x.name for x in new.members}]
    if req.via != "mid_term":
        start = old.period_start or on
        older = [f"{m.name} {age_on(m.birth_date, start)} -> {age_on(m.birth_date, on)}" for m in old.members
                 if age_on(m.birth_date, start) != age_on(m.birth_date, on)]
        step(old, "Older at renewal" + (f" ({'; '.join(older)})" if older else "") + ": age-band rates")
    # 2. Illnesses declared now. Began after joining: never loaded. Existed before joining but not declared then:
    #    non-disclosure, so the insurer reviews it and rates it as it would have at purchase.
    undisclosed = False
    for m in new.members:
        added, pre = declared_split(old, m)
        if pre:
            undisclosed = True
            decisions.append(UnderwritingDecision(member=m.name, applies_to="whole cover", decision="refer",
                                                  rule_ids=_ids("moratorium", on=on), explanation=(
                f"{', '.join(c.name for c in pre)} was diagnosed before {m.name} joined but not declared then. The "
                "insurer reviews it: it gets the pre-existing waiting from the joining date, any loading it would have "
                "had at purchase, and until the moratorium it can be a reason to question claims.")))
        if added:
            changes.append(PremiumChange(reason=f"{m.name}: {', '.join(c.name for c in added)} began after the policy "
                                                "started: no loading", change=0,
                                         rule_ids=_ids("renewal_loading", on=on)))
            decisions.append(UnderwritingDecision(member=m.name, applies_to="existing cover", decision="accept",
                                                  rule_ids=_ids("health_renewal", "renewal_loading", on=on), explanation=(
                "Covered under the existing cover with no new waiting, exclusion or loading: renewal cannot be "
                "re-underwritten except for a higher sum insured.")))
    if req.claims_last_year:
        changes.append(PremiumChange(reason=f"{req.claims_last_year} claim(s) last year: no loading for your own claims",
                                     change=0, rule_ids=_ids("renewal_loading", "health_renewal", on=on)))
    # 3. Members leave (the rest carry their declarations from here on).
    kept = [next(x for x in new.members if x.name == m.name) for m in kept]
    t = old.model_copy(update={"members": kept})
    if undisclosed:
        step(t, "Illness that existed before joining, declared now: rated as at purchase")
    if len(kept) != len(old.members):
        step(t, "Member(s) removed: " + ", ".join(m.name for m in old.members if m.name not in {k.name for k in kept}))
    # 4. Sum insured: underwriting on the increase only.
    if new.sum_insured != old.sum_insured:
        before_si = state["q"].net_premium
        t = t.model_copy(update={"sum_insured": new.sum_insured})
        q = step(t, f"Sum insured {inr(old.sum_insured)} -> {inr(new.sum_insured)}")
        if new.sum_insured > old.sum_insured:
            extra_premium = q.net_premium - before_si
            loading_total = 0.0
            for m in [x for x in new.members if x.name in old_names]:
                conds = [c.name for c in m.conditions if c.since is None or c.since < on]
                carried = set(carried_conditions(new, m))
                if not conds:
                    decisions.append(UnderwritingDecision(member=m.name, applies_to="the extra cover only",
                                                          decision="accept", rule_ids=_ids("health_renewal", on=on),
                                                          explanation="No illness declared: the increase is accepted."))
                    continue
                share = next((mq.premium for mq in q.members if mq.name == m.name), 0) / max(q.net_premium, 1)
                rules = [(c, match_rule(plan, c)) for c in conds]
                if any(r is None or r.action == "decline" for _, r in rules):
                    decision = "decline" if any(r and r.action == "decline" for _, r in rules) else "refer"
                    decisions.append(UnderwritingDecision(member=m.name, applies_to="the extra cover only",
                                                          decision=decision, rule_ids=_ids("health_renewal", on=on),
                                                          explanation=(
                        f"{', '.join(conds)}: the insurer may refuse or review the increase. The existing "
                        f"{inr(old.sum_insured)} continues unchanged.")))
                    continue
                pct = sum(r.loading_percent for c, r in rules if r.action == "load" and c not in carried)
                loading = extra_premium * share * pct / 100
                loading_total += loading
                decisions.append(UnderwritingDecision(
                    member=m.name, applies_to="the extra cover only", decision="load" if pct else "accept",
                    rule_ids=_ids("health_renewal", "si_enhancement", on=on), explanation=(
                        f"{', '.join(conds)} existed before the increase, so for the extra "
                        f"{inr(new.sum_insured - old.sum_insured)} it is pre-existing: fresh pre-existing waiting on the "
                        "increase" + (f", and +{pct:g}% on the extra premium only ({inr(loading)})." if pct else
                                      ". No new loading.") + f" The original {inr(old.sum_insured)} is not affected.")))
            if loading_total:
                state["extra"] += loading_total
                changes.append(PremiumChange(reason="Loading on the extra cover for declared illnesses",
                                             change=round(loading_total), rule_ids=_ids("health_renewal", on=on)))
    # 5. New members: full underwriting.
    t = t.model_copy(update={"members": new.members})
    if joining:
        q = step(t, "Member(s) added: " + ", ".join(sorted(joining)), joining_now=joining,
                 conds={m.name: [c.name for c in m.conditions] for m in new.members if m.name in joining})
        for mq in q.members:
            if mq.name in joining:
                decisions.append(UnderwritingDecision(member=mq.name, applies_to="whole cover", decision=mq.decision,
                                                      explanation=" ".join(mq.notes) or "Accepted: nothing declared."))
    # 6. Zone, co-pay, add-ons.
    for field, reason in (("zone", f"Moved to zone {new.zone}"),
                          ("copay_percent", f"Co-pay {old.copay_percent:g}% -> {new.copay_percent:g}%"),
                          ("addons", "Add-ons: " + (", ".join(new.addons) or "none"))):
        if getattr(new, field) != getattr(old, field):
            t = t.model_copy(update={field: getattr(new, field)})
            step(t, reason)
    # 7. GST on the new premium.
    net = round(state["q"].net_premium + state["extra"])
    gst_pct = state["q"].gst_percent
    gst = round(net * gst_pct / 100)
    if round(gst - old_q.gst):
        changes.append(PremiumChange(
            reason=(f"GST {old_q.gst_percent:g}% -> {gst_pct:g}%" if gst_pct != old_q.gst_percent else "GST on the new premium")
            + (" (individual health policies are exempt from 22 Sep 2025)" if gst_pct == 0 else ""),
            change=round(gst - old_q.gst), rule_ids=_ids("health_gst", on=on)))
    return round(old_premium), net + gst, changes, decisions


def endorse(terms: PolicyTerms, req: EndorsementRequest, plan: Plan | None, number: str = "PREVIEW") -> EndorsementResult:
    on = req.on
    target = target_terms(terms, req)
    change = simulate_change(ChangeInput(terms=terms, new_terms=target, on=on, via=req.via, scenario=req.scenario))
    new = change.new_terms
    change.changes = _member_changes(terms, new, on) + change.changes

    old_premium = new_premium = due = None
    premium_changes: list[PremiumChange] = []
    decisions: list[UnderwritingDecision] = []
    if plan is not None:
        old_premium, new_premium, premium_changes, decisions = reprice(plan, terms, new, req)
        new.annual_premium = new_premium
        if req.via == "mid_term" and terms.period_end and terms.period_start:
            days = (terms.period_end - terms.period_start).days + 1
            left = max(0, (terms.period_end - on).days + 1)
            due = round((new_premium - old_premium) * left / days)
        else:
            due = new_premium
    else:
        for m in new.members:
            if m.name not in {x.name for x in terms.members}:
                decisions.append(UnderwritingDecision(member=m.name, applies_to="whole cover", decision="refer",
                                                      explanation="The insurer underwrites a new member in full."))
        if new.sum_insured > terms.sum_insured:
            decisions.append(UnderwritingDecision(member="All members", applies_to="the extra cover only",
                                                  decision="refer", rule_ids=_ids("health_renewal", on=on),
                                                  explanation="The insurer may ask about health, for the increase only."))

    blockers = [d for d in decisions if d.decision == "decline" or (d.decision == "refer" and plan is not None)]
    if req.via == "mid_term" and new.sum_insured > terms.sum_insured:
        blockers.append(UnderwritingDecision(member="Policy", applies_to="sum insured", decision="refer",
                                             explanation="A higher sum insured is usually allowed only at renewal."))
    approved = not blockers

    who = ", ".join(m.name for m in new.members) or "as before"
    summary = (f"{len(change.changes)} change(s) {VIA_LABEL[req.via]} from {_fmt(on)}."
               + (f" Premium {inr(old_premium)} -> {inr(new_premium)} a year." if new_premium is not None else "")
               + (" Approved." if approved else " Needs the insurer's review: "
                  + "; ".join(f"{b.member}: {b.explanation}" for b in blockers)))
    doc = document(terms, new, change, req, number, old_premium, new_premium, due, decisions, approved, who)
    return EndorsementResult(number=number, effective=on, approved=approved, summary=summary, new_terms=new,
                             old_premium=old_premium, new_premium=new_premium, premium_changes=premium_changes,
                             premium_due_now=due, underwriting=decisions, change=change, document=doc)


def document(old: PolicyTerms, new: PolicyTerms, change, req: EndorsementRequest, number: str, old_p, new_p, due,
             decisions: list[UnderwritingDecision], approved: bool, who: str) -> str:
    lines = [
        f"ENDORSEMENT {number}" + ("" if approved else "  (DRAFT - needs the insurer's review)"),
        f"Policy: {old.policy_name}" + (f" - {old.insurer}" if old.insurer else ""),
        f"Effective from: {_fmt(req.on)}   Made: {VIA_LABEL[req.via]}",
        f"Insured members: {who}",
        "",
        "The policy is changed as follows:",
    ]
    for i, c in enumerate(change.changes, 1):
        lines.append(f"  {i}. {c.label}: {c.before} -> {c.after}. {c.explanation}")
    added = [l for l in change.layers if l.since == req.on and l.label != "Original cover"]
    for l in added:
        lines.append(f"  Conditions on the additional {inr(l.amount)}: covered for illness from {_fmt(l.initial_until)}, "
                     f"listed illnesses from {_fmt(l.specific_until)}, pre-existing illnesses from {_fmt(l.ped_until)}. "
                     "Accidents are covered at once.")
    for m in new.members:
        if m.since == req.on and m.name not in {x.name for x in old.members}:
            lines.append(f"  {m.name} is covered from {_fmt(m.since)}; all waiting periods run from that date.")
    if decisions:
        lines += ["", "Underwriting:"] + [f"  {d.member} ({d.applies_to}): {d.decision}. {d.explanation}" for d in decisions]
    if new_p is not None:
        lines += ["", f"Premium: {inr(old_p)} -> {inr(new_p)} a year."]
        if due is not None:
            lines.append(f"  Payable now: {inr(due)}" + (" (pro rata for the rest of the policy year)"
                                                        if req.via == "mid_term" else " (renewal premium)") + ".")
    lines += ["", "All other terms, conditions and exclusions are unchanged. The previous version of the policy is kept "
                  f"on record and applies to admissions before {_fmt(req.on)}."]
    return "\n".join(lines)

