"""Changing a policy when the customer's life changes, renewing it, and selling it.

Each product lists the changes it handles (products/catalogue.py, `events`). A handler here works out, for one
change: the details and cover after it; what the change means for the cover (impacts); what must or should change
(actions: required changes, recommended add-ons the customer may untick, cover that no longer applies); the
documents to send; and an example claim with and without the update. `assess` prices the policy before and after
with rating.py, decides whether the insurer can approve it at once, and works out what is payable for the days left
of the period; `apply_update` issues the endorsement as a new version. `renew_policy` moves a policy to its next year
(no-claim bonus, depreciation, inflation guard) and `issue` sells one. Nothing is stored here: main.py saves what
these functions return.
"""

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal

from app.engine import documents
from app.engine.cover import age_on
from app.engine.rating import (
    CANCEL_FEE,
    HOME_DEDUCTIBLE,
    LIFE_STAGE_CAP,
    LIFE_STAGE_MAX_AGE,
    PA_RATES,
    TRAVEL_DAY_RATE,
    UNDERINSURANCE_LIMIT,
    VACANCY_DAYS,
    Context,
    HomeRisk,
    MotorRisk,
    ceil_to,
    cost_index,
    home_claim,
    idv,
    income_multiple,
    next_ncb,
    normalize_risk,
    one_year,
    parse,
    price,
    rebuild_value,
    worst,
)
from app.models import (
    BuyProductInput,
    ClaimExample,
    CustomerPolicy,
    CustomerVersion,
    Decision,
    FieldChange,
    Impact,
    Note,
    Pricing,
    Product,
    ProductEvent,
    ProductQuoteInput,
    Reason,
    RenewalResult,
    Tone,
    UpdateAction,
    UpdateAssessment,
    UpdateRequest,
)
from app.money import inr
from app.products.catalogue import CONSTRUCTION, HAZARD, HOME_SHIELD, REGION, get_product

RENEWAL_WINDOW_DAYS = 60  # renewal opens this many days before the policy ends
LIFE_STAGE_WINDOW_DAYS = 183  # a life-stage increase must be asked for within 6 months of the event
HAZARD_RANK = {"low": 0, "moderate": 1, "high": 2}


class NotApproved(Exception):
    """The insurer will not approve this as asked: an underwriter must decide, or the product cannot cover it."""


# ---------------------------------------------------------------- what a handler gets and gives back

@dataclass
class Change:
    policy: CustomerPolicy
    product: Product
    event: ProductEvent
    inputs: dict
    on: date
    current: Pricing  # the policy as it stands

    @property
    def start(self) -> date:
        return self.policy.period_start


ClaimFn = Callable[[dict], ClaimExample | None]
PayableFn = Callable[[Pricing, Pricing, int, int], tuple[float, str]]


@dataclass
class Outcome:
    risk: dict
    cover: dict
    impacts: list[Impact] = field(default_factory=list)
    actions: list[UpdateAction] = field(default_factory=list)
    documents: list[str] = field(default_factory=list)
    customer: list[str] = field(default_factory=list)  # what the customer gains
    insurer: list[str] = field(default_factory=list)  # what the insurer gains
    reasons: list[Reason] = field(default_factory=list)  # the handler's own underwriting reasons
    conditions: list[str] = field(default_factory=list)  # added to the policy when approved
    claim: ClaimExample | ClaimFn | None = None  # a function gets the final cover (after the add-on choice)
    product: Product | None = None  # set when the change converts the policy to another product
    holder: str | None = None  # set when the policy is transferred
    status: Literal["in_force", "cancelled"] = "in_force"
    payable: PayableFn | None = None  # (before, after, days left, days in period) -> (amount, note)

    def impact(self, level: Tone, title: str, text: str, rule_ids: list[str] | None = None) -> None:
        self.impacts.append(Impact(level=level, title=title, text=text, rule_ids=rule_ids or []))

    def require(self, title: str, why: str) -> None:
        self.actions.append(UpdateAction(kind="required", title=title, why=why))

    def recommend(self, product: Product, addon: str, why: str) -> None:
        name = next(a.name for a in product.addons if a.key == addon)
        self.actions.append(UpdateAction(kind="recommended", title=f"Add {name}", why=why, addon=addon))

    def remove(self, addon: str, title: str, why: str) -> None:
        self.actions.append(UpdateAction(kind="removed", title=title, why=why, addon=addon, chosen=False))

    def info(self, title: str, why: str) -> None:
        self.actions.append(UpdateAction(kind="info", title=title, why=why))

    def review(self, level: Decision, text: str) -> None:
        self.reasons.append(Reason(level=level, text=text))

    def has(self, addon: str) -> bool:
        return addon in self.cover.get("addons", [])


def _new(c: Change) -> Outcome:
    return Outcome(risk=copy.deepcopy(c.policy.risk), cover=copy.deepcopy(c.policy.cover))


def _label(options: list[tuple[str, str]], value: str) -> str:
    return next((t for v, t in options if v == value), value)


def _home(risk: dict) -> HomeRisk:
    return parse(HomeRisk, risk, "Home details")


def _motor(risk: dict) -> MotorRisk:
    return parse(MotorRisk, risk, "Vehicle details")


# ---------------------------------------------------------------- home

def home_renovation(c: Change) -> Outcome:
    out, i = _new(c), c.inputs
    r = out.risk
    old_rebuild = rebuild_value(_home(r), c.start)
    old_si = out.cover.get("building_si") or 0
    added = int(i["added_sqft"] or 0)
    fixtures = i.get("fixtures_added") or 0
    vacant = int(i.get("vacant_days") or 0)
    new_finish = i.get("new_construction")
    finish_changed = bool(new_finish) and new_finish != r["construction"]
    security = bool(i.get("security_added")) and not r.get("security_alarm")
    fire = bool(i.get("fire_safety_added")) and not r.get("fire_safety")

    r["built_up_sqft"] = r["built_up_sqft"] + added
    if finish_changed:
        r["construction"] = new_finish
    r["fixtures_value"] = (r.get("fixtures_value") or 0) + fixtures
    r["security_alarm"] = r.get("security_alarm") or security
    r["fire_safety"] = r.get("fire_safety") or fire
    r["vacant_days"] = vacant
    new_rebuild = rebuild_value(_home(r), c.start)
    ratio = old_si / new_rebuild if new_rebuild else 1

    what = []
    if added:
        what.append(f"{added:,} sq ft added")
    if finish_changed:
        what.append(_label(CONSTRUCTION, new_finish).split(" (")[0].lower())
    if fixtures:
        what.append(f"{inr(fixtures)} of fixed equipment")
    if new_rebuild > old_rebuild:
        out.impact("bad" if ratio < UNDERINSURANCE_LIMIT else "warn" if ratio < 1 else "info",
                   "The house now costs more to rebuild",
                   f"After the work ({', '.join(what)}) rebuilding the house would cost {inr(new_rebuild)}, up from "
                   f"{inr(old_rebuild)}. It is insured for {inr(old_si)}: {ratio:.0%} of the new rebuild cost."
                   + (f" Below {UNDERINSURANCE_LIMIT:.0%}, every claim, big or small, is cut in the same proportion "
                      "(the average clause)." if ratio < UNDERINSURANCE_LIMIT else ""))
        if old_si < new_rebuild:
            out.cover["building_si"] = new_rebuild
            out.require(f"Raise the building sum insured to {inr(new_rebuild)}",
                        f"It is {inr(old_si)} today. A claim is settled on the cost of rebuilding, not on what the work "
                        "cost or what the house would sell for.")
            if old_si and new_rebuild > 1.5 * old_si:
                out.review("inspect", "A building sum insured raised by more than half is confirmed by a survey "
                                      "(photos or a visit) within 30 days.")
        else:
            out.info("The building sum insured is already enough",
                     f"{inr(old_si)} covers the new rebuild cost of {inr(new_rebuild)}.")
    if fixtures:
        out.impact("info", "New fixed equipment is part of the building",
                   f"{inr(fixtures)} of solar panels, a lift or a fitted kitchen is insured with the building against "
                   "fire, storm and flood. Breakdown is not: fire cover does not pay when equipment simply stops working.")
        if not out.has("breakdown"):
            out.recommend(c.product, "breakdown", "Inverters, lifts and kitchen appliances break down far more often "
                                                  "than they burn.")
    if security:
        out.impact("good", "Burglar alarm or CCTV fitted", "10% off the contents and valuables premium.")
    if fire:
        out.impact("good", "Smoke detectors or extinguishers fitted", "5% off the building premium.")
    if vacant > VACANCY_DAYS:
        out.impact("warn", f"The house stands empty for {vacant} days during the work",
                   f"Theft from a home left empty for more than {VACANCY_DAYS} days is excluded unless you tell us. "
                   "Declared with this change, it stays covered.")
        out.require(f"Declare the {vacant} days the house is empty", "So theft during the work stays covered.")
        out.conditions.append(f"Declared empty for {vacant} days during the renovation.")
    if added and not out.has("rent"):
        out.recommend(c.product, "rent", "A bigger house takes longer to rebuild after a fire: this pays rent "
                                         "elsewhere meanwhile.")
    if not out.has("inflation"):
        out.recommend(c.product, "inflation", "Building costs rise about 5% a year: this raises the sum insured with "
                                              "them at every renewal, so it does not fall behind again.")
    out.impact("info", "The work itself is not covered",
               "Damage caused by the builders is excluded. Until the work is handed over, the contractor's all-risk "
               "insurance should pay for it: ask for a copy.")
    if i.get("renovation_cost"):
        out.impact("info", "What the work cost is not what counts",
                   f"The work cost {inr(i['renovation_cost'])}; the rebuild cost rose by "
                   f"{inr(max(0, new_rebuild - old_rebuild))}. The sum insured follows the rebuild cost.")

    if new_rebuild > old_rebuild:
        def claim(cover: dict) -> ClaimExample:
            loss = 1_000_000 if new_rebuild >= 2_500_000 else ceil_to(new_rebuild * 0.4, 10_000)
            pct = old_si / new_rebuild
            return ClaimExample(
                title=f"A kitchen fire after the work causes {inr(loss)} of damage", loss=loss,
                without_update=home_claim(loss, old_si, new_rebuild),
                with_update=home_claim(loss, cover["building_si"], new_rebuild),
                explanation=(f"Without the update the house is insured for {pct:.0%} of its rebuild cost, so the claim "
                             f"is cut to {pct:.0%} of the loss" if pct < UNDERINSURANCE_LIMIT else
                             "Without the update the loss is within the sum insured")
                + f", less the {inr(HOME_DEDUCTIBLE)} excess. With it, the loss is paid in full less the excess.")
        out.claim = claim
    out.documents += ["The contractor's final bill or the invoices for the work", "Photos of the finished work"]
    if added:
        out.documents.append("Approved building plan or completion certificate for the new area")
    if fixtures:
        out.documents.append("Invoices for the new fixed equipment")
    if security or fire:
        out.documents.append("Invoice for the alarm, CCTV, smoke detectors or extinguishers")
    if ratio < UNDERINSURANCE_LIMIT:
        out.customer.append("A claim after the work is paid in full instead of being cut in proportion.")
    if fixtures or added:
        out.customer.append("The new rooms and equipment are covered from the day of the change.")
    if security or fire:
        out.customer.append("Discounts for the new safety equipment.")
    out.insurer.append(f"The premium now matches what a claim would cost: a rebuild cost of {inr(new_rebuild)}.")
    out.insurer.append("No dispute about under-insurance at claim time.")
    if security or fire:
        out.insurer.append("Safety equipment lowers the chance and size of claims.")
    if any(r.level == "inspect" for r in out.reasons):
        out.insurer.append("A survey confirms the work before the higher cover is relied on.")
    return out


def home_valuables(c: Change) -> Outcome:
    out = _new(c)
    value = c.inputs["value_added"]
    if value <= 0:
        raise ValueError("Enter the value of the new items.")
    old_si = out.cover.get("valuables_si") or 0
    out.risk["valuables_value"] = (out.risk.get("valuables_value") or 0) + value
    out.cover["valuables_si"] = old_si + value
    out.impact("bad", "Not listed, they are not covered",
               "Items worth more than Rs 1 lakh each are excluded from contents cover unless they are listed as "
               f"valuables. The new items ({inr(value)}) need to be listed.")
    out.require(f"Raise the valuables cover to {inr(old_si + value)}", f"It is {inr(old_si)} today.")
    if not out.risk.get("security_alarm"):
        out.info("A burglar alarm or CCTV takes 10% off", "Valuables are the first thing burglars take: an alarm "
                                                          "lowers both the risk and the premium.")
    out.claim = ClaimExample(title=f"Burglars take the new items ({inr(value)})", loss=value, without_update=0,
                             with_update=max(0, value - HOME_DEDUCTIBLE),
                             explanation="Without the update the items are not listed and the claim is refused. Listed, "
                                         f"they are paid at their agreed value less the {inr(HOME_DEDUCTIBLE)} excess.")
    out.documents += ["Purchase invoices", "A valuation certificate for items worth more than Rs 1 lakh",
                      "Photos of the items"]
    out.customer += ["The new items are covered at their full value.",
                     "The value is agreed now, so there is no argument about it after a theft."]
    out.insurer += ["The valuation fixes the value before a claim, not after one.",
                    "High-value items carry their own rate (Rs 5 per Rs 1,000)."]
    return out


def home_let_out(c: Change) -> Outcome:
    out = _new(c)
    rent, left = c.inputs["monthly_rent"], c.inputs["contents_left"]
    old_contents = out.cover.get("contents_si") or 0
    out.risk.update(occupancy="let_out", monthly_rent=rent, contents_value=left)
    out.cover["contents_si"] = left
    out.impact("warn", "Tenants change the risk",
               "With nobody from the family living there, a leak or a break-in is noticed later: the building rate "
               "rises by 10% and the contents rate by 20%.")
    if left < old_contents:
        out.impact("good", "Insure only what stays",
                   f"The tenants' belongings are theirs to insure. Your contents cover drops from {inr(old_contents)} "
                   f"to the {inr(left)} of your things left in the house.")
        out.require(f"Lower the contents cover to {inr(left)}", "You stop paying to insure belongings that are no "
                                                                 "longer there.")
    if not out.has("rent"):
        out.recommend(c.product, "rent", f"If a fire makes the house unlivable you lose {inr(rent)} a month in rent: "
                                         "this pays it for up to 12 months.")
    if not out.has("liability"):
        out.recommend(c.product, "liability", "A tenant or visitor hurt by a defect in the house can claim from you "
                                              "as the owner.")

    def claim(cover: dict) -> ClaimExample:
        loss = rent * 6
        paid = loss if "rent" in cover.get("addons", []) else 0
        return ClaimExample(title=f"A fire makes the house unlivable for 6 months: {inr(loss)} of rent lost",
                            loss=loss, without_update=0, with_update=paid,
                            explanation="Without the update, lost rent is not covered. " + (
                                "With the alternative accommodation add-on it is paid for up to 12 months." if paid else
                                "Without the alternative accommodation add-on it is not covered after the update "
                                "either."))
    out.claim = claim
    out.documents += ["Rent agreement", "Tenant's ID and police verification"]
    out.customer += ["Lost rent can be protected.", "You stop insuring belongings that are no longer in the house."]
    out.insurer += ["The premium reflects a let-out house.", "Liability to tenants and visitors is priced."]
    return out


def home_move(c: Change) -> Outcome:
    out, i = _new(c), c.inputs
    r = out.risk
    old_hazard, old_si = r.get("hazard_zone", "low"), out.cover.get("building_si") or 0
    r.update(city=i["city"] or "", built_up_sqft=i["built_up_sqft"], construction=i["construction"],
             year_built=int(i["year_built"]), hazard_zone=i["hazard_zone"], fixtures_value=0, vacant_days=0)
    rebuild = rebuild_value(_home(r), c.start)
    out.cover["building_si"] = rebuild
    place = f"in {r['city']}" if r["city"] else "at the new address"
    out.impact("info", "The cover moves with you",
               f"From {c.on:%d %b %Y} the policy insures the house {place}; the old address is no longer covered.")
    out.require(f"Insure the new house for its rebuild cost, {inr(rebuild)}", f"The old house was insured for "
                                                                             f"{inr(old_si)}.")
    if HAZARD_RANK[i["hazard_zone"]] != HAZARD_RANK[old_hazard]:
        worse = HAZARD_RANK[i["hazard_zone"]] > HAZARD_RANK[old_hazard]
        out.impact("warn" if worse else "good", "Flood and earthquake risk " + ("rises" if worse else "falls"),
                   f"{_label(HAZARD, old_hazard).split(' (')[0]} to {_label(HAZARD, i['hazard_zone']).split(' (')[0]}: "
                   "the building and contents rates change with it.")
    out.info("The old house", "If you kept it, insure it separately (Home Shield covers a let-out house); if you sold "
                              "it, the buyer insures it.")

    def claim(cover: dict) -> ClaimExample:
        loss = 500_000
        return ClaimExample(title=f"A flood damages the new house: {inr(loss)}", loss=loss, without_update=0,
                            with_update=home_claim(loss, cover["building_si"], rebuild),
                            explanation="Without the update the policy names the old address, so the new house is not "
                                        f"insured. With it, the loss is paid less the {inr(HOME_DEDUCTIBLE)} excess.")
    out.claim = claim
    out.documents += ["Sale deed or allotment letter of the new house", "Proof of the new address"]
    out.customer += ["No gap in cover on moving day."]
    out.insurer += ["The premium follows the new house's size, age and flood risk."]
    return out


def home_business(c: Change) -> Outcome:
    out, i = _new(c), c.inputs
    equipment, visits = i["equipment_value"], bool(i.get("clients_visit"))
    out.risk.update(home_business=True, business_equipment=equipment, clients_visit=visits)
    out.impact("bad", "Business equipment is not covered",
               f"A home policy excludes business equipment and stock: the {inr(equipment)} of it is not covered, before "
               "or after this change.")
    out.info("Insure the equipment separately", "A shop or office package policy covers equipment, stock and business "
                                                "liability. This demo insurer does not sell one.")
    out.impact("info", "Contents premium +10%", "More people and electronics in the house raise the chance of a "
                                                "contents claim.")
    if visits:
        out.impact("warn", "Clients come to the house", "A client hurt on your premises can claim from you, and "
                                                        "undeclared business visitors are outside the policy.")
        if not out.has("liability"):
            out.recommend(c.product, "liability", "Pays a client's claim for injury or damage, up to Rs 10 lakh.")

        def claim(cover: dict) -> ClaimExample:
            paid = 300_000 if "liability" in cover.get("addons", []) else 0
            return ClaimExample(title="A client slips on your stairs and claims Rs 3 lakh", loss=300_000,
                                without_update=0, with_update=paid,
                                explanation="Undeclared, a business visitor's claim is refused. " + (
                                    "Declared, with public liability, it is paid." if paid else
                                    "Without the public liability add-on it is not covered after the update either."))
        out.claim = claim
    else:
        loss = min(equipment, 200_000)
        out.claim = ClaimExample(title=f"Burglars take the business laptop and printer ({inr(loss)})", loss=loss,
                                 without_update=0, with_update=0,
                                 explanation="A home policy never covers business equipment, updated or not: it needs "
                                             "its own policy.")
    out.customer += ["Your own belongings stay covered with a business at home: undeclared, a claim could be "
                     "questioned."]
    out.insurer += ["The extra risk of business use is priced.", "Business risks are sent to a policy made for them."]
    return out


def home_vacancy(c: Change) -> Outcome:
    out = _new(c)
    days = int(c.inputs["vacant_days"])
    out.risk["vacant_days"] = days
    if days <= VACANCY_DAYS:
        out.impact("good", f"Up to {VACANCY_DAYS} days needs nothing", "Theft stays covered without telling us.")
        return out
    out.impact("warn", f"Empty for {days} days", f"Theft from a home left empty for more than {VACANCY_DAYS} days is "
                                                 "excluded unless you tell us.")
    out.require(f"Declare the house empty for {days} days", "So theft while it is empty stays covered.")
    out.conditions.append(f"Declared empty for {days} days from {c.on:%d %b %Y}.")
    out.info("Precautions", "Ask a neighbour or a guard to check the house every week, shut the main water valve and "
                            "keep the alarm on.")
    contents_si = out.cover.get("contents_si") or 0
    loss = min(200_000, contents_si)
    if loss:
        out.claim = ClaimExample(
            title=f"Burglars break in on day {VACANCY_DAYS + 10} and take {inr(loss)} of belongings", loss=loss,
            without_update=0, with_update=home_claim(loss, contents_si, out.risk.get("contents_value") or 0),
            explanation=f"Undeclared, theft after {VACANCY_DAYS} days empty is excluded. Declared, it is paid less the "
                        f"{inr(HOME_DEDUCTIBLE)} excess.")
    out.customer += ["Theft stays covered while the house is empty, at no extra premium."]
    out.insurer += ["It knows when a house is empty and can ask for precautions."]
    return out


def home_sum_review(c: Change) -> Outcome:
    out = _new(c)
    r = out.risk
    rebuild = rebuild_value(_home(r), c.start)
    si = out.cover.get("building_si") or 0
    contents_si, contents_value = out.cover.get("contents_si") or 0, r.get("contents_value") or 0
    short = False
    if rebuild and si < rebuild:
        short = True
        ratio = si / rebuild
        out.impact("bad" if ratio < UNDERINSURANCE_LIMIT else "warn", "The building has fallen behind building costs",
                   f"It is insured for {inr(si)}; rebuilding it at this year's costs would take {inr(rebuild)} "
                   f"({ratio:.0%})." + (f" Below {UNDERINSURANCE_LIMIT:.0%}, every claim is cut in the same proportion."
                                        if ratio < UNDERINSURANCE_LIMIT else ""))
        out.cover["building_si"] = rebuild
        out.require(f"Raise the building sum insured to {inr(rebuild)}", "Back to the full rebuild cost.")

        def claim(cover: dict) -> ClaimExample:
            loss = 500_000
            return ClaimExample(title=f"A fire causes {inr(loss)} of damage", loss=loss,
                                without_update=home_claim(loss, si, rebuild),
                                with_update=home_claim(loss, cover["building_si"], rebuild),
                                explanation="Under-insured, the claim is cut in proportion; insured for the rebuild "
                                            f"cost, it is paid in full. Both less the {inr(HOME_DEDUCTIBLE)} excess.")
        out.claim = claim
    if contents_value and contents_si < contents_value:
        short = True
        out.cover["contents_si"] = contents_value
        out.require(f"Raise the contents cover to {inr(contents_value)}", f"It is {inr(contents_si)} for belongings "
                                                                           f"worth {inr(contents_value)}.")
    if not short:
        out.impact("good", "Your cover is enough", f"The building is insured for {inr(si)} against a rebuild cost of "
                                                   f"{inr(rebuild)}, and your belongings for their value.")
    if not out.has("inflation"):
        out.recommend(c.product, "inflation", "Keeps the sum insured in step with building costs every year, without "
                                              "a yearly check.")
    out.customer += ["Claims are paid in full."] if short else []
    out.insurer += ["The premium keeps pace with what claims cost."]
    return out


def renter_new_items(c: Change) -> Outcome:
    out = _new(c)
    value = c.inputs["value_added"]
    old_si = out.cover.get("contents_si") or 0
    total = (out.risk.get("contents_value") or 0) + value
    out.risk["contents_value"] = total
    out.cover["contents_si"] = total
    out.require(f"Raise the contents cover to {inr(total)}", f"It is {inr(old_si)}: belongings worth more than they are "
                                                             "insured for are paid in proportion.")
    out.claim = ClaimExample(title=f"A fire destroys everything you own ({inr(total)})", loss=total,
                             without_update=home_claim(total, old_si, total), with_update=home_claim(total, total, total),
                             explanation=f"Without the update the claim stops at the sum insured, {inr(old_si)}, and is "
                                         "cut in proportion; with it, everything is replaced.")
    out.documents += ["Keep the invoices: nothing to send now"]
    out.customer += ["New furniture and appliances are covered at their replacement value."]
    out.insurer += ["The premium follows what is really in the home."]
    return out


def renter_move(c: Change) -> Outcome:
    out = _new(c)
    old_hazard = out.risk.get("hazard_zone", "low")
    out.risk.update(city=c.inputs["city"] or "", hazard_zone=c.inputs["hazard_zone"])
    out.impact("info", "The cover moves with you", f"From {c.on:%d %b %Y} your belongings are covered at the new home.")
    if c.inputs["hazard_zone"] != old_hazard:
        worse = HAZARD_RANK[c.inputs["hazard_zone"]] > HAZARD_RANK[old_hazard]
        out.impact("warn" if worse else "good", "Flood risk " + ("rises" if worse else "falls"),
                   "The contents rate changes with the flood and earthquake risk of the new address.")
    if out.has("tenant_liability"):
        out.info("Tell the new landlord", "Your cover for damage to the landlord's property moves with you.")
    out.documents += ["New rent agreement"]
    out.customer += ["No gap in cover on moving day."]
    out.insurer += ["The premium follows the new address's flood risk."]
    return out


def renter_bought_home(c: Change) -> Outcome:
    out, i = _new(c), c.inputs
    old = out.risk
    risk = {k: old.get(k) for k in ("city", "security_alarm", "fire_safety", "contents_value", "valuables_value",
                                    "home_business")}
    risk.update(built_up_sqft=i["built_up_sqft"], construction=i["construction"], year_built=int(i["year_built"]),
                hazard_zone=i["hazard_zone"], occupancy="self")
    out.risk = risk
    rebuild = rebuild_value(_home(risk), c.start)
    kept = [a for a in out.cover.get("addons", []) if a in {x.key for x in HOME_SHIELD.addons}]
    out.cover = {"building_si": rebuild, "contents_si": out.cover.get("contents_si"),
                 "valuables_si": out.cover.get("valuables_si"), "addons": kept}
    out.product = HOME_SHIELD
    out.impact("info", "Renter's Shield becomes Home Shield", "Same policy number, now insuring the house itself as "
                                                              "well as your belongings.")
    out.require(f"Insure the building for its rebuild cost, {inr(rebuild)}", "As the owner, the house is now yours to "
                                                                             "insure.")
    if c.policy.claim_free_years:
        pct = min(20, 5 * c.policy.claim_free_years)
        out.impact("good", "Your claim-free years come with you", f"{c.policy.claim_free_years} claim-free year(s): "
                                                                  f"{pct}% off the new premium too.")
    if "tenant_liability" in c.policy.cover.get("addons", []):
        out.remove("tenant_liability", "Liability to the landlord comes off", "You are the owner now: there is no "
                                                                               "landlord to pay.")
    if not out.has("inflation"):
        out.recommend(HOME_SHIELD, "inflation", "Keeps the building sum insured in step with building costs.")

    def claim(cover: dict) -> ClaimExample:
        loss = 500_000
        return ClaimExample(title=f"A fire damages the new home: {inr(loss)}", loss=loss, without_update=0,
                            with_update=home_claim(loss, cover["building_si"], rebuild),
                            explanation="Renter's Shield covers belongings only: the building is not insured. As Home "
                                        f"Shield it is paid less the {inr(HOME_DEDUCTIBLE)} excess.")
    out.claim = claim
    out.documents += ["Sale deed or allotment letter", "Proof of the new address"]
    out.customer += ["One policy for the house and everything in it, with the claim-free discount kept."]
    out.insurer += ["A loyal customer moves up to a bigger policy instead of leaving."]
    return out


# ---------------------------------------------------------------- motor

def motor_cng(c: Change) -> Outcome:
    out = _new(c)
    kit, endorsed = c.inputs["kit_value"], bool(c.inputs.get("rc_endorsed"))
    if kit <= 0:
        raise ValueError("Enter the value of the kit.")
    out.risk["cng_kit_value"] = (out.risk.get("cng_kit_value") or 0) + kit
    out.risk["cng_kit_endorsed"] = endorsed
    if endorsed:
        out.impact("info", "The kit is insured at its value",
                   f"{inr(kit)} is added to the insured value (IDV) and priced at 4% of its value; the third-party "
                   "premium rises by Rs 60.", ["MOTOR-TP"])
        out.require("Declare the kit on the policy", "Damage from an undeclared kit is excluded.")
    else:
        out.impact("bad", "The kit must be on the RC first",
                   "A kit fitted after purchase must be recorded on the registration certificate by the RTO. Until "
                   "then the car may not be driven on gas, and damage caused by the kit is not covered.")
        out.info("Then apply again", "Once the RTO has recorded the kit, the change is approved after a short "
                                     "inspection.")
    value = idv(_motor(out.risk), c.start)
    loss = 200_000
    out.claim = ClaimExample(title=f"A fire starts in the gas kit and causes {inr(loss)} of damage", loss=loss,
                             without_update=0, with_update=min(loss, value) if endorsed else 0,
                             explanation="Without the update the kit is undeclared and the fire is excluded. " + (
                                 "With it, the damage is paid." if endorsed else
                                 "Even with the update, a kit not on the RC is not covered: get it endorsed first."))
    out.documents += ["RC with the kit recorded by the RTO", "Kit invoice and fitment certificate",
                      "Gas cylinder test certificate"]
    out.customer += ["Fire or damage caused by the kit is covered.", "The kit itself is insured at its value."]
    out.insurer += ["The extra fire risk of a gas kit is priced.", "An inspection confirms an approved kit was fitted."]
    return out


def motor_accessories(c: Change) -> Outcome:
    out = _new(c)
    value = c.inputs["value_added"]
    out.risk["accessories_value"] = (out.risk.get("accessories_value") or 0) + value
    out.require(f"Declare {inr(value)} of accessories", "Accessories fitted after purchase are covered only if "
                                                        "declared.")
    out.impact("info", "The insured value rises", f"The IDV goes up by {inr(value)}; own damage is priced on the "
                                                  "higher value.", ["MOTOR-IDV"])
    out.claim = ClaimExample(title=f"Thieves take the new accessories ({inr(value)})", loss=value, without_update=0,
                             with_update=value, explanation="Undeclared accessories are not covered; declared, they are "
                                                            "paid at their declared value.")
    out.documents += ["Invoices for the accessories"]
    out.customer += ["The accessories are covered for theft and damage."]
    out.insurer += ["The premium covers the full value at risk."]
    return out


def motor_new_vehicle(c: Change) -> Outcome:
    out, i = _new(c), c.inputs
    r = out.risk
    car = c.product.id == "car-secure"
    old_name = r["make_model"]
    r.update(make_model=i["make_model"], fuel=i["fuel"], engine_cc=int(i.get("engine_cc") or 0),
             power_kw=float(i.get("power_kw") or 0), ex_showroom=i["ex_showroom"], purchase_date=c.on.isoformat(),
             registration="", accessories_value=0, cng_kit_value=0, cng_kit_endorsed=True, anti_theft=False)
    ncb = r.get("ncb_percent") or 0
    value = idv(_motor(r), c.start)
    kind = "car" if car else "vehicle"
    if ncb:
        out.impact("good", f"Your {ncb}% no-claim bonus moves to the new {kind}", "The bonus belongs to you, not the "
                                                                                 "vehicle.", ["MOTOR-NCB"])
    out.impact("info", f"The new {kind} is insured for {inr(value)}", "Its IDV: the showroom price less 5% in its first "
                                                                      "6 months.", ["MOTOR-IDV"])
    out.require(f"Insure the {i['make_model']} in place of the {old_name}", "From the day of delivery.")
    if car and not out.has("rti"):
        out.recommend(c.product, "rti", "If the new car is stolen or written off in its first 3 years, this pays the "
                                        "invoice price, not the lower IDV.")
    if not out.has("zero_dep"):
        out.recommend(c.product, "zero_dep", "Repairs to a new vehicle are paid without deducting depreciation on "
                                             "parts.")
    out.info(f"The {old_name}", "If you keep it, insure it with a new policy; if you sell it, the buyer insures it.")

    def claim(cover: dict) -> ClaimExample:
        loss = i["ex_showroom"]
        rti = "rti" in cover.get("addons", [])
        return ClaimExample(title=f"The new {i['make_model']} is written off in an accident", loss=loss,
                            without_update=0, with_update=loss if rti else value,
                            explanation=f"Without the update the policy still names the {old_name}: the new {kind} is "
                                        "not insured at all. With it, the policy pays "
                                        + ("the invoice price (return to invoice)." if rti else f"the IDV, {inr(value)}."))
    out.claim = claim
    out.documents += ["Sale invoice", "Registration certificate (or temporary registration)", "Delivery note"]
    out.customer += ["The no-claim bonus is kept.", "Covered from the day of delivery."]
    out.insurer += ["Keeps the customer for the new vehicle.", "The premium follows the new vehicle's value."]
    return out


def motor_move_city(c: Change) -> Outcome:
    out = _new(c)
    zone, old = c.inputs["city_zone"], out.risk.get("city_zone", "B")
    car = c.product.id == "car-secure"
    if zone == old:
        out.impact("info", "Same rating zone", "Both cities are in the same zone: the premium does not change.")
    else:
        out.risk["city_zone"] = zone
        rates = ("2.0%", "1.9%") if car else ("1.75%", "1.65%")
        out.impact("warn" if zone == "A" else "good", f"Zone {old} to zone {zone}",
                   f"Big cities (zone A) have more traffic and theft: own damage costs {rates[0]} of the IDV there "
                   f"against {rates[1]} elsewhere.")
        out.require(f"Change the rating zone to {zone}", "The premium follows where the vehicle is kept.")
    out.info("Moved to another state?", "Register the vehicle in the new state within 12 months, then tell us the new "
                                        "registration number.")
    out.documents += ["Proof of the new address"]
    out.insurer += ["The premium follows where the vehicle is driven."]
    return out


def motor_commercial(c: Change) -> Outcome:
    out = _new(c)
    out.risk["usage"] = "commercial"
    out.impact("bad", "A private policy does not cover hire or reward",
               "An own-damage claim made while carrying paying passengers or goods is refused; for injury to others, "
               "the insurer pays the victim and can recover the money from you.")
    out.info("What to do", "Get a commercial permit and a commercial vehicle policy before you start, or stop the "
                           "work.")
    out.claim = ClaimExample(title="An accident during a delivery: Rs 1.5 lakh of damage to the vehicle", loss=150_000,
                             without_update=0, with_update=150_000,
                             explanation="Under this private policy the claim is refused. Under a commercial vehicle "
                                         "policy it would be paid.")
    out.customer += ["You find out before an accident, not after one."]
    out.insurer += ["Commercial risk is written on a policy priced for it."]
    return out


def motor_sell(c: Change) -> Outcome:
    out = _new(c)
    buyer = (c.inputs.get("new_owner") or "").strip()
    if not buyer:
        raise ValueError("Enter the buyer's name.")
    ncb = out.risk.get("ncb_percent") or 0
    out.holder = buyer
    out.risk["ncb_percent"] = 0
    out.impact("info", "The policy moves to the buyer", "The buyer must ask for the transfer within 14 days of the "
                                                        "sale; third-party cover moves with the vehicle at once.")
    if ncb:
        out.impact("good", f"Your {ncb}% no-claim bonus stays with you", "Ask for an NCB certificate and use it on your "
                                                                       "next vehicle.", ["MOTOR-NCB"])
        out.info("The bonus is recovered from the buyer", "It was yours, so the buyer pays the premium without it for "
                                                          "the days left.")
    out.require(f"Transfer the policy to {buyer}", "From the date of sale.")
    out.claim = ClaimExample(title="A month after the sale the buyer has an accident: Rs 1 lakh of damage",
                             loss=100_000, without_update=0, with_update=100_000,
                             explanation="Until the policy is transferred, own-damage claims by the new owner can be "
                                         "refused. Transferred, it is paid.")
    out.documents += ["Form 29 and Form 30 (transfer of ownership)", "RC in the buyer's name", "Sale letter"]
    out.customer += ["Your no-claim bonus is kept for your next vehicle.", "Accidents after the sale are not yours."]
    out.insurer += ["The policy follows the vehicle and its real owner.", "The bonus is not given to someone who did "
                                                                          "not earn it."]

    def payable(before: Pricing, after: Pricing, days_left: int, days: int) -> tuple[float, str]:
        amount = round((after.total - before.total) * days_left / days)
        return amount, (f"The buyer pays {inr(amount)} for the {days_left} days left: the no-claim bonus is recovered "
                        "on transfer." if amount > 0 else "Nothing to pay now.")
    out.payable = payable
    return out


# ---------------------------------------------------------------- life

def _life_total(cover: dict) -> float:
    return cover["sum_assured"] + sum(layer["amount"] for layer in cover.get("layers", []))


def _event_date(c: Change) -> date:
    d = c.inputs.get("event_date") or c.on
    if d > c.on:
        raise ValueError("The date of the event is after the date of the change.")
    return d


def _add_cover(c: Change, out: Outcome, reason: str, recommended: float, event_date: date | None,
               life_stage: bool, why: str) -> float:
    """Add a layer of cover for an event; a life-stage increase within the limits needs no medical tests."""
    wanted = c.inputs.get("increase")
    amount = ceil_to(recommended if wanted is None else wanted, 100_000)
    if amount <= 0:
        out.info("No extra cover", "You can still raise the cover within 6 months of the event.")
        return 0
    cover = out.cover
    age = age_on(date.fromisoformat(out.risk["birth_date"]), c.on)
    used = sum(layer["amount"] for layer in cover.get("layers", []) if layer.get("life_stage"))
    room = max(0.0, min(cover["sum_assured"], LIFE_STAGE_CAP) - used)
    problems = []
    if not life_stage:
        problems.append("it is not linked to a life-stage event")
    if age >= LIFE_STAGE_MAX_AGE:
        problems.append(f"life-stage increases end at age {LIFE_STAGE_MAX_AGE}")
    if event_date and (c.on - event_date).days > LIFE_STAGE_WINDOW_DAYS:
        problems.append("more than 6 months have passed since the event")
    if life_stage and amount > room:
        problems.append(f"life-stage increases on this policy are limited to {inr(room)} more")
    free = not problems
    cover.setdefault("layers", []).append({"amount": amount, "start": c.on.isoformat(), "age": age, "reason": reason,
                                           "life_stage": free})
    out.require(f"Add {inr(amount)} of cover for the {reason.lower()}", f"{why} The extra cover is priced at your age "
                                                                       f"now ({age}).")
    if free:
        out.impact("good", "No medical tests", "A life-stage increase within 6 months of the event needs only a "
                                               "declaration of good health.")
    else:
        out.impact("warn", "Medical tests are needed", "This increase is underwritten like new cover: "
                   + "; ".join(problems) + ".")
        out.review("inspect", f"Medical tests for the extra {inr(amount)} of cover.")
    total = _life_total(cover)
    limit = out.risk["annual_income"] * income_multiple(age)
    if total > limit:
        out.review("refer", f"Total cover of {inr(total)} would be more than {income_multiple(age)} times the income "
                            f"({inr(limit)}): an underwriter checks the finances.")
    return amount


def _death_claim(before_total: float, old_nominee: str, new_nominee: str, title: str = "If you died in the coming "
                                                                                         "year") -> ClaimFn:
    def claim(cover: dict) -> ClaimExample:
        after_total = _life_total(cover)
        to = f" to {new_nominee}" if new_nominee else ""
        return ClaimExample(title=title, loss=after_total, without_update=before_total, with_update=after_total,
                            explanation=f"Without the update {inr(before_total)} is paid to {old_nominee}. With it, "
                                        f"{inr(after_total)} is paid{to}.")
    return claim


def life_marriage(c: Change) -> Outcome:
    out = _new(c)
    r = out.risk
    event_date = _event_date(c)
    before_total = _life_total(out.cover)
    old_nominee = r.get("nominee") or "your legal heirs"
    new_nominee = (c.inputs.get("new_nominee") or "").strip()
    r["marital"] = "married"
    out.impact("info", "Someone now depends on your income", "If you die, your spouse loses your income for the years "
                                                             "you would have worked.")
    if new_nominee and new_nominee != r.get("nominee"):
        r["nominee"] = new_nominee
        out.require(f"Change the nominee to {new_nominee}", f"Today the money would go to {old_nominee}.")
    elif not new_nominee:
        out.impact("warn", "The nominee is unchanged", f"The claim money would still go to {old_nominee}.")
    _add_cover(c, out, "Marriage", 0.5 * out.cover["sum_assured"], event_date, True,
               "Half the original cover is the usual guide after marriage.")
    if not out.has("wop"):
        out.recommend(c.product, "wop", "If you are disabled or critically ill, the premiums stop and the cover "
                                        "continues for your spouse.")
    out.claim = _death_claim(before_total, old_nominee, r.get("nominee") or "")
    out.documents += ["Marriage certificate", "Spouse's ID (for the nominee change)", "Declaration of good health"]
    out.customer += ["More cover at the age you are now, without new medical tests if asked for within 6 months.",
                     "The money goes to the right person."]
    out.insurer += ["Sells more cover to a customer it already knows, without new medical costs.",
                    "The extra cover is priced at today's age."]
    return out


def life_child(c: Change) -> Outcome:
    out = _new(c)
    event_date = _event_date(c)
    before_total = _life_total(out.cover)
    out.risk["children"] = int(out.risk.get("children") or 0) + 1
    out.impact("info", "Another dependant for many years", "A child depends on your income until they finish their "
                                                           "education.")
    _add_cover(c, out, "Child's birth", 0.25 * out.cover["sum_assured"], event_date, True,
               "A quarter of the original cover is the usual guide for each child.")
    nominee = out.risk.get("nominee") or "your legal heirs"
    out.claim = _death_claim(before_total, nominee, nominee)
    out.documents += ["Birth certificate", "Declaration of good health"]
    out.customer += ["More cover for the child's upbringing without new medical tests."]
    out.insurer += ["More cover sold at today's age, to a known customer."]
    return out


def life_home_loan(c: Change) -> Outcome:
    out = _new(c)
    loan, years = c.inputs["loan_amount"], int(c.inputs["loan_years"])
    event_date = _event_date(c)
    before_total = _life_total(out.cover)
    out.risk["home_loan"] = loan
    out.impact("warn", "The loan outlives you", f"If you die, your family must still repay {inr(loan)} over up to "
                                                f"{years} years, or lose the house.")
    _add_cover(c, out, "Home loan", loan, event_date, True, "Enough to repay the loan, so the house stays with your "
                                                            "family.")

    def claim(cover: dict) -> ClaimExample:
        after_total = _life_total(cover)
        return ClaimExample(title="If you died with the loan unpaid: what the family keeps after repaying the bank",
                            loss=loan, without_update=max(0, before_total - loan),
                            with_update=max(0, after_total - loan),
                            explanation=f"The bank is repaid first ({inr(loan)}). Without the update the family keeps "
                                        f"{inr(max(0, before_total - loan))}; with it, {inr(max(0, after_total - loan))}.")
    out.claim = claim
    out.documents += ["Loan sanction letter", "Declaration of good health"]
    out.customer += ["The house stays with the family even if you die before the loan is repaid."]
    out.insurer += ["Cover matched to a real, documented debt."]
    return out


def life_income(c: Change) -> Outcome:
    out = _new(c)
    income = c.inputs["new_income"]
    before_total = _life_total(out.cover)
    old_income = out.risk.get("annual_income") or 0
    out.risk["annual_income"] = income
    out.impact("info", "More income to replace", f"Income {inr(old_income)} to {inr(income)} a year: cover of 10 to 15 "
                                                 "times income replaces what the family would lose.")
    recommended = max(0.0, 10 * income - before_total)
    if c.inputs.get("increase") is None and recommended <= 0:
        out.impact("good", "Your cover is already enough", f"{inr(before_total)} is at least 10 times the new income.")
        return out
    _add_cover(c, out, "Higher income", recommended, None, False, "Brings the cover to 10 times the new income.")
    nominee = out.risk.get("nominee") or "your legal heirs"
    out.claim = _death_claim(before_total, nominee, nominee)
    out.documents += ["Salary slips or income tax returns", "Medical tests (arranged by us)"]
    out.customer += ["Cover keeps up with the family's standard of living."]
    out.insurer += ["The extra cover is medically checked and in line with income."]
    return out


def life_quit_tobacco(c: Change) -> Outcome:
    out = _new(c)
    months, test = int(c.inputs["months_free"]), bool(c.inputs.get("test_negative"))
    if not out.risk.get("tobacco"):
        out.impact("info", "Already at non-tobacco rates", "Nothing to change.")
        return out
    if months >= 12 and test:
        out.risk["tobacco"] = False
        out.impact("good", "Non-tobacco rates from now on", "The tobacco loading (x1.75) comes off the premium for the "
                                                            "rest of the term.")
        out.require("Move the policy to non-tobacco rates", f"{months} months without tobacco and a negative cotinine "
                                                            "test.")
        out.conditions.append("Moved to non-tobacco rates on a declaration: a return to tobacco must be declared, or "
                              "a claim may be refused.")
        out.documents += ["Cotinine test report", "Declaration of no tobacco use for 12 months"]
        out.customer += ["The premium drops for the rest of the term."]
        out.insurer += ["Keeps a lower-risk customer who might otherwise leave for a cheaper non-tobacco policy.",
                        "Rewarding quitting lowers the deaths in its book."]
    else:
        need = ([f"{12 - months} more month(s) without tobacco"] if months < 12 else []) + (
            ["a negative cotinine test"] if not test else [])
        out.review("decline", "Non-tobacco rates need 12 months without tobacco and a negative cotinine test: "
                   + " and ".join(need) + " still needed.")
        out.impact("info", "Not yet", "Keep going: apply again once you have both.")
    return out


def life_hobby(c: Change) -> Outcome:
    out = _new(c)
    activity = c.inputs["activity"].strip()
    if not activity:
        raise ValueError("Name the activity.")
    out.risk.update(hazardous_hobby=True, hobby=activity)
    total = _life_total(out.cover)
    out.impact("bad", "Undeclared, a death from it is not paid", f"Death while {activity.lower()} is excluded unless "
                                                                 "declared.")
    out.require(f"Declare {activity.lower()}", "Priced at Rs 1.50 per Rs 1,000 of cover extra.")
    out.claim = ClaimExample(title=f"A fatal accident while {activity.lower()}", loss=total, without_update=0,
                             with_update=total, explanation="Undeclared, the claim is refused under the hazardous "
                                                            "activity exclusion. Declared, the full cover is paid.")
    out.documents += ["Hazardous activity questionnaire"]
    out.customer += ["The family is paid even if the activity causes the death."]
    out.insurer += ["The extra risk is known and priced."]
    return out


def life_abroad(c: Change) -> Outcome:
    out = _new(c)
    country = c.inputs["country"].strip()
    out.risk.update(residence="abroad", country=country)
    out.impact("info", "The cover continues worldwide", f"Once living in {country} is declared, a death anywhere is "
                                                        "covered.")
    out.impact("warn", "10% more", "Living abroad is priced 10% higher: medical records and claim checks are harder.")
    out.require(f"Declare that you live in {country}", "An undeclared change of country can be questioned at claim "
                                                        "time.")
    out.documents += ["Visa or residence permit", "Overseas address"]
    out.customer += ["No doubt about the claim being paid wherever you live."]
    out.insurer += ["The cost of checking an overseas claim is priced."]
    return out


# ---------------------------------------------------------------- personal accident

def pa_job(c: Change) -> Outcome:
    out = _new(c)
    old_cls, new_cls = int(out.risk.get("occupation_class") or 1), int(c.inputs["occupation_class"])
    out.risk["occupation_class"] = new_cls
    if c.inputs.get("new_income"):
        out.risk["annual_income"] = c.inputs["new_income"]
    si = out.cover["sum_insured"]
    if new_cls == 4:
        out.impact("bad", "This work cannot be covered", "Accident Guard does not cover class 4 work: mining, "
                                                         "explosives, offshore or armed combat.")
    elif new_cls > old_cls:
        old_rate, new_rate = PA_RATES[old_cls], PA_RATES[new_cls]
        out.impact("warn", f"Riskier work: class {old_cls} to class {new_cls}",
                   f"The rate rises from Rs {old_rate:.2f} to Rs {new_rate:.2f} per Rs 1,000.")
        out.require("Declare the new work", "The premium follows the risk of the work.")
        out.claim = ClaimExample(title="An accident at work leaves you permanently disabled", loss=si,
                                 without_update=round(si * old_rate / new_rate), with_update=si,
                                 explanation="Undeclared, the claim is paid in proportion to the premium paid against "
                                             f"the premium the work needed ({old_rate / new_rate:.0%}). Declared, it "
                                             "is paid in full.")
    elif new_cls < old_cls:
        out.impact("good", f"Safer work: class {old_cls} to class {new_cls}", "The premium falls for the days left.")
        out.require("Declare the new work", "You stop paying for a risk you no longer run.")
    else:
        out.impact("info", "Same class of work", "The premium does not change.")
    out.documents += ["Appointment letter or a letter from the employer describing the work"]
    out.customer += ["Claims are paid in full, without a dispute about the work."]
    out.insurer += ["The premium follows the risk of the work."]
    return out


def pa_income(c: Change) -> Outcome:
    out = _new(c)
    income = c.inputs["new_income"]
    out.risk["annual_income"] = income
    old_si = out.cover["sum_insured"]
    new_si = c.inputs.get("sum_insured") or 10 * income
    if new_si != old_si:
        out.cover["sum_insured"] = new_si
        out.require(f"Change the sum insured to {inr(new_si)}", f"It is {inr(old_si)}; up to 10 times your income can "
                                                                "be covered.")
    out.claim = ClaimExample(title="An accident leaves you permanently and totally disabled", loss=new_si,
                             without_update=old_si, with_update=new_si,
                             explanation="The cover replaces income you can no longer earn: it should keep up with "
                                         "your income.")
    out.documents += ["Salary slip or income tax return"]
    out.customer += ["The payout keeps up with your income."]
    out.insurer += ["More cover sold, within the income limit."]
    return out


def pa_adventure(c: Change) -> Outcome:
    out = _new(c)
    out.risk["adventure_sports"] = True
    out.impact("bad", "Adventure sports are excluded", "Without the add-on, an accident while trekking, diving, rafting "
                                                       "or paragliding is not covered.")
    if not out.has("adventure"):
        out.recommend(c.product, "adventure", "Covers accidents during adventure sports.")

    def claim(cover: dict) -> ClaimExample:
        si = cover["sum_insured"]
        paid = si if "adventure" in cover.get("addons", []) else 0
        return ClaimExample(title="A paragliding accident leaves you permanently disabled", loss=si, without_update=0,
                            with_update=paid, explanation="Without the adventure add-on the accident is excluded. "
                            + ("With it, the full sum insured is paid." if paid else "It is still excluded unless the "
                                                                                     "add-on is chosen."))
    out.claim = claim
    out.customer += ["Your sport is covered."]
    out.insurer += ["The extra risk is priced (50% of the base premium)."]
    return out


def pa_child(c: Change) -> Outcome:
    out = _new(c)
    before = int(out.risk.get("children") or 0)
    out.risk["children"] = before + 1
    had = "education" in c.policy.cover.get("addons", [])
    if not out.has("education"):
        out.recommend(c.product, "education", "Pays Rs 50,000 for each child (up to two) after an accidental death or "
                                              "permanent disability.")

    def claim(cover: dict) -> ClaimExample:
        has = "education" in cover.get("addons", [])
        return ClaimExample(title="After a fatal accident: the children's education benefit",
                            loss=50_000 * min(2, before + 1),
                            without_update=50_000 * min(2, before) if had else 0,
                            with_update=50_000 * min(2, before + 1) if has else 0,
                            explanation="Rs 50,000 for each child named on the policy, up to two.")
    out.claim = claim
    out.documents += ["Birth certificate"]
    out.customer += ["The child's schooling is protected."]
    out.insurer += ["A small add-on that keeps the family with the policy."]
    return out


# ---------------------------------------------------------------- travel

def travel_extend(c: Change) -> Outcome:
    out = _new(c)
    new_end = c.inputs["new_end"]
    old_end = date.fromisoformat(out.risk["trip_end"])
    if new_end <= old_end:
        raise ValueError(f"The new return date must be after {old_end:%d %b %Y}.")
    extra = (new_end - old_end).days
    out.risk["trip_end"] = new_end.isoformat()
    out.require(f"Extend the cover to {new_end:%d %b %Y}", f"{extra} more day(s).")
    out.impact("info", "Extend before the policy ends", f"Once the policy has ended on {old_end:%d %b %Y}, it cannot be "
                                                        "extended.")
    if c.inputs.get("had_claim"):
        out.impact("warn", "What was treated is not covered in the extra days", "An illness or injury already treated on "
                                                                                "this trip is excluded after the old end "
                                                                                "date.")
        out.conditions.append("The illness or injury treated before the extension is not covered in the extra days.")
    out.claim = ClaimExample(title=f"Admitted to hospital abroad on {old_end + timedelta(days=2):%d %b}: a Rs 8 lakh bill",
                             loss=800_000, without_update=0, with_update=800_000,
                             explanation="Without the extension the policy has ended and nothing is paid.")
    out.documents += ["The new return ticket"]
    out.customer += ["Covered for the whole trip, from abroad, in minutes."]
    out.insurer += ["Extensions are sold before a claim, not after one."]

    def payable(before: Pricing, after: Pricing, days_left: int, days: int) -> tuple[float, str]:
        amount = after.total - before.total
        return amount, f"{inr(amount)} for the {extra} extra day(s)."
    out.payable = payable
    return out


def travel_destination(c: Change) -> Outcome:
    out = _new(c)
    new, old = c.inputs["region"], out.risk["region"]
    combined = max(old, new, key=TRAVEL_DAY_RATE.__getitem__)
    if combined == old:
        out.impact("good", "Already covered", f"{_label(REGION, new)} is within your cover ({_label(REGION, old)}).")
        return out
    out.risk["region"] = combined
    out.impact("warn", f"{_label(REGION, old)} to {_label(REGION, combined)}",
               f"Medical care costs more there: the day rate rises from Rs {TRAVEL_DAY_RATE[old]} to "
               f"Rs {TRAVEL_DAY_RATE[combined]} per traveller.")
    out.require(f"Extend the cover to {_label(REGION, combined)}", "Treatment outside the policy's region is not paid.")
    out.claim = ClaimExample(title="Treatment in the new country: a Rs 5 lakh hospital bill", loss=500_000,
                             without_update=0, with_update=500_000,
                             explanation="Without the change, the country is outside the policy's region.")
    out.customer += ["Covered in every country on the trip."]
    out.insurer += ["The premium follows where the cover is used."]
    return out


def travel_traveller(c: Change) -> Outcome:
    out = _new(c)
    add = {k: int(c.inputs.get(k) or 0) for k in ("adults", "children", "seniors")}
    if not any(add.values()):
        raise ValueError("Add at least one traveller.")
    for k, n in add.items():
        out.risk[k] = int(out.risk.get(k) or 0) + n
    names = {"adults": ("adult", "adults"), "children": ("child", "children"),
             "seniors": ("traveller aged 61-70", "travellers aged 61-70")}
    who = ", ".join(f"{n} {names[k][n > 1]}" for k, n in add.items() if n)
    out.require(f"Add {who} to the policy", "Each traveller needs their own cover.")
    out.impact("info", "Priced for the days left", "Each new traveller is priced for their age group and the days from "
                                                   "the change to the return date.")
    out.documents += ["Passport and visa of each new traveller"]
    out.customer += ["The whole group is on one policy."]
    out.insurer += ["Each traveller is priced for their age."]
    return out


def travel_cancel(c: Change) -> Outcome:
    out = _new(c)
    start = date.fromisoformat(out.risk["trip_start"])
    if c.on >= start:
        out.review("decline", "The trip has started: the premium can no longer be refunded.")
        if out.has("cancellation"):
            out.info("Coming back early?", "Cutting a trip short for illness or a death in the family is a claim under "
                                           "trip cancellation, not a refund.")
        return out
    out.status = "cancelled"
    out.impact("info", "Cancelled before departure", f"The premium is refunded less a {inr(CANCEL_FEE)} fee.")
    if out.has("cancellation"):
        out.info("Claim your bookings", "If the trip was cancelled because of illness, a death in the family or a visa "
                                        f"refusal, claim the prepaid bookings ({inr(out.risk.get('trip_cost') or 0)}) "
                                        "under trip cancellation.")
    out.customer += ["Most of the premium comes back."]
    out.insurer += ["A small fee covers the cost of issuing the policy."]

    def payable(before: Pricing, after: Pricing, days_left: int, days: int) -> tuple[float, str]:
        refund = max(0.0, before.total - CANCEL_FEE)
        return -refund, f"{inr(refund)} refunded (the premium less the {inr(CANCEL_FEE)} fee)."
    out.payable = payable
    return out


HANDLERS: dict[tuple[str, str], Callable[[Change], Outcome]] = {
    ("home-shield", "renovation"): home_renovation,
    ("home-shield", "valuables"): home_valuables,
    ("home-shield", "let_out"): home_let_out,
    ("home-shield", "move_home"): home_move,
    ("home-shield", "home_business"): home_business,
    ("home-shield", "vacancy"): home_vacancy,
    ("home-shield", "sum_review"): home_sum_review,
    ("renters-shield", "new_items"): renter_new_items,
    ("renters-shield", "move_rented"): renter_move,
    ("renters-shield", "bought_home"): renter_bought_home,
    ("term-life", "marriage"): life_marriage,
    ("term-life", "child_birth"): life_child,
    ("term-life", "home_loan"): life_home_loan,
    ("term-life", "income_rise"): life_income,
    ("term-life", "quit_tobacco"): life_quit_tobacco,
    ("term-life", "hazardous_hobby"): life_hobby,
    ("term-life", "move_abroad"): life_abroad,
    ("accident-guard", "job_change"): pa_job,
    ("accident-guard", "income_rise"): pa_income,
    ("accident-guard", "adventure"): pa_adventure,
    ("accident-guard", "child_birth"): pa_child,
    ("travel-safe", "extend_trip"): travel_extend,
    ("travel-safe", "add_destination"): travel_destination,
    ("travel-safe", "add_traveller"): travel_traveller,
    ("travel-safe", "cancel_trip"): travel_cancel,
}
for _pid in ("car-secure", "bike-secure"):
    HANDLERS.update({(_pid, "accessories"): motor_accessories, (_pid, "new_vehicle"): motor_new_vehicle,
                     (_pid, "move_city"): motor_move_city, (_pid, "commercial_use"): motor_commercial,
                     (_pid, "sell_vehicle"): motor_sell})
HANDLERS[("car-secure", "cng_kit")] = motor_cng


# ---------------------------------------------------------------- assessing and applying a change

def coerce_inputs(event: ProductEvent, raw: dict) -> dict:
    """The answers to a change form, typed by the form's own fields; anything else is ignored."""
    out: dict = {}
    for f in event.fields:
        value = raw.get(f.key)
        if value is None or value == "":
            if f.kind == "bool":
                out[f.key] = False
                continue
            if not f.optional:
                raise ValueError(f"{f.label}: please fill this in.")
            out[f.key] = None
            continue
        try:
            if f.kind in ("money", "number"):
                value = float(value)
                if f.min is not None and value < f.min:
                    raise ValueError
                if f.max is not None and value > f.max:
                    raise ValueError
            elif f.kind == "bool":
                value = value if isinstance(value, bool) else str(value).lower() in ("true", "1", "yes", "on")
            elif f.kind == "date":
                value = value if isinstance(value, date) else date.fromisoformat(str(value))
            elif f.kind == "select":
                value = str(value)
                if f.options and value not in {o.value for o in f.options}:
                    raise ValueError
            else:
                value = str(value).strip()
        except (TypeError, ValueError):
            limits = (f" (from {f.min:g}" + (f" to {f.max:g})" if f.max is not None else ")")) if f.min is not None \
                and f.kind in ("money", "number") else ""
            raise ValueError(f"{f.label}: not a valid value{limits}.") from None
        out[f.key] = value
    return out


def _context(policy: CustomerPolicy, claim_free_years: int | None = None) -> Context:
    return Context(inception=policy.inception, claim_free_years=policy.claim_free_years if claim_free_years is None
                   else claim_free_years)


def current_pricing(policy: CustomerPolicy) -> Pricing:
    return price(get_product(policy.product_id), policy.risk, policy.cover, policy.period_start, policy.period_end,
                 _context(policy))


def _choose_addons(out: Outcome, product: Product, wanted: list[str] | None) -> None:
    allowed = [a.key for a in product.addons]
    current = {a for a in out.cover.get("addons", []) if a in allowed}
    suggested = {a.addon for a in out.actions if a.kind == "recommended" and a.addon}
    removed = {a.addon for a in out.actions if a.kind == "removed" and a.addon}
    if wanted is None:
        chosen = current | suggested
    else:
        unknown = set(wanted) - set(allowed)
        if unknown:
            raise ValueError(f"{product.name} has no add-on {', '.join(sorted(unknown))}.")
        chosen = set(wanted)
    chosen -= removed
    for action in out.actions:
        if action.addon:
            action.chosen = action.addon in chosen
    out.cover["addons"] = [k for k in allowed if k in chosen]


def _rider_ages(out: Outcome, policy: CustomerPolicy, on: date) -> None:
    """A rider added during the term is priced at the age on the day it is added."""
    old = set(policy.cover.get("addons", []))
    ages = {k: v for k, v in (out.cover.get("rider_ages") or {}).items() if k in out.cover["addons"]}
    age = age_on(date.fromisoformat(out.risk["birth_date"]), on)
    for key in out.cover["addons"]:
        if key not in old and key not in ages:
            ages[key] = age
    out.cover["rider_ages"] = ages


DECISION_TEXT = {"accept": "Can be approved now.", "inspect": "Can be approved now, subject to: ",
                 "refer": "An underwriter must decide: ", "decline": "Not possible: "}


def _decide(before: Pricing, after: Pricing, extra: list[Reason]) -> tuple[Decision, str, list[str]]:
    """Only what the change brings counts: reasons the policy already had were dealt with when it was issued."""
    old = {r.text for r in before.reasons}
    found = [r for r in after.reasons if r.text not in old] + extra
    decision = worst("accept", *(r.level for r in found))
    texts = list(dict.fromkeys(r.text for r in found if r.level == decision))
    reason = DECISION_TEXT[decision] + ("; ".join(texts) if decision != "accept" else "")
    inspections = list(dict.fromkeys(r.text for r in found if r.level == "inspect"))
    return decision, reason, inspections


def assess(policy: CustomerPolicy, req: UpdateRequest, last_effective: date | None = None) -> UpdateAssessment:
    """What a change does to the policy, its premium and its claims. Nothing is saved."""
    product = get_product(policy.product_id)
    if policy.status != "in_force":
        raise ValueError("This policy has been cancelled: it cannot be changed.")
    event = next((e for e in product.events if e.key == req.event), None)
    handler = HANDLERS.get((product.id, req.event))
    if event is None or handler is None:
        raise ValueError(f"{product.name} has no change called '{req.event}'.")
    on = req.on
    if on > policy.period_end:
        raise ValueError(f"The policy ends on {policy.period_end:%d %b %Y}: a change must take effect by then.")
    if product.line != "travel" and on < policy.period_start:
        raise ValueError(f"The current policy year starts on {policy.period_start:%d %b %Y}: a change must take effect "
                         "on or after it.")
    if last_effective and on < last_effective:
        raise ValueError(f"The last change took effect on {last_effective:%d %b %Y}: a new one must take effect on or "
                         "after it.")
    ctx = _context(policy)
    before = price(product, policy.risk, policy.cover, policy.period_start, policy.period_end, ctx)
    out = handler(Change(policy, product, event, coerce_inputs(event, req.inputs), on, before))
    after_product = out.product or product
    _choose_addons(out, after_product, req.addons)
    if after_product.line == "life":
        _rider_ages(out, policy, on)
    after = price(after_product, out.risk, out.cover, policy.period_start, policy.period_end, ctx)
    decision, reason, inspections = _decide(before, after, out.reasons)
    order = {"required": 0, "recommended": 1, "removed": 2, "info": 3}
    out.actions.sort(key=lambda x: order[x.kind])

    days = (policy.period_end - policy.period_start).days + 1
    days_left = max(0, (policy.period_end - max(on, policy.period_start)).days + 1)
    annual_change = after.total - before.total if out.status == "in_force" else -before.total
    if out.payable:
        payable, note = out.payable(before, after, days_left, days)
    else:
        payable = round((after.total - before.total) * days_left / days)
        note = (f"{inr(payable)} to pay now for the {days_left} days left of the {days}-day period." if payable > 0 else
                f"{inr(-payable)} refunded for the {days_left} days left of the {days}-day period." if payable < 0 else
                "Nothing to pay now: the premium does not change.")
    claim = out.claim(after.cover) if callable(out.claim) else out.claim

    new_risk = normalize_risk(after_product, out.risk)
    cover_changes = documents.cover_changes(product, before, after_product, after)
    if out.holder and out.holder != policy.holder:
        cover_changes.insert(0, FieldChange(label="Policyholder", before=policy.holder, after=out.holder))
    if after_product.id != product.id:
        cover_changes.insert(0, FieldChange(label="Product", before=product.name, after=after_product.name))
    if out.status == "cancelled":
        cover_changes.insert(0, FieldChange(label="Status", before="In force", after="Cancelled"))
    customer = list(out.customer)
    insurer = list(out.insurer)
    if out.status == "in_force" and annual_change < 0:
        customer.append(f"The premium falls by {inr(-annual_change)} for the period.")
    if payable > 0 and out.payable is None:
        customer.append(f"Pays {inr(payable)} now, only for the {days_left} days left, not a full period.")
    if out.status == "in_force" and annual_change > 0:
        insurer.append(f"{inr(annual_change)} more premium for the period, for the extra risk.")
    return UpdateAssessment(
        policy_id=policy.id, number=policy.number, product_name=product.name, event=event.key, event_title=event.title,
        effective=on, risk_changes=documents.risk_changes(product, policy.risk, after_product, new_risk),
        cover_changes=cover_changes, impacts=out.impacts, actions=out.actions, before=before, after=after,
        annual_change=round(annual_change), payable_now=round(payable), days_left=days_left, payable_note=note,
        decision=decision, decision_reason=reason, documents=out.documents, claim_example=claim,
        customer_gains=customer, insurer_gains=insurer, new_risk=new_risk, new_cover=after.cover,
        new_status=out.status, new_product_id=after_product.id, new_holder=out.holder or policy.holder,
        conditions=[f"{event.title}: {t}" for t in inspections] + out.conditions)


def apply_update(policy: CustomerPolicy, req: UpdateRequest,
                 last_effective: date | None = None) -> tuple[CustomerPolicy, CustomerVersion, UpdateAssessment]:
    """Approve a change and issue the endorsement: the new version of the policy (the old ones are kept)."""
    a = assess(policy, req, last_effective)
    if a.decision in ("refer", "decline"):
        raise NotApproved(a.decision_reason)
    product, after_product = get_product(policy.product_id), get_product(a.new_product_id)
    version = policy.version + 1
    number = f"{policy.number}-E{version:02d}"
    new = policy.model_copy(update={
        "product_id": after_product.id, "product_name": after_product.name, "line": after_product.line,
        "holder": a.new_holder, "risk": a.new_risk, "cover": a.new_cover, "period_start": a.after.period_start,
        "period_end": a.after.period_end, "premium": a.after.total if a.new_status == "in_force" else policy.premium,
        "version": version, "status": a.new_status, "conditions": policy.conditions + a.conditions})
    doc = documents.endorsement(product, policy, number, a.event_title, req.on, a.risk_changes, a.cover_changes,
                                a.before, a.after, a.payable_note, a.decision_reason, a.conditions, a.new_holder,
                                after_product)
    v = CustomerVersion(version=version, kind="endorsement", number=number, effective_from=req.on, title=a.event_title,
                        premium=new.premium, charged=a.payable_now, risk=new.risk, cover=new.cover,
                        period_start=new.period_start, period_end=new.period_end, document=doc)
    return new, v, a


# ---------------------------------------------------------------- renewal

def renew_policy(policy: CustomerPolicy, claimed: bool, today: date,
                 preview: bool = False) -> tuple[CustomerPolicy, CustomerVersion | None, RenewalResult]:
    """The policy for its next year. With `preview`, worked out at any time and not issued."""
    product = get_product(policy.product_id)
    if product.line == "travel":
        raise ValueError("Travel Safe covers one trip: buy a new policy for the next trip.")
    if policy.status != "in_force":
        raise ValueError("This policy has been cancelled.")
    opens = policy.period_end - timedelta(days=RENEWAL_WINDOW_DAYS)
    if not preview and today < opens:
        raise ValueError(f"Renewal opens on {opens:%d %b %Y}, {RENEWAL_WINDOW_DAYS} days before the policy ends. The "
                         "preview shows it now.")
    start = policy.period_end + timedelta(days=1)
    end = one_year(start)
    risk, cover = copy.deepcopy(policy.risk), copy.deepcopy(policy.cover)
    notes: list[Note] = []
    years = 0 if claimed else policy.claim_free_years + 1
    addons = cover.get("addons", [])
    if product.line == "home":
        if risk.get("vacant_days"):
            risk["vacant_days"] = 0
            notes.append(Note(level="info", text="The declared empty period has ended."))
        if product.id == "home-shield":
            si = cover.get("building_si") or 0
            if "inflation" in addons:
                grown = ceil_to(si * cost_index(start.year) / cost_index(policy.period_start.year), 10_000)
                cover["building_si"] = max(si, grown)
                notes.append(Note(level="good", text=f"Inflation guard: the building sum insured follows building "
                                                     f"costs, from {inr(si)} to {inr(cover['building_si'])}."))
            rebuild = rebuild_value(_home(risk), start)
            ratio = cover["building_si"] / rebuild if rebuild else 1
            if UNDERINSURANCE_LIMIT <= ratio < 1:  # below the limit, the premium notes already say so
                notes.append(Note(level="warn", text=f"Rebuilding the house now costs {inr(rebuild)}; it is insured "
                                                     f"for {inr(cover['building_si'])} ({ratio:.0%})."))
            if ratio < 1:
                notes.append(Note(level="info", text="The yearly check ('Is the sum insured still enough?') raises the "
                                                     "building sum insured to the rebuild cost."))
    elif product.line == "motor":
        ncb = risk.get("ncb_percent") or 0
        if claimed and "ncb_protect" in addons:
            notes.append(Note(level="good", text=f"A claim this year, but the NCB protector keeps your {ncb}% bonus.",
                              rule_ids=["MOTOR-NCB"]))
        elif claimed:
            risk["ncb_percent"] = 0
            notes.append(Note(level="bad", text=f"A claim this year: the no-claim bonus goes from {ncb}% back to 0.",
                              rule_ids=["MOTOR-NCB"]))
        else:
            risk["ncb_percent"] = next_ncb(ncb)
            notes.append(Note(level="good", text=(f"Another claim-free year: the no-claim bonus rises from {ncb}% to "
                                                  f"{risk['ncb_percent']}%." if risk["ncb_percent"] != ncb else
                                                  f"The no-claim bonus stays at the highest step, {ncb}%."),
                              rule_ids=["MOTOR-NCB"]))
    elif product.line == "life":
        age = age_on(date.fromisoformat(risk["birth_date"]), start)
        if age >= cover["cover_to_age"]:
            raise ValueError(f"The cover ended at age {cover['cover_to_age']}.")
        notes.append(Note(level="info", text="The premium stays level: it was fixed at the age you joined."))
        years = policy.claim_free_years
    if product.line in ("home", "accident"):
        if claimed and policy.claim_free_years:
            notes.append(Note(level="warn", text="A claim this year: the claim-free discount starts again from 0."))
        elif years > policy.claim_free_years and years * 5 <= 20:
            notes.append(Note(level="good", text=f"{years} claim-free year(s): {years * 5}% off."))

    before = price(product, policy.risk, policy.cover, policy.period_start, policy.period_end, _context(policy))
    after = price(product, risk, cover, start, end, _context(policy, years))
    if product.line == "motor" and before.cover.get("idv") != after.cover.get("idv"):
        notes.append(Note(level="info", text=f"The insured value falls from {inr(before.cover.get('idv') or 0)} to "
                                             f"{inr(after.cover.get('idv') or 0)} as the vehicle ages a year.",
                          rule_ids=["MOTOR-IDV"]))
    if before.gst_percent != after.gst_percent:
        notes.append(Note(level="good" if after.gst_percent < before.gst_percent else "warn",
                          text=f"GST on the premium: {before.gst_percent:g}% to {after.gst_percent:g}%."))
    old_notes = {n.text for n in before.notes}
    notes += [n for n in after.notes if n.text not in old_notes and n.level in ("warn", "bad")]
    if product.line != "life":
        decision, reason, _ = _decide(before, after, [])
        if decision in ("refer", "decline"):
            if not preview:
                raise NotApproved(reason)
            notes.insert(0, Note(level="bad", text=f"Not renewable as it stands. {reason}"))

    new = policy.model_copy(update={
        "risk": normalize_risk(product, risk), "cover": after.cover, "period_start": start, "period_end": end,
        "premium": after.total, "claim_free_years": years, "version": policy.version + 1, "conditions": []})
    changes = [FieldChange(label="Period", before=f"{policy.period_start:%d %b %Y} to {policy.period_end:%d %b %Y}",
                           after=f"{start:%d %b %Y} to {end:%d %b %Y}"),
               FieldChange(label="Premium", before=inr(before.total), after=inr(after.total))]
    changes += documents.risk_changes(product, policy.risk, product, new.risk)
    changes += documents.cover_changes(product, before, product, after)
    number = f"{policy.number}-R{start.year}"
    extra = ["CHANGES AT RENEWAL"] + [f"  {c.label}: {c.before} -> {c.after}" for c in changes] + [
        f"  {n.text}" for n in notes]
    doc = documents.schedule(product, new, after, title=f"RENEWAL SCHEDULE {number}", extra=extra)
    version = None if preview else CustomerVersion(
        version=new.version, kind="renewal", number=number, effective_from=start, title=f"Renewed from {start:%d %b %Y}",
        premium=after.total, charged=after.total, risk=new.risk, cover=new.cover, period_start=start, period_end=end,
        document=doc)
    return new, version, RenewalResult(policy=new, before=before, after=after, changes=changes, notes=notes,
                                       document=doc)


# ---------------------------------------------------------------- selling a policy

def quote(product: Product, inp: ProductQuoteInput) -> Pricing:
    if product.plan_id:
        raise ValueError("Health plans are quoted on the Health plans page.")
    risk = normalize_risk(product, inp.risk)
    if product.line == "motor" and date.fromisoformat(risk["purchase_date"]) > inp.start:
        raise ValueError("The date of first registration is after the policy start.")
    if product.line == "travel" and date.fromisoformat(risk["trip_start"]) < inp.start:
        raise ValueError("Travel Safe is bought before the trip starts: the trip cannot start before the policy date.")
    return price(product, risk, inp.cover, inp.start)


def issue(product: Product, inp: BuyProductInput, number: str,
          issued_on: date) -> tuple[CustomerPolicy, CustomerVersion, Pricing]:
    pricing = quote(product, inp)
    if pricing.decision in ("refer", "decline"):
        texts = "; ".join(r.text for r in pricing.reasons if r.level == pricing.decision)
        raise NotApproved(DECISION_TEXT[pricing.decision] + texts)
    policy = CustomerPolicy(
        number=number, product_id=product.id, product_name=product.name, line=product.line, holder=inp.holder.strip(),
        risk=normalize_risk(product, inp.risk), cover=pricing.cover, inception=pricing.period_start,
        period_start=pricing.period_start, period_end=pricing.period_end, premium=pricing.total,
        conditions=[f"Subject to: {r.text}" for r in pricing.reasons if r.level == "inspect"])
    doc = documents.schedule(product, policy, pricing)
    version = CustomerVersion(version=1, kind="issued", number=number, effective_from=min(issued_on,
                                                                                          pricing.period_start),
                              title=f"{product.name} issued", premium=pricing.total, charged=pricing.total,
                              risk=policy.risk, cover=policy.cover, period_start=policy.period_start,
                              period_end=policy.period_end, document=doc)
    return policy, version, pricing
