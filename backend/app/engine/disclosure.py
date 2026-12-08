"""Disclosure check: what to declare on a health proposal form, and when non-disclosure stops mattering.

Non-disclosure of an illness is one of the commonest reasons claims are rejected. Before buying or porting,
this lists every fact the person gave and says whether to declare it, whether it counts as a pre-existing
disease (diagnosed or treated in the look-back period before the policy), what illness an insurer will read
from a medicine, how a plan's underwriting would treat it, and the date after which the policy can no longer
be questioned for non-disclosure (the moratorium). It also produces a dated record of what was meant to be
declared, with a fingerprint, to keep with the policy papers.
"""

import hashlib
import re
from datetime import date

from app.engine.cover import age_on
from app.engine.dates import add_months
from app.engine.premium import underwrite
from app.models import (
    DisclosureInput,
    DisclosurePerson,
    DisclosureResult,
    FactAdvice,
    HealthFact,
    Member,
    MemberCondition,
    Note,
    PersonDecision,
    Plan,
)
from app.rules import rule_for

# A medicine taken regularly tells an insurer about the illness behind it. Common examples only.
MEDICINES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"metformin|glimepiride|gliclazide|sitagliptin|vildagliptin|teneligliptin|dapagliflozin|empagliflozin"
                r"|pioglitazone|voglibose|insulin", re.I), "diabetes"),
    (re.compile(r"amlodipine|telmisartan|losartan|olmesartan|atenolol|metoprolol|ramipril|enalapril|cilnidipine"
                r"|nebivolol|chlorthalidone|hydrochlorothiazide", re.I), "hypertension"),
    (re.compile(r"thyroxine|levothyroxine|eltroxin|thyronorm|carbimazole", re.I), "thyroid disorder"),
    (re.compile(r"atorvastatin|rosuvastatin|simvastatin|fenofibrate", re.I), "high cholesterol"),
    (re.compile(r"salbutamol|budesonide|formoterol|montelukast|tiotropium|asthalin|inhaler", re.I), "asthma"),
    (re.compile(r"clopidogrel|ticagrelor|nitroglycerin|isosorbide|ecosprin", re.I), "heart disease"),
    (re.compile(r"warfarin|acitrom|apixaban|rivaroxaban|dabigatran", re.I), "a heart rhythm or clotting disorder"),
    (re.compile(r"levetiracetam|valproate|phenytoin|carbamazepine|lamotrigine", re.I), "epilepsy"),
    (re.compile(r"sertraline|escitalopram|fluoxetine|paroxetine|olanzapine|risperidone|quetiapine|lithium", re.I),
     "a mental health condition"),
    (re.compile(r"allopurinol|febuxostat", re.I), "gout"),
    (re.compile(r"methotrexate|hydroxychloroquine|sulfasalazine", re.I), "an autoimmune condition such as arthritis"),
    (re.compile(r"tamsulosin|silodosin|finasteride|dutasteride", re.I), "prostate enlargement"),
]
# Words that tell a declared condition matches what a medicine points to.
CONDITION_WORDS = {
    "diabetes": r"diabet|sugar|dm\b", "hypertension": r"hypertens|blood pressure|\bbp\b",
    "thyroid disorder": r"thyroid", "high cholesterol": r"cholesterol|lipid", "asthma": r"asthma|copd|wheez",
    "heart disease": r"heart|cardiac|coronary|angina|stent|bypass", "epilepsy": r"epilep|seizure|fits",
    "a heart rhythm or clotting disorder": r"heart|rhythm|fibrillation|clot|thromb|dvt|valve",
    "a mental health condition": r"depress|anxiety|bipolar|schizo|mental|psychiat",
    "gout": r"gout|uric", "an autoimmune condition such as arthritis": r"arthrit|lupus|autoimmune|psoria",
    "prostate enlargement": r"prostat|bph",
}
# Proposal forms usually ask whether these were EVER diagnosed, however long ago.
MAJOR = re.compile(r"cancer|tumou?r|malignan|heart|cardiac|coronary|stroke|paraly|kidney|renal|dialysis|liver"
                   r"|cirrhosis|hiv|aids|hepatitis|epilep|psychiat|mental|transplant|bypass|angioplasty|stent", re.I)
HABITS = re.compile(r"tobacco|smok|cigar|bidi|gutkha|pan masala|alcohol|drink|liquor", re.I)
KIND_TEXT = {"condition": "Illness", "medicine": "Medicine", "test": "Test result", "hospitalisation": "Hospital stay",
             "surgery": "Operation", "habit": "Habit"}


def _fmt(d: date | None) -> str:
    return d.strftime("%d %b %Y") if d else "date not known"


def medicine_condition(name: str) -> str | None:
    for pattern, condition in MEDICINES:
        if pattern.search(name):
            return condition
    return None


def _declared(facts: list[HealthFact], condition: str) -> bool:
    pattern = re.compile(CONDITION_WORDS.get(condition, re.escape(condition)), re.I)
    return any(f.kind == "condition" and pattern.search(f.name) for f in facts)


def _advise(person: str, f: HealthFact, start: date, lookback_from: date, lookback: int, rule_ids: list[str]) -> FactAdvice:
    recent = f.since is not None and f.since >= lookback_from
    after_start = f.since is not None and f.since >= start
    major = bool(MAJOR.search(f.name))
    window = f"the {lookback} months before the policy starts (since {_fmt(lookback_from)})"
    if f.kind == "habit" or HABITS.search(f.name):
        return FactAdvice(person=person, kind=f.kind, name=f.name, since=f.since, declare="must", explanation=(
            "Proposal forms ask about tobacco and alcohol. Declare how much and for how long; it may add a loading, "
            "but hiding it is a common reason for rejecting a claim."))
    if f.kind == "medicine":
        cond = medicine_condition(f.name)
        ped = None if after_start else (True if f.ongoing or recent else False)
        must = f.ongoing or recent
        text = (f"An insurer reads {f.name} as a sign of {cond}. " if cond else "")
        text += ("Medicines taken now or in " + window + " count as treatment received, so the illness behind them is "
                 "pre-existing and must be declared." if must else
                 "Stopped before the look-back period: declare it if the form asks about past treatment.")
        return FactAdvice(person=person, kind=f.kind, name=f.name, since=f.since, declare="must" if must else "should",
                          pre_existing=ped, condition=cond, explanation=text, rule_ids=rule_ids if must else [])
    if f.kind == "test":
        must = recent or f.since is None
        return FactAdvice(person=person, kind=f.kind, name=f.name, since=f.since, declare="must" if must else "should",
                          explanation=(
                              "Forms ask about tests with abnormal results. Declare the test, the date and the result; if it "
                              "led to a diagnosis, declare the illness too." if must else
                              "An older test result: declare it if the form asks about past tests, with the result."))
    if f.kind in ("hospitalisation", "surgery"):
        must = recent or major or f.since is None
        what = "hospital stay" if f.kind == "hospitalisation" else "operation"
        return FactAdvice(person=person, kind=f.kind, name=f.name, since=f.since, declare="must" if must else "should",
                          pre_existing=None, explanation=(
                              f"Forms ask about every {what}: give the reason, the hospital and the date, and attach the "
                              "discharge summary." + (" This one is serious enough that forms ask about it however long ago."
                                                      if major else "")))
    # An illness.
    if after_start:
        return FactAdvice(person=person, kind=f.kind, name=f.name, since=f.since, declare="should", pre_existing=False,
                          explanation="It began after the policy starts, so it is not a pre-existing disease. Tell the "
                                      "insurer at renewal if asked; it cannot be a reason to load your renewal premium.",
                          rule_ids=["RENEW-LOAD"])
    if f.ongoing or recent or f.since is None:
        return FactAdvice(person=person, kind=f.kind, name=f.name, since=f.since, declare="must",
                          pre_existing=True if (f.ongoing or recent) else None, explanation=(
                              f"Diagnosed or treated in {window}, or still going on: it is a pre-existing disease. Declare "
                              "it with the date it was found and the treatment. It may carry a waiting period or a loading, "
                              "but a hidden one can cost you the whole claim." if (f.ongoing or recent) else
                              "The date it was found is not known: declare it. If it was more than "
                              f"{lookback} months ago and fully treated, say so with the dates."),
                          rule_ids=rule_ids)
    return FactAdvice(person=person, kind=f.kind, name=f.name, since=f.since, declare="must" if major else "should",
                      pre_existing=False, explanation=(
                          f"Found more than {lookback} months before the policy and no longer present, so it is not a "
                          "pre-existing disease. " + ("Forms still ask whether serious illnesses like this were ever "
                                                      "diagnosed: declare it with the dates." if major else
                                                      "Declare it if the form asks about past illnesses; when in doubt, declare.")),
                      rule_ids=rule_ids)


def _lookback(start: date) -> tuple[int, date, list[str]]:
    """The pre-existing-disease look-back in force for a policy starting on `start`: months, first day, rule ids."""
    ped_rule = rule_for("ped_definition", start)
    months = ped_rule.months if ped_rule and ped_rule.months else 36
    return months, add_months(start, -months), [ped_rule.id] if ped_rule else []


def _conditions(facts: list[HealthFact], advice: list[FactAdvice]) -> list[MemberCondition]:
    """The illnesses an insurer counts as pre-existing: listed illnesses inside the look-back (or still going on),
    and the illness behind a medicine when it is not listed."""
    conds = [MemberCondition(name=a.name, since=a.since) for a in advice
             if a.kind == "condition" and a.pre_existing is not False]
    conds += [MemberCondition(name=a.condition, since=a.since) for a in advice
              if a.kind == "medicine" and a.condition and a.declare == "must" and not _declared(facts, a.condition)]
    return conds


def as_members(people: list[DisclosurePerson], start: date) -> list[Member]:
    """The family as policy members for a policy starting on `start`, with the illnesses that count as
    pre-existing under the same rules as the disclosure check."""
    lookback, lookback_from, def_ids = _lookback(start)
    out = []
    for p in people:
        advice = [_advise(p.name, f, start, lookback_from, lookback, def_ids) for f in p.facts]
        out.append(Member(name=p.name, relation=p.relation, birth_date=p.birth_date, since=None,
                          conditions=_conditions(p.facts, advice)))
    return out


def check_disclosure(inp: DisclosureInput, plan: Plan | None = None, today: date | None = None) -> DisclosureResult:
    today = today or date.today()
    start = inp.start_date
    lookback, lookback_from, def_ids = _lookback(start)
    porting = inp.via == "port"
    base = inp.continuous_since if porting and inp.continuous_since else start

    advice: list[FactAdvice] = []
    warnings: list[Note] = []
    decisions: list[PersonDecision] = []
    for p in inp.people:
        person_advice = [_advise(p.name, f, start, lookback_from, lookback, def_ids) for f in p.facts]
        advice += person_advice
        if not p.facts:
            warnings.append(Note(level="info", text=(
                f"Nothing listed for {p.name}. If there is truly nothing to declare, answer the health questions 'No', "
                "but read each one: forms also ask about tests, medicines and hospital stays.")))
        for a in person_advice:
            if a.kind == "medicine" and a.condition and a.declare == "must" and not _declared(p.facts, a.condition):
                warnings.append(Note(level="bad", rule_ids=def_ids, text=(
                    f"{p.name} takes {a.name} but no illness like {a.condition} is listed. Insurers read the medicine "
                    f"as the illness: declare {a.condition} (or what the doctor prescribed it for) as well.")))
            if a.kind == "habit" or (HABITS.search(a.name)):
                warnings.append(Note(level="warn", text=(
                    f"{p.name}: {a.name}. Tobacco and alcohol are asked about separately; declare them honestly.")))
        if plan:
            member = Member(name=p.name, relation=p.relation, birth_date=p.birth_date, since=start,
                            conditions=_conditions(p.facts, person_advice))
            age = age_on(p.birth_date, start)
            decision, loading, notes = underwrite(plan, member, age, start, True)
            decisions.append(PersonDecision(person=p.name, age=age, decision=decision, loading_percent=loading, notes=notes))
            if decision == "decline":
                warnings.append(Note(level="bad", text=(
                    f"{plan.name} would not accept {p.name}: " + " ".join(notes) + " Look for a plan that accepts this "
                    "illness (some cover it after a longer waiting period); never leave it out to get accepted.")))

    ped_covered_from = None
    if plan and plan.terms.waiting.pre_existing_months is not None:
        ped_covered_from = add_months(base, plan.terms.waiting.pre_existing_months)
    mora = rule_for("moratorium", start)
    mora_months = mora.months if mora and mora.months else 60
    moratorium_from = add_months(base, mora_months)
    mora_ids = ([mora.id] if mora else []) + (["PORT-01"] if porting else [])
    moratorium_note = (
        f"From {_fmt(moratorium_from)} ({mora_months} months of continuous cover"
        + (f" counted from {_fmt(base)}, carried over by porting" if porting and inp.continuous_since else "")
        + "), the insurer cannot reject a claim or question the policy for non-disclosure, except for proven fraud. "
        "Until then, an illness that was not declared can be used to reject a claim or cancel the policy. A break in "
        "cover starts the count again.")
    if porting and not inp.continuous_since:
        warnings.append(Note(level="warn", rule_ids=["PORT-01"], text=(
            "Add the date your continuous cover began: porting carries its waiting-period credit and moratorium months over.")))

    checklist = [
        "Fill in the proposal form yourself, or read every answer before you sign. If an agent fills it, check each "
        "health question: a 'No' you did not give is still treated as your answer.",
        "Declare every item marked 'must declare' below, with dates and treatment. Attach recent reports for illnesses "
        "under control (for example HbA1c for diabetes).",
        "Ask for a copy of the completed proposal form with the policy. Check it within the 30-day free-look period and "
        "write to the insurer at once if anything is wrong or missing.",
        "Keep the declaration record below with your policy papers.",
        "Pay every renewal on time. A break in cover restarts the waiting periods and the moratorium.",
    ]
    if porting:
        checklist.insert(2, "Porting is a new proposal to the new insurer: declare everything again. Waiting-period "
                            "credit carries over only up to your old sum insured.")

    record, digest = _record(inp, plan, advice, today, moratorium_from)
    return DisclosureResult(advice=advice, warnings=warnings, decisions=decisions, plan_name=plan.name if plan else None,
                            lookback_months=lookback, lookback_from=lookback_from, ped_covered_from=ped_covered_from,
                            moratorium_from=moratorium_from, moratorium_note=moratorium_note,
                            moratorium_rule_ids=mora_ids, checklist=checklist,
                            record=record, record_hash=digest)


def _record(inp: DisclosureInput, plan: Plan | None, advice: list[FactAdvice], today: date,
            moratorium_from: date) -> tuple[str, str]:
    lines = [
        "HEALTH DECLARATION RECORD",
        f"Prepared on: {_fmt(today)}",
        f"Policy start: {_fmt(inp.start_date)} ({'porting' if inp.via == 'port' else 'new policy'}"
        + (f", continuous cover since {_fmt(inp.continuous_since)}" if inp.via == "port" and inp.continuous_since else "")
        + ")",
        f"Plan: {plan.name + ' (' + plan.insurer + ')' if plan else 'not chosen'}",
        "",
    ]
    for p in inp.people:
        lines.append(f"{p.name} ({p.relation}), born {_fmt(p.birth_date)}")
        mine = [a for a in advice if a.person == p.name]
        if not mine:
            lines.append("  - Nothing to declare")
        for a in mine:
            state = "MUST DECLARE" if a.declare == "must" else "declare if asked"
            extra = " (pre-existing)" if a.pre_existing else ""
            since = f", since {_fmt(a.since)}" if a.since else ""
            lines.append(f"  - {KIND_TEXT[a.kind]}: {a.name}{since}: {state}{extra}")
        lines.append("")
    lines += [
        f"Non-disclosure can no longer be raised after: {_fmt(moratorium_from)} (if cover stays continuous).",
        "This lists what the policyholder meant to declare. Compare it with the copy of the proposal form the insurer sends.",
    ]
    body = "\n".join(lines)
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    return body + f"\nFingerprint (SHA-256): {digest}", digest
