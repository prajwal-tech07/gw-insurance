"""Several policies, one hospital bill: which order to claim in.

Each policy works out, line by line under its own terms, what it would pay for each
bill line (waiting periods, IRDAI lists, room-rent and ICU limits). Policies are then
claimed in order. Each one settles only the part of each line that is still unpaid and
that it admits itself, then applies its own sub-limit, deductible, co-pay and cover left
(IRDAI: the disallowed amount can be claimed under another policy, which settles it under
its own terms). So a later policy never pays for an item it would not pay for itself,
such as a List I item. A top-up's deductible counts what earlier policies paid.

Every order is tried (at most 5! = 120) and ranked by your out-of-pocket cost, then the
bonus you lose.
"""

from itertools import permutations

from app.engine.calculator import LineLevel, claim_level, line_level, rupees
from app.models import ClaimInput, OptimizeInput, OptimizeResult, OrderResult, PolicyForClaim, PolicyPayout

TOP_UPS = ("top_up", "super_top_up")


def _deductible(p: PolicyForClaim) -> float:
    if p.terms.policy_kind == "super_top_up":
        return max(0.0, p.terms.deductible - p.deductible_already_met)
    return p.terms.deductible


def _cover_left(p: PolicyForClaim, lv: LineLevel | None = None) -> float:
    """Cover this policy has left for this claim (a recent increase may still be in its waiting periods)."""
    si = lv.usable_si if lv is not None else p.terms.sum_insured
    return max(0.0, si + p.terms.cumulative_bonus_amount - p.si_already_used)


def _claim_for(p: PolicyForClaim, claim: ClaimInput) -> ClaimInput:
    update = {"si_already_used": p.si_already_used, "deductible_already_met": p.deductible_already_met}
    if p.eligible_category_rent_per_day is not None:
        update["eligible_category_rent_per_day"] = p.eligible_category_rent_per_day
    return claim.model_copy(update=update)


def _run(order: tuple[PolicyForClaim, ...], levels: dict[str, LineLevel], claims: dict[str, ClaimInput],
         lines_net: list[float]) -> OrderResult:
    total = sum(lines_net)
    residual = list(lines_net)
    paid = 0.0
    payouts = []
    for p in order:
        lv = levels[p.label]
        pays = 0.0
        if not lv.blocked:
            settle = [min(line.payable, left) for line, left in zip(lv.lines, residual)]
            settled = sum(settle)
            if settled > 0:
                deductible = _deductible(p)
                if p.terms.policy_kind in TOP_UPS:
                    deductible = max(0.0, deductible - paid)  # earlier payments count towards a top-up's deductible
                pays = claim_level(p.terms, claims[p.label], settled, [], [],
                                   deductible=deductible, available=_cover_left(p, lv))
                pays = max(0.0, min(pays, total - paid))
                share = pays / settled
                residual = [left - s * share for left, s in zip(residual, settle)]
        paid += pays
        lost = p.terms.no_claim_bonus_at_risk if pays > 0 and p.terms.policy_kind != "group" else 0.0
        payouts.append(PolicyPayout(label=p.label, pays=round(pays, 2), bonus_lost=lost))
    return OrderResult(order=[p.label for p in order], payouts=payouts, total_paid=round(paid, 2),
                       out_of_pocket=round(total - paid, 2), bonus_lost=sum(x.bonus_lost for x in payouts))


def optimize(inp: OptimizeInput) -> OptimizeResult:
    labels = [p.label for p in inp.policies]
    if len(set(labels)) != len(labels):
        raise ValueError("Give each policy a different name.")
    claims = {p.label: _claim_for(p, inp.claim) for p in inp.policies}
    levels = {p.label: line_level(p.terms, claims[p.label]) for p in inp.policies}
    first = levels[inp.policies[0].label]
    lines_net = [line.net for line in first.lines]  # the same for every policy
    total = sum(lines_net)

    by_label = {p.label: p for p in inp.policies}

    def rank(r: OrderResult) -> tuple[float, float, int, float]:
        # Tie-breaks: employer (group) policies first, as they usually carry no bonus to protect;
        # then base policies before top-ups, the order in which claims are normally filed.
        groups_first = sum(i for i, label in enumerate(r.order) if by_label[label].terms.policy_kind == "group")
        top_ups_last = -sum(i * _deductible(by_label[label]) for i, label in enumerate(r.order))
        return (r.out_of_pocket, r.bonus_lost, groups_first, top_ups_last)

    results = sorted((_run(order, levels, claims, lines_net) for order in permutations(inp.policies)), key=rank)
    best, worst = results[0], results[-1]

    used = [x for x in best.payouts if x.pays > 0]
    explanation = []
    if first.discount > 0:
        explanation.append(f"The hospital's discount of {rupees(first.discount)} is taken off first; "
                           f"the bill to settle is {rupees(total)}.")
    if not used:
        explanation.append("None of these policies is likely to pay this bill (check waiting periods and terms).")
    else:
        steps = ", then ".join(f"{x.label} ({rupees(x.pays)})" for x in used)
        explanation.append(f"Claim {steps}.")
        explanation.append(f"You pay {rupees(best.out_of_pocket)} of the {rupees(total)} bill.")
        if best.bonus_lost:
            explanation.append(f"You lose about {rupees(best.bonus_lost)} of no-claim bonus.")
        else:
            explanation.append("No no-claim bonus is lost.")
    if worst.out_of_pocket > best.out_of_pocket or worst.bonus_lost > best.bonus_lost:
        explanation.append(
            f"The worst order ({' then '.join(worst.order)}) would cost you {rupees(worst.out_of_pocket - best.out_of_pocket)} "
            f"more and lose {rupees(max(0.0, worst.bonus_lost - best.bonus_lost))} more bonus.")
    explanation.append("Each insurer settles under its own terms and never pays for an item it would not pay for "
                       "itself; together they never pay more than the bill.")
    for label, lv in levels.items():
        explanation.extend(f"{label}: {i.message}" for i in lv.issues if i.code == "category_rent_needed")
    return OptimizeResult(total_billed=round(total, 2), best=best, all_orders=results, explanation=explanation,
                          rule_ids=["MULTI-01"])
