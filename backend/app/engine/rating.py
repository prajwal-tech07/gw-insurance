"""Pricing for every line of business: each premium is built step by step, and every step is shown.

All rates are the fictional insurer's own (see products/catalogue.py). Regulated figures are tied to rules:
GST (GST-HEALTH, GST-LIFE), the motor no-claim bonus (MOTOR-NCB), the IDV depreciation scale (MOTOR-IDV) and the
third-party premium (MOTOR-TP, the June 2022 rates). Each line validates its own details with a model, so a wrong form
is refused with a plain message instead of a wrong price.
"""

import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.engine.cover import age_on
from app.engine.dates import add_months, months_between
from app.models import Decision, Note, PremiumStep, Pricing, Product, Reason, SumLine
from app.money import inr
from app.rules import rule_for

DECISION_ORDER: dict[Decision, int] = {"accept": 0, "inspect": 1, "refer": 2, "decline": 3}


def worst(*decisions: Decision) -> Decision:
    return max(decisions, key=lambda d: DECISION_ORDER[d])


def parse(model: type[BaseModel], data: dict, what: str, product: Product | None = None):
    """Validate a form against its model; a failure becomes a plain ValueError for the API (HTTP 400), naming the
    field as the form labels it."""
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        msg = first["msg"].removeprefix("Value error, ")
        loc = [str(p) for p in first["loc"]]
        if loc and product:
            spec = next((f for f in product.risk_fields + product.cover_fields if f.key == loc[0]), None)
            loc[0] = spec.label if spec else loc[0]
        field = ".".join(loc)
        raise ValueError(f"{what}: {field}: {msg}" if field else f"{what}: {msg}") from None


def ceil_to(x: float, step: float) -> float:
    return math.ceil(x / step) * step if x > 0 else 0


def one_year(start: date) -> date:
    try:
        return start.replace(year=start.year + 1) - timedelta(days=1)
    except ValueError:  # 29 February
        return start.replace(year=start.year + 1, day=28)


@dataclass
class Context:
    """What pricing needs to know about the policy beyond its form."""

    inception: date  # first day with us: a life policy is priced at the age on this day
    claim_free_years: int = 0
    new_business: bool = False  # a new proposal: checks made only when cover is first bought apply


class _Builder:
    """Collects the premium steps; `amount` is always the running premium."""

    def __init__(self) -> None:
        self.steps: list[PremiumStep] = []
        self.amount = 0.0

    def add(self, name: str, detail: str, delta: float, rule_ids: list[str] | None = None) -> None:
        self.amount += delta
        self.steps.append(PremiumStep(name=name, detail=detail, amount=round(self.amount), rule_ids=rule_ids or []))

    def times(self, name: str, factor: float, detail: str, base: float | None = None,
              rule_ids: list[str] | None = None) -> None:
        """Apply a factor to `base` (default: the whole premium so far) and record the difference."""
        if factor == 1:
            return
        target = self.amount if base is None else base
        self.add(name, detail, target * (factor - 1), rule_ids)


class _Review:
    """The underwriting reasons found while pricing; the decision is the worst of them."""

    def __init__(self) -> None:
        self.items: list[Reason] = []

    def add(self, level: Decision, text: str) -> None:
        self.items.append(Reason(level=level, text=text))

    @property
    def decision(self) -> Decision:
        return worst("accept", *(r.level for r in self.items))


def _finish(product: Product, b: _Builder, sums: list[SumLine], cover: dict, start: date, end: date,
            review: _Review, notes: list[Note], minimum: float = 0) -> Pricing:
    if minimum and b.amount < minimum:
        b.add("Minimum premium", f"The policy costs at least {inr(minimum)} before GST", minimum - b.amount)
    net = round(b.amount)
    gst_percent, gst_rule = gst_for(product, start)
    gst = round(net * gst_percent / 100)
    if gst_rule or gst_percent:
        detail = f"{gst_percent:g}% GST" + (f": {product.gst_note}" if product.gst_note else "")
        b.steps.append(PremiumStep(name="GST", detail=detail, amount=net + gst, rule_ids=[gst_rule] if gst_rule else []))
    return Pricing(product_id=product.id, steps=b.steps, net=net, gst_percent=gst_percent, gst=gst, total=net + gst,
                   sums=sums, decision=review.decision, reasons=review.items, notes=notes, cover=cover,
                   period_start=start, period_end=end)


def gst_for(product: Product, on: date) -> tuple[float, str | None]:
    """The GST rate on the date the premium is paid. Individual life and health premiums are exempt from
    22 September 2025; before that they carried 18%."""
    group = {"life": "life_gst", "health": "health_gst"}.get(product.line)
    if group:
        rule = rule_for(group, on)
        if rule:
            return 0.0, rule.id
        return 18.0, None
    return product.gst_percent, None


def _claim_free(b: _Builder, ctx: Context, per_year: float = 5, cap: float = 20) -> None:
    if ctx.claim_free_years > 0:
        pct = min(cap, per_year * ctx.claim_free_years)
        b.add("Claim-free discount", f"{ctx.claim_free_years} claim-free year(s): {pct:g}% off", -b.amount * pct / 100)


# ---------------------------------------------------------------- home

REBUILD_RATE = {"standard": 2200, "premium": 3000, "luxury": 4200}  # Rs per sq ft at 2026 prices
COST_INDEX = {2019: 0.74, 2020: 0.76, 2021: 0.80, 2022: 0.86, 2023: 0.91, 2024: 0.95, 2025: 0.98, 2026: 1.00}
UNDERINSURANCE_LIMIT = 0.85  # below 85% of the rebuild cost, claims are paid in proportion
HOME_DEDUCTIBLE = 5_000
VACANCY_DAYS = 30  # theft is covered in an empty home only up to this many days unless declared


def cost_index(year: int) -> float:
    """Construction cost level against 2026 (fictional index; about 5% a year)."""
    if year in COST_INDEX:
        return COST_INDEX[year]
    if year > 2026:
        return 1.05 ** (year - 2026)
    return COST_INDEX[2019] * 0.95 ** (2019 - year)


class HomeRisk(BaseModel):
    model_config = ConfigDict(extra="ignore")

    city: str = ""
    built_up_sqft: float = Field(default=0, ge=0, le=50_000)
    construction: Literal["standard", "premium", "luxury"] = "standard"
    year_built: int = Field(default=2015, ge=1900, le=2100)
    hazard_zone: Literal["low", "moderate", "high"] = "low"
    occupancy: Literal["self", "let_out", "vacant"] = "self"
    security_alarm: bool = False
    fire_safety: bool = False
    contents_value: float = Field(default=0, ge=0)
    valuables_value: float = Field(default=0, ge=0)
    fixtures_value: float = Field(default=0, ge=0)
    home_business: bool = False
    business_equipment: float = Field(default=0, ge=0)
    clients_visit: bool = False
    vacant_days: int = Field(default=0, ge=0, le=366)
    monthly_rent: float = Field(default=0, ge=0)  # when let out


class HomeCover(BaseModel):
    model_config = ConfigDict(extra="ignore")

    building_si: float | None = Field(default=None, ge=0)
    contents_si: float | None = Field(default=None, ge=0)
    valuables_si: float | None = Field(default=None, ge=0)
    addons: list[str] = Field(default_factory=list)


def rebuild_value(risk: HomeRisk, on: date) -> float:
    """What it would cost to rebuild the house on this date, with its fixed equipment, rounded up to Rs 10,000."""
    if risk.built_up_sqft <= 0:
        return 0
    return ceil_to(risk.built_up_sqft * REBUILD_RATE[risk.construction] * cost_index(on.year) + risk.fixtures_value,
                   10_000)


def home_claim(loss: float, sum_insured: float, value: float) -> float:
    """What a building or contents claim pays: in proportion when under-insured, at most the sum insured, less the
    deductible."""
    pay = loss
    if value > 0 and sum_insured < UNDERINSURANCE_LIMIT * value:
        pay = loss * sum_insured / value
    return round(max(0.0, min(pay, sum_insured) - HOME_DEDUCTIBLE))


def price_home(product: Product, risk_d: dict, cover_d: dict, start: date, end: date, ctx: Context) -> Pricing:
    owner = product.id == "home-shield"
    risk = parse(HomeRisk, risk_d, "Home details", product)
    cover = parse(HomeCover, cover_d, "Cover", product)
    allowed = {a.key for a in product.addons}
    unknown = set(cover.addons) - allowed
    if unknown:
        raise ValueError(f"{product.name} has no add-on {', '.join(sorted(unknown))}.")
    if owner and risk.built_up_sqft <= 0:
        raise ValueError("Enter the built-up area of the house.")
    rebuild = rebuild_value(risk, start) if owner else 0
    building_si = (cover.building_si if cover.building_si else rebuild) if owner else 0
    contents_si = cover.contents_si if cover.contents_si is not None else risk.contents_value
    valuables_si = cover.valuables_si if cover.valuables_si is not None else risk.valuables_value
    if building_si + contents_si + valuables_si <= 0:
        raise ValueError("Nothing to insure: enter the value of the house or of your belongings.")
    priced_cover = {"building_si": building_si, "contents_si": contents_si, "valuables_si": valuables_si,
                    "addons": sorted(set(cover.addons))}
    b = _Builder()
    review = _Review()
    notes: list[Note] = []
    age = max(0, start.year - risk.year_built)

    building_premium = 0.0
    if building_si:
        b.add("Building", f"{inr(building_si)} at Rs 0.30 per Rs 1,000", building_si * 0.30 / 1000)
        part = b.amount
        hazard = {"low": 1.0, "moderate": 1.2, "high": 1.45}[risk.hazard_zone]
        b.times("Flood and earthquake risk", hazard, f"{risk.hazard_zone} risk: x{hazard}", part)
        part = b.amount
        age_factor = 1.0 if age < 10 else 1.1 if age < 25 else 1.25
        b.times("Age of the building", age_factor, f"{age} years old: x{age_factor}", part)
        part = b.amount
        occ = {"self": 1.0, "let_out": 1.1, "vacant": 1.3}[risk.occupancy]
        b.times("Occupancy", occ, {"self": "", "let_out": "Let out to tenants: x1.1", "vacant": "Empty: x1.3"}[
            risk.occupancy], part)
        if risk.fire_safety:
            b.add("Fire safety discount", "Smoke detectors or extinguishers: 5% off the building", -b.amount * 0.05)
        building_premium = b.amount

    before_contents = b.amount
    if contents_si:
        b.add("Contents", f"{inr(contents_si)} at Rs 1.00 per Rs 1,000", contents_si / 1000)
        hazard_c = {"low": 1.0, "moderate": 1.1, "high": 1.25}[risk.hazard_zone]
        b.times("Flood risk (contents)", hazard_c, f"{risk.hazard_zone} risk: x{hazard_c}", b.amount - before_contents)
        occ_c = {"self": 1.0, "let_out": 1.2, "vacant": 1.5}[risk.occupancy]
        b.times("Occupancy (contents)", occ_c, f"{risk.occupancy.replace('_', ' ')}: x{occ_c}", b.amount - before_contents)
        if risk.home_business:
            b.add("Work from home", "Business use of the home: +10% on contents", (b.amount - before_contents) * 0.10)
        if risk.security_alarm:
            b.add("Security discount", "Burglar alarm or CCTV: 10% off contents", -(b.amount - before_contents) * 0.10)
    if valuables_si:
        before_val = b.amount
        b.add("Valuables", f"{inr(valuables_si)} at Rs 5.00 per Rs 1,000", valuables_si * 5 / 1000)
        if risk.security_alarm:
            b.add("Security discount (valuables)", "10% off", -(b.amount - before_val) * 0.10)

    for key in priced_cover["addons"]:
        name = next(a.name for a in product.addons if a.key == key)
        if key == "rent":
            cost = max(150, building_premium * 0.08) if owner else 250
        elif key == "liability":
            cost = 250
        elif key == "tenant_liability":
            cost = 400
        elif key == "breakdown":
            cost = max(200, (risk.fixtures_value + 0.3 * contents_si) * 2.5 / 1000)
        elif key == "inflation":
            cost = building_premium * 0.05
        else:
            cost = 0
        b.add(f"Add-on: {name}", next(a.price for a in product.addons if a.key == key), cost)
    _claim_free(b, ctx)

    sums = []
    if owner:
        ratio = building_si / rebuild if rebuild else 1
        sums.append(SumLine(label="Building", amount=building_si,
                            note=f"rebuild cost today {inr(rebuild)} ({ratio:.0%} insured)"))
        if ratio < UNDERINSURANCE_LIMIT:
            notes.append(Note(level="bad", text=(
                f"Under-insured: the building is insured for {inr(building_si)} but would cost {inr(rebuild)} to "
                f"rebuild ({ratio:.0%}). Below {UNDERINSURANCE_LIMIT:.0%}, every claim is paid in the same proportion: "
                f"a loss of Rs 5 lakh would pay {inr(home_claim(500_000, building_si, rebuild))}.")))
            if ratio < 0.5:
                review.add("refer", "The building is insured for less than half its rebuild cost.")
        elif ratio > 1.05:
            notes.append(Note(level="warn", text=(
                f"The building sum insured is above the rebuild cost ({inr(rebuild)}). A claim never pays more than "
                "the rebuild cost, so the extra premium buys nothing.")))
            if ratio > 1.25:
                review.add("refer", "The building is insured for far more than its rebuild cost.")
    if contents_si:
        sums.append(SumLine(label="Contents", amount=contents_si,
                            note=f"belongings worth {inr(risk.contents_value)}" if risk.contents_value else ""))
        if risk.contents_value and contents_si < UNDERINSURANCE_LIMIT * risk.contents_value:
            notes.append(Note(level="warn", text=(
                f"Contents are insured for {inr(contents_si)} against belongings worth {inr(risk.contents_value)}: "
                "contents claims will be paid in proportion.")))
    if valuables_si:
        sums.append(SumLine(label="Valuables", amount=valuables_si))
        if valuables_si > 500_000:
            review.add("inspect", "Valuables over Rs 5 lakh need a valuation certificate.")
        if valuables_si > 5_000_000:
            review.add("refer", "Valuables over Rs 50 lakh need an underwriter.")
    if risk.occupancy == "vacant":
        review.add("refer", "A home with nobody living in it is priced by an underwriter.")
    elif risk.vacant_days > 90:
        review.add("refer", "A home left empty for more than 90 days needs an underwriter.")
    if owner and risk.hazard_zone == "high" and age >= 25:
        review.add("inspect", "An older house in a high-risk zone is surveyed first.")
    if risk.home_business:
        notes.append(Note(level="warn", text=(
            "Business equipment and stock are not covered by a home policy" + (
                f" (you have {inr(risk.business_equipment)} of it)" if risk.business_equipment else "")
            + ": insure them under a shop or office policy.")))
    if risk.vacant_days > VACANCY_DAYS:
        notes.append(Note(level="info", text=f"The house will be empty for {risk.vacant_days} days: declared, so theft "
                                             "stays covered."))
    return _finish(product, b, sums, priced_cover, start, end, review, notes, minimum=600)


# ---------------------------------------------------------------- motor

IDV_SCALE = [(6, 0.05), (12, 0.15), (24, 0.20), (36, 0.30), (48, 0.40), (60, 0.50)]  # months of age -> depreciation
NCB_SLABS = [0, 20, 25, 35, 45, 50]
# Third-party base premiums notified from 1 June 2022 (MoRTH, GSR 394(E)); a later notification replaces them.
TP_CAR = [(1000, 2094), (1500, 3416), (10**9, 7897)]
TP_CAR_EV = [(30, 1780), (65, 2904), (10**9, 6712)]  # by kW
TP_BIKE = [(75, 538), (150, 714), (350, 1366), (10**9, 2804)]
TP_BIKE_EV = [(3, 457), (7, 607), (16, 1161), (10**9, 2383)]  # by kW
CPA_PREMIUM = 375  # owner-driver Rs 15 lakh cover (insurer's own rate)


def older_than(purchase: date, on: date, months: int) -> bool:
    """True once the vehicle is more than `months` old: one day past counts ('exceeding 6 months')."""
    return on > add_months(purchase, months)


def depreciation(purchase: date, on: date) -> float:
    """The IDV scale: 'not exceeding 6 months' 5%, 'exceeding 6 months but not exceeding 1 year' 15%, and so on."""
    for limit, dep in IDV_SCALE:
        if not older_than(purchase, on, limit):
            return dep
    years_over = 1  # past 5 years the IDV is agreed; this insurer uses 5% for each year begun, to 80%
    while older_than(purchase, on, 60 + 12 * years_over) and years_over < 6:
        years_over += 1
    return min(0.80, 0.50 + 0.05 * years_over)


def next_ncb(current: int) -> int:
    i = NCB_SLABS.index(current) if current in NCB_SLABS else 0
    return NCB_SLABS[min(i + 1, len(NCB_SLABS) - 1)]


class MotorRisk(BaseModel):
    model_config = ConfigDict(extra="ignore")

    vehicle: Literal["car", "two_wheeler"] = "car"
    make_model: str = Field(min_length=1)
    registration: str = ""
    fuel: Literal["petrol", "diesel", "cng", "electric"] = "petrol"
    engine_cc: int = Field(default=0, ge=0, le=8000)
    power_kw: float = Field(default=0, ge=0, le=1000)
    purchase_date: date
    ex_showroom: float = Field(gt=0)
    city_zone: Literal["A", "B"] = "B"
    accessories_value: float = Field(default=0, ge=0)
    cng_kit_value: float = Field(default=0, ge=0)
    cng_kit_endorsed: bool = True
    usage: Literal["private", "commercial"] = "private"
    ncb_percent: int = 0
    anti_theft: bool = False

    @model_validator(mode="after")
    def _check(self) -> "MotorRisk":
        if self.ncb_percent not in NCB_SLABS:
            raise ValueError(f"no-claim bonus must be one of {NCB_SLABS}")
        if self.fuel != "electric" and self.engine_cc <= 0:
            raise ValueError("enter the engine size in cc")
        if self.fuel == "electric" and self.power_kw <= 0:
            raise ValueError("enter the motor power in kW for an electric vehicle")
        return self


class MotorCover(BaseModel):
    model_config = ConfigDict(extra="ignore")

    owner_driver_pa: bool = True
    addons: list[str] = Field(default_factory=list)


def idv(risk: MotorRisk, on: date) -> float:
    """Insured declared value: the showroom price less depreciation for age, plus declared kits and accessories."""
    return round(risk.ex_showroom * (1 - depreciation(risk.purchase_date, on)) + risk.accessories_value
                 + risk.cng_kit_value, -2)


def _band(table: list[tuple[float, float]], value: float) -> float:
    return next(p for limit, p in table if value <= limit)


def third_party(risk: MotorRisk) -> float:
    car = risk.vehicle == "car"
    if risk.fuel == "electric":
        return _band(TP_CAR_EV if car else TP_BIKE_EV, risk.power_kw)
    tp = _band(TP_CAR if car else TP_BIKE, risk.engine_cc)
    return tp + (60 if car and risk.cng_kit_value > 0 else 0)


def price_motor(product: Product, risk_d: dict, cover_d: dict, start: date, end: date, ctx: Context) -> Pricing:
    vehicle = "car" if product.id == "car-secure" else "two_wheeler"
    risk = parse(MotorRisk, {**risk_d, "vehicle": vehicle}, "Vehicle details", product)
    cover = parse(MotorCover, cover_d, "Cover", product)
    allowed = {a.key for a in product.addons}
    unknown = set(cover.addons) - allowed
    if unknown:
        raise ValueError(f"{product.name} has no add-on {', '.join(sorted(unknown))}.")
    car = vehicle == "car"
    years = months_between(risk.purchase_date, start) / 12  # a car bought mid-term is new for the whole year
    value = idv(risk, start)
    notes: list[Note] = []
    review = _Review()
    addons = []
    for key in sorted(set(cover.addons)):
        limit = {"zero_dep": 60, "engine": 60, "rti": 36}.get(key)
        if limit is not None and older_than(risk.purchase_date, start, limit):
            name = next(a.name for a in product.addons if a.key == key)
            notes.append(Note(level="warn", text=f"{name} is offered only for vehicles up to {limit // 12} years old: "
                                                 "left out."))
            continue
        if key == "ncb_protect" and risk.ncb_percent < 25:
            notes.append(Note(level="warn", text="The NCB protector needs a no-claim bonus of 25% or more: left out."))
            continue
        addons.append(key)
    priced_cover = {"owner_driver_pa": cover.owner_driver_pa, "addons": addons, "idv": value}

    b = _Builder()
    base_value = value - risk.cng_kit_value
    rate = (0.020 if risk.city_zone == "A" else 0.019) if car else (0.0175 if risk.city_zone == "A" else 0.0165)
    dep = depreciation(risk.purchase_date, start)
    b.add("Own damage", f"IDV {inr(value)} (showroom price less {dep:.0%} for {years:.1f} years); "
                        f"{rate * 100:.2f}% in zone {risk.city_zone}", base_value * rate, ["MOTOR-IDV"])
    age_factor = 1.0 if years <= 5 else 1.05 if years <= 10 else 1.1
    b.times("Vehicle age", age_factor, f"{years:.0f} years old: x{age_factor}")
    if risk.fuel == "electric":
        size_factor, size = 1.0, f"{risk.power_kw:g} kW electric"
    elif car:
        size_factor = 0.95 if risk.engine_cc <= 1000 else 1.0 if risk.engine_cc <= 1500 else 1.05
        size = f"{risk.engine_cc} cc"
    else:
        size_factor = 1.0 if risk.engine_cc <= 150 else 1.05 if risk.engine_cc <= 350 else 1.10
        size = f"{risk.engine_cc} cc"
    b.times("Engine size", size_factor, f"{size}: x{size_factor}")
    if risk.cng_kit_value:
        b.add("CNG/LPG kit", f"4% of the kit value {inr(risk.cng_kit_value)}", risk.cng_kit_value * 0.04)
    if risk.anti_theft:
        b.add("Anti-theft discount", "ARAI-approved device: 2.5% off own damage, at most Rs 500",
              -min(500, b.amount * 0.025))
    od = b.amount
    for key in addons:
        spec = next(a for a in product.addons if a.key == key)
        pct = {"zero_dep": 0.18, "engine": 0.06, "rti": 0.10, "consumables": 0.04, "ncb_protect": 0.08}.get(key)
        b.add(f"Add-on: {spec.name}", spec.price, od * pct if pct else (199 if car else 99))
    if risk.ncb_percent:
        b.add("No-claim bonus", f"{risk.ncb_percent}% off the own-damage premium", -od * risk.ncb_percent / 100,
              ["MOTOR-NCB"])
    tp = third_party(risk)
    b.add("Third-party liability", f"Fixed by the government for {size}" + (" (+Rs 60 for the CNG kit)" if car and
          risk.cng_kit_value else "") + "; rate from 1 June 2022", tp, ["MOTOR-TP"])
    if cover.owner_driver_pa:
        b.add("Owner-driver accident cover", "Rs 15 lakh, required by law unless you have other cover", CPA_PREMIUM)

    if risk.usage == "commercial":
        review.add("decline", "A private vehicle policy does not cover hire, taxi or delivery work: it needs a "
                              "commercial vehicle policy.")
    if years > 15:
        review.add("refer", "Vehicles over 15 years old are inspected and priced by an underwriter.")
    if risk.cng_kit_value and not risk.cng_kit_endorsed:
        review.add("refer", "The CNG kit must be recorded on the RC by the RTO before it can be covered.")
    elif risk.cng_kit_value:
        review.add("inspect", "A kit fitted after purchase is inspected once.")
    sums = [SumLine(label="Own damage (IDV)", amount=value),
            SumLine(label="Third-party property damage", amount=750_000 if car else 100_000, note="death or injury: "
                                                                                                  "no limit")]
    if cover.owner_driver_pa:
        sums.append(SumLine(label="Owner-driver accident cover", amount=1_500_000))
    return _finish(product, b, sums, priced_cover, start, end, review, notes)


# ---------------------------------------------------------------- life

LIFE_RATES = [(18, 0.45), (25, 0.55), (30, 0.70), (35, 0.95), (40, 1.40), (45, 2.20), (50, 3.50), (55, 5.60),
              (60, 8.80)]  # Rs per Rs 1,000 a year, non-tobacco, cover to 60
TERM_FACTOR = {60: 1.0, 65: 1.18, 70: 1.40, 75: 1.70}
OCCUPATION_FACTOR = {1: 1.0, 2: 1.15, 3: 1.35}
LIFE_STAGE_MAX_AGE = 50
LIFE_STAGE_CAP = 10_000_000


def life_rate(age: int) -> float:
    if age <= LIFE_RATES[0][0]:
        return LIFE_RATES[0][1]
    for (a1, r1), (a2, r2) in zip(LIFE_RATES, LIFE_RATES[1:]):
        if age <= a2:
            return r1 + (r2 - r1) * (age - a1) / (a2 - a1)
    return LIFE_RATES[-1][1]


def income_multiple(age: int) -> int:
    return 25 if age < 35 else 20 if age < 45 else 15 if age < 55 else 10


class LifeRisk(BaseModel):
    model_config = ConfigDict(extra="ignore")

    birth_date: date
    tobacco: bool = False
    annual_income: float = Field(gt=0)
    occupation_class: int = Field(default=1, ge=1, le=4)
    marital: Literal["single", "married"] = "single"
    children: int = Field(default=0, ge=0, le=10)
    home_loan: float = Field(default=0, ge=0)
    hazardous_hobby: bool = False
    hobby: str = ""
    residence: Literal["india", "abroad"] = "india"
    country: str = ""
    nominee: str = ""


class LifeLayer(BaseModel):
    amount: float = Field(gt=0)
    start: date
    age: int
    reason: str
    life_stage: bool = False  # added without medical tests


class LifeCover(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sum_assured: float = Field(ge=500_000)
    cover_to_age: int = 65
    addons: list[str] = Field(default_factory=list)
    layers: list[LifeLayer] = Field(default_factory=list)
    rider_ages: dict[str, int] = Field(default_factory=dict)  # a rider added later is priced at that age

    @model_validator(mode="after")
    def _check(self) -> "LifeCover":
        if self.cover_to_age not in TERM_FACTOR:
            raise ValueError(f"cover must run to age {', '.join(map(str, TERM_FACTOR))}")
        return self


def total_assured(cover: LifeCover) -> float:
    return cover.sum_assured + sum(layer.amount for layer in cover.layers)


def price_life(product: Product, risk_d: dict, cover_d: dict, start: date, end: date, ctx: Context) -> Pricing:
    risk = parse(LifeRisk, risk_d, "Personal details", product)
    cover = parse(LifeCover, cover_d, "Cover", product)
    allowed = {a.key for a in product.addons}
    if set(cover.addons) - allowed:
        raise ValueError(f"{product.name} has no add-on {', '.join(sorted(set(cover.addons) - allowed))}.")
    entry_age = age_on(risk.birth_date, ctx.inception)
    if not 18 <= entry_age <= 60:
        raise ValueError("Term Life Protect is for people aged 18 to 60 when they join.")
    if cover.cover_to_age - entry_age < 10:
        raise ValueError("The cover must run for at least 10 years: choose a later end age.")
    term_end = risk.birth_date.replace(year=risk.birth_date.year + cover.cover_to_age)
    tob = 1.75 if risk.tobacco else 1.0
    occ = OCCUPATION_FACTOR.get(risk.occupation_class, 1.35)
    term_f = TERM_FACTOR[cover.cover_to_age]
    total = total_assured(cover)
    b = _Builder()
    rate = life_rate(entry_age)
    b.add("Life cover", f"{inr(cover.sum_assured)} at Rs {rate:.2f} per Rs 1,000 (age {entry_age} when joined)",
          cover.sum_assured / 1000 * rate)
    for layer in cover.layers:
        r = life_rate(layer.age)
        b.add(f"Increase: {layer.reason}", f"{inr(layer.amount)} from {layer.start:%d %b %Y}, at Rs {r:.2f} per Rs "
                                          f"1,000 (age {layer.age})", layer.amount / 1000 * r)
    b.times("Cover until age", term_f, f"to age {cover.cover_to_age}: x{term_f}")
    b.times("Tobacco", tob, "tobacco user: x1.75")
    b.times("Occupation", occ, f"class {risk.occupation_class}: x{occ}")
    if risk.hazardous_hobby:
        b.add("Hazardous hobby", f"{risk.hobby or 'declared activity'}: Rs 1.50 per Rs 1,000 extra", total / 1000 * 1.5)
    if risk.residence == "abroad":
        b.add("Living abroad", f"{risk.country or 'outside India'}: +10%", b.amount * 0.10)
    if total >= 10_000_000:
        b.add("Large cover rebate", "Rs 1 crore or more: 5% off", -b.amount * 0.05)
    life_premium = b.amount
    for key in cover.addons:
        spec = next(a for a in product.addons if a.key == key)
        rider_age = cover.rider_ages.get(key, entry_age)
        if key == "adb":
            amount = min(total, 10_000_000)
            b.add(f"Rider: {spec.name}", f"{inr(amount)} at Rs 0.40 per Rs 1,000", amount / 1000 * 0.40 * occ)
        elif key == "ci":
            amount = min(2_500_000, 0.25 * total)
            r = (1.2 + 0.08 * max(0, rider_age - 25)) * (1.3 if risk.tobacco else 1.0)
            b.add(f"Rider: {spec.name}", f"{inr(amount)} at Rs {r:.2f} per Rs 1,000 (age {rider_age})", amount / 1000 * r)
        elif key == "wop":
            b.add(f"Rider: {spec.name}", "4% of the life premium", life_premium * 0.04)

    review = _Review()
    notes: list[Note] = []
    if ctx.new_business:  # checked when the cover is bought; increases are checked by the change itself
        limit = risk.annual_income * income_multiple(entry_age)
        if total > limit:
            review.add("refer", f"Cover of {inr(total)} is more than {income_multiple(entry_age)} times the income "
                                f"({inr(limit)}): an underwriter checks the finances.")
        if risk.occupation_class == 4:
            review.add("refer", "Class 4 work is priced by an underwriter.")
        if cover.sum_assured > 10_000_000 or entry_age >= 46:
            review.add("inspect", "Medical tests are needed for cover above Rs 1 crore or from age 46.")
    if risk.hazardous_hobby:
        review.add("inspect", "A hazardous activity needs a short questionnaire.")
    sums = [SumLine(label="Life cover", amount=total, note=f"until {term_end:%d %b %Y} (age {cover.cover_to_age})")]
    if "adb" in cover.addons:
        sums.append(SumLine(label="Accidental death benefit", amount=min(total, 10_000_000)))
    if "ci" in cover.addons:
        sums.append(SumLine(label="Critical illness", amount=min(2_500_000, 0.25 * total)))
    if risk.nominee:
        notes.append(Note(level="info", text=f"Nominee: {risk.nominee}."))
    priced_cover = cover.model_dump(mode="json")
    return _finish(product, b, sums, priced_cover, start, end, review, notes)


# ---------------------------------------------------------------- personal accident

PA_RATES = {1: 0.50, 2: 0.75, 3: 1.10}  # Rs per Rs 1,000


class AccidentRisk(BaseModel):
    model_config = ConfigDict(extra="ignore")

    birth_date: date
    occupation_class: int = Field(default=1, ge=1, le=4)
    annual_income: float = Field(gt=0)
    adventure_sports: bool = False
    children: int = Field(default=0, ge=0, le=10)


class AccidentCover(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sum_insured: float = Field(ge=100_000)
    addons: list[str] = Field(default_factory=list)


def price_accident(product: Product, risk_d: dict, cover_d: dict, start: date, end: date, ctx: Context) -> Pricing:
    risk = parse(AccidentRisk, risk_d, "Personal details", product)
    cover = parse(AccidentCover, cover_d, "Cover", product)
    allowed = {a.key for a in product.addons}
    if set(cover.addons) - allowed:
        raise ValueError(f"{product.name} has no add-on {', '.join(sorted(set(cover.addons) - allowed))}.")
    age = age_on(risk.birth_date, start)
    if not 18 <= age <= 70:
        raise ValueError("Accident Guard covers people aged 18 to 70.")
    review = _Review()
    notes: list[Note] = []
    b = _Builder()
    if risk.occupation_class == 4:
        review.add("decline", "Class 4 work (mining, explosives, offshore, combat) cannot be covered by Accident Guard.")
    rate = PA_RATES.get(risk.occupation_class, PA_RATES[3])
    b.add("Accident cover", f"{inr(cover.sum_insured)} at Rs {rate:.2f} per Rs 1,000 (class {risk.occupation_class} "
                            "work)", cover.sum_insured / 1000 * rate)
    if age > 60:
        b.times("Age", 1.3, f"{age}: x1.3")
    base = b.amount
    addons = list(dict.fromkeys(cover.addons))
    for key in addons:
        spec = next(a for a in product.addons if a.key == key)
        cost = {"ttd": base * 0.40, "hospital": base * 0.20, "adventure": base * 0.50, "education": 300}[key]
        b.add(f"Add-on: {spec.name}", spec.price, cost)
    _claim_free(b, ctx)
    if risk.adventure_sports and "adventure" not in addons:
        notes.append(Note(level="warn", text="Accidents during adventure sports are not covered without the "
                                             "adventure add-on."))
    if "education" in addons and risk.children == 0:
        notes.append(Note(level="info", text="The education add-on pays only for children: none are listed yet."))
    limit = risk.annual_income * 10
    if cover.sum_insured > limit:
        review.add("refer", f"The sum insured is above 10 times the income ({inr(limit)}).")
    sums = [SumLine(label="Death or permanent total disability", amount=cover.sum_insured)]
    if "ttd" in addons:
        sums.append(SumLine(label="Weekly income", amount=min(20_000, cover.sum_insured * 0.005), note="a week, up to "
                                                                                                    "104 weeks"))
    if "hospital" in addons:
        sums.append(SumLine(label="Accident hospital bills", amount=cover.sum_insured * 0.10))
    return _finish(product, b, sums, {"sum_insured": cover.sum_insured, "addons": addons}, start, end, review, notes)


# ---------------------------------------------------------------- travel

TRAVEL_DAY_RATE = {"asia": 40, "schengen": 60, "world_ex_us": 75, "world": 115}  # Rs per person per day
TRAVEL_AGE = {"children": 0.6, "adults": 1.0, "seniors": 2.2, "elders": 3.5}
TRAVEL_SI = {50_000: 1.0, 100_000: 1.3, 250_000: 1.75, 500_000: 2.3}
TRAVEL_MAX_DAYS = 180
TRAVEL_MIN_DAYS = 5
CANCEL_FEE = 250


class TravelRisk(BaseModel):
    model_config = ConfigDict(extra="ignore")

    region: Literal["asia", "schengen", "world_ex_us", "world"]
    trip_start: date
    trip_end: date
    adults: int = Field(default=1, ge=0, le=20)
    children: int = Field(default=0, ge=0, le=20)
    seniors: int = Field(default=0, ge=0, le=20)
    elders: int = Field(default=0, ge=0, le=20)
    trip_cost: float = Field(default=0, ge=0)
    adventure: bool = False

    @model_validator(mode="after")
    def _check(self) -> "TravelRisk":
        if self.trip_end < self.trip_start:
            raise ValueError("the return date is before the start")
        if self.adults + self.children + self.seniors + self.elders == 0:
            raise ValueError("add at least one traveller")
        return self


class TravelCover(BaseModel):
    model_config = ConfigDict(extra="ignore")

    medical_usd: int = 100_000
    addons: list[str] = Field(default_factory=list)


def trip_days(risk: TravelRisk) -> int:
    return (risk.trip_end - risk.trip_start).days + 1


def price_travel(product: Product, risk_d: dict, cover_d: dict, start: date, end: date, ctx: Context) -> Pricing:
    risk = parse(TravelRisk, risk_d, "Trip details", product)
    cover = parse(TravelCover, cover_d, "Cover", product)
    if cover.medical_usd not in TRAVEL_SI:
        raise ValueError("Choose a medical sum insured of USD 50,000, 100,000, 250,000 or 500,000.")
    allowed = {a.key for a in product.addons}
    if set(cover.addons) - allowed:
        raise ValueError(f"{product.name} has no add-on {', '.join(sorted(set(cover.addons) - allowed))}.")
    days = trip_days(risk)
    charged = max(TRAVEL_MIN_DAYS, days)
    review = _Review()
    notes: list[Note] = []
    if days > TRAVEL_MAX_DAYS:
        review.add("decline", f"Trips longer than {TRAVEL_MAX_DAYS} days need a long-stay or student policy.")
    b = _Builder()
    day_rate = TRAVEL_DAY_RATE[risk.region]
    label = {"children": "under 18", "adults": "aged 18-60", "seniors": "aged 61-70", "elders": "aged 71-80"}
    for group, factor in TRAVEL_AGE.items():
        n = getattr(risk, group)
        if n:
            b.add(f"Travellers {label[group]}", f"{n} x {charged} days x Rs {day_rate} x{factor}",
                  n * charged * day_rate * factor)
    si_f = TRAVEL_SI[cover.medical_usd]
    b.times("Medical sum insured", si_f, f"USD {cover.medical_usd:,}: x{si_f}")
    addons = list(dict.fromkeys(cover.addons))
    base = b.amount
    if "adventure" in addons:
        b.add("Add-on: Adventure activities", "35% of the premium", base * 0.35)
    if "cancellation" in addons:
        if risk.trip_cost <= 0:
            raise ValueError("Enter the prepaid trip cost for cancellation cover.")
        b.add("Add-on: Trip cancellation", f"4% of {inr(risk.trip_cost)}", risk.trip_cost * 0.04)
    if risk.adventure and "adventure" not in addons:
        notes.append(Note(level="warn", text="Adventure activities are planned but not covered without the add-on."))
    if risk.elders:
        review.add("inspect", "Travellers over 70 fill in a short medical declaration.")
    if risk.region == "schengen":
        notes.append(Note(level="good", text="Meets the Schengen visa rule of at least EUR 30,000 of medical cover."))
    sums = [SumLine(label="Medical and evacuation", amount=cover.medical_usd, note="per traveller", unit="usd"),
            SumLine(label="Trip", amount=days, note=f"{risk.trip_start:%d %b} to {risk.trip_end:%d %b %Y}", unit="days")]
    if "cancellation" in addons:
        sums.append(SumLine(label="Trip cancellation", amount=risk.trip_cost))
    return _finish(product, b, sums, {"medical_usd": cover.medical_usd, "addons": addons}, risk.trip_start,
                   risk.trip_end, review, notes)


RISK_MODELS: dict[str, type[BaseModel]] = {"home": HomeRisk, "motor": MotorRisk, "life": LifeRisk,
                                            "accident": AccidentRisk, "travel": TravelRisk}


def normalize_risk(product: Product, risk: dict) -> dict:
    """The details as stored: validated, with every default filled in."""
    data = dict(risk)
    if product.line == "motor":
        data["vehicle"] = "car" if product.id == "car-secure" else "two_wheeler"
    return parse(RISK_MODELS[product.line], data, "Details", product).model_dump(mode="json")


PRICERS = {"home": price_home, "motor": price_motor, "life": price_life, "accident": price_accident,
           "travel": price_travel}


def price(product: Product, risk: dict, cover: dict, start: date, end: date | None = None,
          ctx: Context | None = None) -> Pricing:
    """Price a product for a period (one year from `start` unless `end` is given; a trip sets its own dates)."""
    if product.line not in PRICERS:
        raise ValueError(f"{product.name} is priced by the health plan engine.")
    ctx = ctx or Context(inception=start, new_business=True)
    return PRICERS[product.line](product, risk, cover, start, end or one_year(start), ctx)
