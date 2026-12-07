"""Cover added after a policy began.

When the sum insured is raised, waiting periods start again for the extra amount only
(rule SI-ENHANCE). So a claim can use each part ("layer") of the cover only if that
layer's own waiting periods are over on the admission date. The original cover is
checked by the normal waiting-period rules; this module checks the later layers.
"""

from dataclasses import dataclass
from datetime import date

from app.engine.dates import months_between
from app.engine.text import matching_terms, significant_words
from app.engine.waiting import check_waiting
from app.extraction.parsing import inr
from app.models import Issue, Member, PolicyTerms
from app.rules import rule_for


@dataclass
class Layer:
    amount: float
    since: date | None
    label: str
    is_base: bool


def _fmt(d: date) -> str:
    return d.strftime("%d %b %Y")


def cover_layers(terms: PolicyTerms) -> list[Layer]:
    """The original cover and each later increase, oldest first."""
    added = sum(x.amount for x in terms.si_increases)
    base = max(0.0, terms.sum_insured - added)
    out = [Layer(base, terms.first_inception_date, "Original cover", True)]
    for x in sorted(terms.si_increases, key=lambda x: x.since):
        out.append(Layer(x.amount, x.since, f"Added on {_fmt(x.since)}", False))
    return out


def layer_terms(terms: PolicyTerms, since: date) -> PolicyTerms:
    """The policy as it applies to cover that started on `since` (all waiting periods start then)."""
    return terms.model_copy(update={"first_inception_date": since, "si_increases": []})


def pre_existing_for(start: date | None, is_pre_existing: bool | None, condition_since: date | None) -> bool | None:
    """Is the illness pre-existing for cover that started on `start`? A diagnosis date decides it exactly:
    an illness diagnosed after the policy began is not pre-existing for it, but is for cover added later."""
    if condition_since is not None and start is not None:
        return condition_since < start
    return is_pre_existing


def find_member(terms: PolicyTerms, name: str | None) -> Member | None:
    if not name:
        return None
    key = name.strip().lower()
    return next((m for m in terms.members if m.name.strip().lower() == key), None)


def age_on(birth: date, on: date) -> int:
    return max(0, months_between(birth, on) // 12)


def terms_for_member(terms: PolicyTerms, member: Member | None) -> PolicyTerms:
    """The policy as it applies to one member: someone who joined later starts every waiting period on the day they
    joined, for all the cover that existed then; increases after that keep their own dates."""
    if member is None or member.since is None or terms.first_inception_date is None             or member.since <= terms.first_inception_date:
        return terms
    later = [x for x in terms.si_increases if x.since > member.since]
    return terms.model_copy(update={"first_inception_date": member.since, "si_increases": later})


def member_condition(member: Member | None, diagnosis: str):
    """The member's declared condition this diagnosis is about, if any."""
    if member is None or not diagnosis:
        return None
    for c in member.conditions:
        words = significant_words(c.name)
        if (words and matching_terms(diagnosis, words)) or c.name.strip().lower() in diagnosis.lower():
            return c
    return None


def resolve_patient(terms: PolicyTerms, admission: date, member_name: str | None, diagnosis: str,
                    is_pre_existing: bool | None, condition_since: date | None, patient_age: int | None):
    """Fill in a claim from the member record: their own cover dates, age, and whether the illness was declared."""
    member = find_member(terms, member_name)
    terms = terms_for_member(terms, member)
    if member is not None:
        if patient_age is None:
            patient_age = age_on(member.birth_date, admission)
        cond = member_condition(member, diagnosis)
        if cond is not None and condition_since is None and is_pre_existing is None:
            if cond.since is None:
                is_pre_existing = True
            else:
                condition_since = cond.since
    return terms, member, is_pre_existing, condition_since, patient_age


def usable_cover(terms: PolicyTerms, admission: date, diagnosis: str = "", is_accident: bool = False,
                 is_pre_existing: bool | None = None, condition_since: date | None = None) -> tuple[float, list[Issue]]:
    """Sum insured this claim can use, and why any later increase cannot be used yet."""
    rule = rule_for("si_enhancement", admission)
    rule_ids = [rule.id] if rule else []
    usable = 0.0
    issues: list[Issue] = []
    for layer in cover_layers(terms):
        if layer.is_base or layer.since is None:
            usable += layer.amount
            continue
        if admission < layer.since:
            issues.append(Issue(level="info", code="si_increase_later", rule_ids=rule_ids, message=(
                f"{inr(layer.amount)} of cover was added on {_fmt(layer.since)}, after this admission, so it does not count.")))
            continue
        ped = pre_existing_for(layer.since, is_pre_existing, condition_since)
        statuses = [s for s in check_waiting(layer_terms(terms, layer.since), admission, diagnosis, is_accident,
                                             ped) if not s.name.startswith("Moratorium")]
        blocked = [s for s in statuses if s.status == "blocked"]
        if blocked:
            ends = max((s.covered_from for s in blocked if s.covered_from), default=None)
            issues.append(Issue(level="warn", code="si_increase_waiting", rule_ids=rule_ids, message=(
                f"{inr(layer.amount)} of your cover was added on {_fmt(layer.since)}. Waiting periods start again on added "
                f"cover ({blocked[0].name.lower()}), so this claim cannot use it"
                + (f" until {_fmt(ends)}." if ends else "."))))
            continue
        unsure = [s for s in statuses if s.status == "unknown" and s.covered_from and admission < s.covered_from]
        if unsure:
            issues.append(Issue(level="warn", code="si_increase_unsure", rule_ids=rule_ids, message=(
                f"{inr(layer.amount)} of your cover was added on {_fmt(layer.since)}. If this condition existed before "
                f"then, that part can be used only from {_fmt(unsure[0].covered_from)}.")))
        usable += layer.amount
    if any(i.code == "si_increase_waiting" for i in issues):
        issues.append(Issue(level="warn", code="si_usable", rule_ids=rule_ids, message=(
            f"This claim can use {inr(usable)} of the {inr(terms.sum_insured)} sum insured (plus any bonus).")))
    return usable, issues


def for_patient(terms: PolicyTerms, claim):
    """A ClaimInput resolved against the member record (idempotent)."""
    t, _, ped, since, age = resolve_patient(terms, claim.admission_date, claim.member, claim.diagnosis,
                                            claim.is_pre_existing, claim.condition_since, claim.patient_age)
    if (ped, since, age) == (claim.is_pre_existing, claim.condition_since, claim.patient_age):
        return t, claim
    return t, claim.model_copy(update={"is_pre_existing": ped, "condition_since": since, "patient_age": age})
