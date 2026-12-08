"""The home renovation story: five years of a Home Shield policy, then a renovation, told with the real engines.

Every number comes from the same functions the app uses: issue and yearly renewals (customers.sample_policy), the
renovation assessment and endorsement (updates.assess / apply_update), the claim example, and the next renewal.
"""

from datetime import date

from app.engine.customers import first_day, sample_policy
from app.engine.rating import UNDERINSURANCE_LIMIT, rebuild_value
from app.engine.updates import _home, apply_update, assess, renew_policy
from app.models import Note, Story, StoryStep, SumLine, UpdateRequest
from app.money import inr
from app.products.catalogue import HOME_SHIELD


def _event(key: str):
    return next(e for e in HOME_SHIELD.events if e.key == key)


def home_renovation_story(today: date) -> Story:
    start = first_day("home-shield", today)
    policy, versions = sample_policy("home-shield", f"HS-{start.year}-DEMO01", today)
    holder = policy.holder.split()[0]
    first = versions[0]
    risk = first.risk
    steps = [StoryStep(
        when=first.effective_from, title=f"{holder} buys Home Shield",
        text=(f"Her {risk['built_up_sqft']:,.0f} sq ft house in {risk['city']} would cost "
              f"{inr(first.cover['building_si'])} to rebuild, so that is the building sum insured. Her belongings are "
              f"insured for {inr(first.cover['contents_si'])}. No add-ons."),
        facts=[SumLine(label="Building sum insured", amount=first.cover["building_si"]),
               SumLine(label="Contents", amount=first.cover["contents_si"]),
               SumLine(label="Premium for the year", amount=first.premium)])]

    for v in versions[1:]:
        rebuild = rebuild_value(_home(v.risk), v.period_start)
        si = v.cover["building_si"]
        ratio = si / rebuild
        tone = "good" if ratio >= 0.97 else "warn" if ratio >= UNDERINSURANCE_LIMIT else "bad"
        steps.append(StoryStep(
            when=v.effective_from, title=f"Renewal {v.effective_from.year}: nothing changed, but building costs did",
            text=(f"Rebuilding the same house now costs {inr(rebuild)}. The sum insured is still {inr(si)}: "
                  f"{ratio:.0%} of the rebuild cost." + (" She is now under-insured: any claim would be cut in "
                                                         "proportion." if ratio < UNDERINSURANCE_LIMIT else "")),
            facts=[SumLine(label="Rebuild cost", amount=rebuild), SumLine(label="Insured for", amount=si),
                   SumLine(label="Premium", amount=v.premium, note="with the claim-free discount")],
            tone=tone))

    event = _event("renovation")
    req = UpdateRequest(event="renovation", on=today, inputs=event.example)
    a = assess(policy, req, versions[-1].effective_from)
    inputs = event.example
    steps.append(StoryStep(
        when=today, title=f"{today.year - start.year} years on, {holder} renovates",
        text=(f"She adds a {inputs['added_sqft']} sq ft floor, upgrades to a premium finish, fits {inr(inputs['fixtures_added'])} "
              f"of solar panels and a modular kitchen, adds CCTV and smoke detectors, and the house is empty for "
              f"{inputs['vacant_days']} days during the work, which costs {inr(inputs['renovation_cost'])}. She asks "
              "the insurer what this means for her policy."),
        notes=[Note(level="info", text=f"{c.label}: {c.before} -> {c.after}") for c in a.risk_changes],
        tone="info"))
    steps.append(StoryStep(
        when=today, title="What the insurer finds",
        text=" ".join(f"{i.title}: {i.text}" for i in a.impacts[:2]),
        notes=[Note(level=i.level, text=f"{i.title}. {i.text}") for i in a.impacts[2:]],
        tone="bad"))
    required = [x for x in a.actions if x.kind == "required"]
    chosen = [x for x in a.actions if x.kind == "recommended" and x.chosen]
    steps.append(StoryStep(
        when=today, title="What changes in the policy",
        text=("Required: " + "; ".join(x.title for x in required) + ". Recommended: "
              + "; ".join(x.title for x in chosen) + f". {a.payable_note}"),
        facts=[SumLine(label="Premium for the year before", amount=a.before.total),
               SumLine(label="Premium for the year after", amount=a.after.total),
               SumLine(label="To pay now", amount=a.payable_now, note=f"{a.days_left} days left")],
        tone="info"))
    if a.claim_example:
        c = a.claim_example
        steps.append(StoryStep(
            when=today, title=f"Why it matters: {c.title[0].lower()}{c.title[1:]}",
            text=c.explanation,
            facts=[SumLine(label="Paid without the update", amount=c.without_update),
                   SumLine(label="Paid with the update", amount=c.with_update),
                   SumLine(label="Difference", amount=c.with_update - c.without_update)],
            tone="warn"))
    new, version, applied = apply_update(policy, req, versions[-1].effective_from)
    steps.append(StoryStep(
        when=today, title=f"Endorsement {version.number} issued",
        text=applied.decision_reason + " The old version of the policy is kept: a claim for a date before the change "
                                       "is judged on it.",
        facts=[SumLine(label="Building sum insured", amount=new.cover["building_si"]),
               SumLine(label="Premium for the year", amount=new.premium)],
        tone="good"))
    _, _, renewal = renew_policy(new, claimed=False, today=today, preview=True)
    steps.append(StoryStep(
        when=renewal.policy.period_start, title="The next renewal",
        text=" ".join(n.text for n in renewal.notes) or "Renewed on the new terms.",
        facts=[SumLine(label="Building sum insured", amount=renewal.policy.cover["building_si"]),
               SumLine(label="Premium", amount=renewal.after.total)],
        tone="good"))
    return Story(
        title=f"{policy.holder}'s house: five years, one renovation",
        intro=("How a home policy falls behind when nothing is reported, what a renovation changes, and what the update "
               "is worth when there is a claim. Every figure is worked out by the app's own engines."),
        steps=steps,
        lessons=[
            "Tell the insurer when you renovate or extend: the sum insured must follow the rebuild cost, not the "
            "market price of the house or what the work cost.",
            f"Under-insurance cuts every claim, not just a total loss: below {UNDERINSURANCE_LIMIT:.0%} of the rebuild "
            "cost, claims are paid in proportion.",
            "Building costs rise every year: without an inflation guard the sum insured falls behind even when nothing "
            "changes.",
            "Declaring an empty house keeps theft covered, and safety equipment lowers the premium.",
            "A change in the middle of the year costs only the days left.",
        ])
