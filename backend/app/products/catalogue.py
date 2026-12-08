"""The insurer's catalogue: ten policies across home, motor, life, accident, travel and health.

The insurer, the products and every rate are fictional, made to show how an insurer designs policies that work
for both sides and how each policy changes when the customer's life changes. Where a figure comes from Indian
regulation (GST, the motor no-claim bonus slabs, the IDV depreciation scale) it is tied to a dated rule.
The three health products are the health plans in products/plans.py; they keep their own engine.
"""

from app.models import AddOnSpec, Choice, CoverSection, FieldSpec, Plan, Product, ProductEvent
from app.products.plans import INSURER


# ---------------------------------------------------------------- form helpers

def money(key: str, label: str, hint: str = "", optional: bool = False) -> FieldSpec:
    return FieldSpec(key=key, label=label, kind="money", hint=hint, min=0, optional=optional)


def number(key: str, label: str, hint: str = "", lo: float | None = 0, hi: float | None = None,
           optional: bool = False) -> FieldSpec:
    return FieldSpec(key=key, label=label, kind="number", hint=hint, min=lo, max=hi, optional=optional)


def select(key: str, label: str, options: list[tuple[str, str]], hint: str = "", optional: bool = False) -> FieldSpec:
    return FieldSpec(key=key, label=label, kind="select", hint=hint, optional=optional,
                     options=[Choice(value=v, label=t) for v, t in options])


def flag(key: str, label: str, hint: str = "", default: bool = False) -> FieldSpec:
    return FieldSpec(key=key, label=label, kind="bool", hint=hint, default=default)


def day(key: str, label: str, hint: str = "", optional: bool = False) -> FieldSpec:
    return FieldSpec(key=key, label=label, kind="date", hint=hint, optional=optional)


def text(key: str, label: str, hint: str = "", optional: bool = True) -> FieldSpec:
    return FieldSpec(key=key, label=label, kind="text", hint=hint, optional=optional)


CONSTRUCTION = [("standard", "Standard finish (Rs 2,200 per sq ft to rebuild)"),
                ("premium", "Premium finish (Rs 3,000 per sq ft)"),
                ("luxury", "Luxury finish (Rs 4,200 per sq ft)")]
HAZARD = [("low", "Low (no history of floods or cyclones)"), ("moderate", "Moderate"),
          ("high", "High (flood plain, coast or earthquake zone V)")]
OCCUPANCY = [("self", "We live in it"), ("let_out", "Let out to tenants"), ("vacant", "Empty")]
FUEL = [("petrol", "Petrol"), ("diesel", "Diesel"), ("cng", "CNG (fitted by the maker)"), ("electric", "Electric")]
ZONE = [("A", "Zone A: Ahmedabad, Bengaluru, Chennai, Hyderabad, Kolkata, Mumbai, New Delhi, Pune"),
        ("B", "Zone B: the rest of India")]
NCB = [(str(p), f"{p}%") for p in (0, 20, 25, 35, 45, 50)]
OCCUPATION = [("1", "Class 1: office, professional or business work"),
              ("2", "Class 2: field work, supervising, light manual work"),
              ("3", "Class 3: heavy manual work, drivers, factory floor"),
              ("4", "Class 4: mining, explosives, offshore or armed combat")]
REGION = [("asia", "Asia (except Japan)"), ("schengen", "Europe (Schengen)"),
          ("world_ex_us", "Worldwide except USA and Canada"), ("world", "Worldwide including USA and Canada")]


# ---------------------------------------------------------------- home

HOME_EXCLUSIONS = [
    "Wear and tear, rust, damp and gradual deterioration",
    "Damage caused by the renovation work itself (the contractor's own insurance covers that)",
    "Theft while the home is left empty for more than 30 days, unless you told us",
    "Business stock and business equipment (a shop or office policy covers these)",
    "Cash, documents and items worth more than Rs 1 lakh each unless listed as valuables",
    "War, nuclear risks and deliberate damage by you",
]

HOME_SHIELD = Product(
    id="home-shield", name="Home Shield", line="home", insurer=INSURER,
    tagline="Your house and everything in it, insured for what it costs to rebuild today.",
    description=("Covers the building for its rebuild cost and your belongings for their replacement value against fire, "
                 "storms, floods, earthquakes, burst pipes, riots and burglary. The sum insured follows the house: "
                 "when you renovate, extend, let it out or start working from home, the policy is changed to match."),
    for_whom="People who own the house or flat they live in or let out.",
    term="One year, renewable every year",
    sections=[
        CoverSection(name="Building", what="Rebuild cost of the structure, walls, roof, floors and fixed fittings "
                                           "(including fixed equipment such as solar panels), with no deduction for age."),
        CoverSection(name="Contents", what="Furniture, appliances, clothes and household goods at replacement value, "
                                           "including burglary and theft."),
        CoverSection(name="Valuables (optional)", what="Jewellery, silver, art and collections, listed with a valuation."),
    ],
    addons=[
        AddOnSpec(key="rent", name="Alternative accommodation",
                  what="Pays rent elsewhere, or the rent you lose if the home is let out, for up to 12 months while "
                       "insured damage makes it unlivable.",
                  price="8% of the building premium (at least Rs 150)"),
        AddOnSpec(key="liability", name="Public liability (Rs 10 lakh)",
                  what="Injury or damage to other people caused by your home, such as a falling tile or a fire spreading.",
                  price="Rs 250 a year"),
        AddOnSpec(key="breakdown", name="Electrical and electronic breakdown",
                  what="Breakdown of fixed equipment (solar panels, inverters, lifts) and appliances, which fire cover "
                       "does not pay.",
                  price="Rs 2.50 per Rs 1,000 of equipment value"),
        AddOnSpec(key="inflation", name="Inflation guard",
                  what="Raises the building sum insured at every renewal in step with building costs (about 5% a "
                       "year), so the cover keeps up.",
                  price="5% of the building premium"),
    ],
    exclusions=HOME_EXCLUSIONS,
    customer_benefits=[
        "Rebuild cost cover: no deduction for the age of the building.",
        "A claim-free discount of 5% a year, up to 20%.",
        "5% off the building premium for smoke detectors or extinguishers, 10% off contents for a burglar alarm or CCTV.",
        "Mid-term changes are charged or refunded only for the days left in the year.",
        "A free yearly check that the sum insured still matches the rebuild cost.",
    ],
    insurer_benefits=[
        "The premium follows the real rebuild cost, so claims are priced correctly and are not disputed later.",
        "Safety discounts lower the chance and size of claims.",
        "Inspections before big increases stop people insuring only after a problem appears.",
        "Claim-free discounts keep careful customers for longer.",
    ],
    risk_fields=[
        text("city", "City or town"),
        number("built_up_sqft", "Built-up area (sq ft)", lo=100, hi=50_000),
        select("construction", "Finish of the house", CONSTRUCTION),
        number("year_built", "Year built", lo=1900, hi=2100),
        select("hazard_zone", "Flood and earthquake risk where the house is", HAZARD),
        select("occupancy", "Who lives there", OCCUPANCY),
        flag("security_alarm", "Burglar alarm or CCTV"),
        flag("fire_safety", "Smoke detectors or fire extinguishers"),
        money("contents_value", "Value of your belongings (replacement cost)"),
        money("valuables_value", "Jewellery, silver and art to insure", optional=True),
        money("fixtures_value", "Fixed equipment: solar panels, lift, modular kitchen",
              "Insured with the building", optional=True),
        flag("home_business", "Work or business is done from home"),
    ],
    cover_fields=[
        money("building_si", "Building sum insured", "Leave empty to insure the full rebuild cost", optional=True),
        money("contents_si", "Contents sum insured", "Leave empty to use the value of your belongings", optional=True),
        money("valuables_si", "Valuables sum insured", "Leave empty to use the value above", optional=True),
    ],
    events=[
        ProductEvent(key="renovation", title="Renovated or extended the house",
                     what="New rooms, a better finish, solar panels or a new kitchen raise the rebuild cost.",
                     fields=[
                         number("added_sqft", "New built-up area added (sq ft)", "0 if no rooms were added"),
                         select("new_construction", "Finish after the work", CONSTRUCTION,
                                "Leave as is if the finish did not change", optional=True),
                         money("fixtures_added", "New fixed equipment (solar panels, lift, kitchen)", optional=True),
                         flag("security_added", "A burglar alarm or CCTV was fitted"),
                         flag("fire_safety_added", "Smoke detectors or extinguishers were fitted"),
                         number("vacant_days", "Days the house stays empty during the work", lo=0, hi=366),
                         money("renovation_cost", "What the work cost", "For the record", optional=True),
                     ],
                     example={"added_sqft": 400, "new_construction": "premium", "fixtures_added": 300_000,
                              "security_added": True, "fire_safety_added": True, "vacant_days": 45,
                              "renovation_cost": 1_500_000}),
        ProductEvent(key="valuables", title="Bought jewellery or art",
                     what="Items of high value need to be listed, or a claim pays only the contents limit per item.",
                     fields=[money("value_added", "Value of the new items")],
                     example={"value_added": 400_000}),
        ProductEvent(key="let_out", title="Renting the house out",
                     what="Tenants change who is in the house and what belongs to you.",
                     fields=[money("monthly_rent", "Monthly rent"),
                             money("contents_left", "Value of your own things left in the house")],
                     example={"monthly_rent": 25_000, "contents_left": 150_000}),
        ProductEvent(key="move_home", title="Moved to another house",
                     what="The cover moves with you; the new house is priced for its own size, age and location.",
                     fields=[text("city", "City or town of the new house"),
                             number("built_up_sqft", "Built-up area (sq ft)", lo=100, hi=50_000),
                             select("construction", "Finish of the house", CONSTRUCTION),
                             number("year_built", "Year built", lo=1900, hi=2100),
                             select("hazard_zone", "Flood and earthquake risk", HAZARD)],
                     example={"city": "Pune", "built_up_sqft": 1500, "construction": "premium", "year_built": 2018,
                              "hazard_zone": "moderate"}),
        ProductEvent(key="home_business", title="Started working or a business from home",
                     what="Home policies do not cover business equipment, and visitors raise the liability risk.",
                     fields=[money("equipment_value", "Value of the business equipment"),
                             flag("clients_visit", "Clients or customers come to the house")],
                     example={"equipment_value": 200_000, "clients_visit": True}),
        ProductEvent(key="vacancy", title="Leaving the house empty for a while",
                     what="An empty house is easier to burgle; theft is covered only if you tell us.",
                     fields=[number("vacant_days", "Days the house will be empty", lo=1, hi=366)],
                     example={"vacant_days": 60}),
        ProductEvent(key="sum_review", title="Yearly check: is the sum insured still enough?",
                     what="Building costs rise every year; this compares the sum insured with today's rebuild cost."),
    ],
    gst_percent=18,
)

RENTERS_SHIELD = Product(
    id="renters-shield", name="Renter's Shield", line="home", insurer=INSURER,
    tagline="For tenants: your belongings, and your liability to the landlord.",
    description=("Covers what you own in a rented home against fire, floods, burglary and theft, and the damage you may "
                 "have to pay the landlord for. When you buy a home of your own, it converts to Home Shield and keeps "
                 "your claim-free discount."),
    for_whom="People living in a rented house, flat or PG.",
    term="One year, renewable every year",
    sections=[
        CoverSection(name="Contents", what="Furniture, appliances, clothes and household goods at replacement value."),
        CoverSection(name="Valuables (optional)", what="Jewellery, silver and art, listed with a valuation."),
    ],
    addons=[
        AddOnSpec(key="tenant_liability", name="Liability to the landlord (Rs 5 lakh)",
                  what="Damage you cause to the landlord's building or fittings, such as a fire or a burst pipe.",
                  price="Rs 400 a year"),
        AddOnSpec(key="rent", name="Alternative accommodation",
                  what="Pays a hotel or another rented home for up to 3 months if insured damage makes your home "
                       "unlivable.",
                  price="Rs 250 a year"),
        AddOnSpec(key="breakdown", name="Appliance breakdown",
                  what="Electrical or mechanical breakdown of your appliances.",
                  price="Rs 2.50 per Rs 1,000 of appliance value (30% of contents)"),
        AddOnSpec(key="liability", name="Public liability (Rs 10 lakh)",
                  what="Injury or damage to other people caused from your home.", price="Rs 250 a year"),
    ],
    exclusions=HOME_EXCLUSIONS[2:],
    customer_benefits=[
        "Insures only what you own: no building cost to pay for.",
        "Moves with you when you change rented homes.",
        "Converts to Home Shield when you buy a home, keeping your claim-free years.",
    ],
    insurer_benefits=[
        "Reaches young customers early, before they buy a home or a car.",
        "A low-cost product that leads to Home Shield, motor and life policies later.",
    ],
    risk_fields=[
        text("city", "City or town"),
        select("hazard_zone", "Flood and earthquake risk where you live", HAZARD),
        flag("security_alarm", "Burglar alarm or CCTV"),
        flag("fire_safety", "Smoke detectors or fire extinguishers"),
        money("contents_value", "Value of your belongings (replacement cost)"),
        money("valuables_value", "Jewellery, silver and art to insure", optional=True),
        flag("home_business", "Work or business is done from home"),
    ],
    cover_fields=[
        money("contents_si", "Contents sum insured", "Leave empty to use the value of your belongings", optional=True),
        money("valuables_si", "Valuables sum insured", "Leave empty to use the value above", optional=True),
    ],
    events=[
        ProductEvent(key="new_items", title="Bought new furniture or appliances",
                     what="More belongings need a higher contents sum insured.",
                     fields=[money("value_added", "Value of the new items")],
                     example={"value_added": 150_000}),
        ProductEvent(key="move_rented", title="Moved to another rented home",
                     what="The cover moves with you; the new address may carry a different flood risk.",
                     fields=[text("city", "City or town"), select("hazard_zone", "Flood and earthquake risk", HAZARD)],
                     example={"city": "Bengaluru", "hazard_zone": "moderate"}),
        ProductEvent(key="bought_home", title="Bought your own home",
                     what="The policy converts to Home Shield, adding the building, with your claim-free years kept.",
                     fields=[number("built_up_sqft", "Built-up area (sq ft)", lo=100, hi=50_000),
                             select("construction", "Finish of the house", CONSTRUCTION),
                             number("year_built", "Year built", lo=1900, hi=2100),
                             select("hazard_zone", "Flood and earthquake risk", HAZARD)],
                     example={"built_up_sqft": 1100, "construction": "standard", "year_built": 2020,
                              "hazard_zone": "low"}),
    ],
    gst_percent=18,
)


# ---------------------------------------------------------------- motor

def _motor_fields(car: bool) -> list[FieldSpec]:
    fields = [
        text("make_model", "Make and model", optional=False),
        text("registration", "Registration number"),
        select("fuel", "Fuel", FUEL if car else [f for f in FUEL if f[0] != "cng"]),
        number("engine_cc", "Engine size (cc)", "0 for an electric vehicle", lo=0, hi=8000),
        number("power_kw", "Motor power (kW), electric only", lo=0, hi=1000, optional=True),
        day("purchase_date", "Date of first registration"),
        money("ex_showroom", "Ex-showroom price when bought"),
        select("city_zone", "Where it is registered", ZONE),
        money("accessories_value", "Accessories fitted later (current value)", optional=True),
    ]
    if car:
        fields += [money("cng_kit_value", "CNG or LPG kit fitted later (value)", optional=True),
                   flag("cng_kit_endorsed", "The kit is recorded on the RC by the RTO")]
    fields += [
        select("usage", "Use", [("private", "Private use"), ("commercial", "Hire, taxi or delivery work")]),
        select("ncb_percent", "No-claim bonus earned so far", NCB, "From your last policy"),
        flag("anti_theft", "ARAI-approved anti-theft device"),
    ]
    return fields


MOTOR_EXCLUSIONS = [
    "Driving without a valid licence, or under the influence of alcohol or drugs",
    "Use for hire, taxi, ride-sharing or delivery under a private policy",
    "Wear and tear, mechanical or electrical breakdown",
    "Damage from a CNG kit or accessory not declared to us",
    "Consequential loss, and damage to tyres unless the vehicle is damaged at the same time",
]

CAR_SECURE = Product(
    id="car-secure", name="Car Secure", line="motor", insurer=INSURER,
    tagline="Comprehensive car cover that changes when your car does.",
    description=("Own damage up to the car's insured declared value (IDV), third-party liability required by law, and "
                 "the owner-driver's accident cover. Fitting a CNG kit, adding accessories, moving city, changing the "
                 "car or selling it are all handled as changes to the policy."),
    for_whom="Owners of private cars.",
    term="One year, renewable every year",
    sections=[
        CoverSection(name="Own damage", what="Accident, fire, theft, flood, storm, riot and transit damage to your car, "
                                             "up to its IDV (the showroom price less depreciation for age)."),
        CoverSection(name="Third-party liability", what="Death or injury to others (no limit) and damage to their "
                                                       "property (up to Rs 7.5 lakh), as the Motor Vehicles Act requires."),
        CoverSection(name="Owner-driver accident cover", what="Rs 15 lakh if the owner-driver dies or is permanently "
                                                             "disabled in an accident with the car."),
    ],
    addons=[
        AddOnSpec(key="zero_dep", name="Zero depreciation", what="Claims are paid without deducting depreciation on "
                  "parts. For cars up to 5 years old.", price="18% of the own-damage premium"),
        AddOnSpec(key="engine", name="Engine protect", what="Engine damage from water or oil leaks, which own-damage "
                  "cover excludes. For cars up to 5 years old.", price="6% of the own-damage premium"),
        AddOnSpec(key="rti", name="Return to invoice", what="After theft or a total loss, pays the invoice price "
                  "instead of the IDV. For cars up to 3 years old.", price="10% of the own-damage premium"),
        AddOnSpec(key="consumables", name="Consumables", what="Oil, nuts, bolts and coolant used in a repair.",
                  price="4% of the own-damage premium"),
        AddOnSpec(key="ncb_protect", name="NCB protector", what="One claim a year without losing your no-claim bonus. "
                  "Needs a bonus of 25% or more.", price="8% of the own-damage premium"),
        AddOnSpec(key="rsa", name="Roadside assistance", what="Towing, flat tyre, battery jump-start, fuel delivery.",
                  price="Rs 199 a year"),
    ],
    exclusions=MOTOR_EXCLUSIONS,
    customer_benefits=[
        "No-claim bonus of 20% to 50% off own damage, and it moves with you to your next car.",
        "Discount for an ARAI-approved anti-theft device.",
        "Declared kits and accessories are covered at their value.",
        "Changes mid-year are charged or refunded only for the days left.",
    ],
    insurer_benefits=[
        "Declared CNG kits and accessories are priced, so a claim on them is expected and paid without a dispute.",
        "The no-claim bonus rewards careful drivers and keeps them renewing.",
        "Commercial use is moved to the right policy instead of creating unpriced risk.",
    ],
    risk_fields=_motor_fields(car=True),
    cover_fields=[flag("owner_driver_pa", "Owner-driver accident cover (Rs 15 lakh)",
                       "Required by law unless you already have Rs 15 lakh of personal accident cover", default=True)],
    events=[
        ProductEvent(key="cng_kit", title="Fitted a CNG or LPG kit",
                     what="A kit fitted after purchase must be on the RC and declared, or damage from it is not covered.",
                     fields=[money("kit_value", "Value of the kit"),
                             flag("rc_endorsed", "The RTO has recorded the kit on the RC")],
                     example={"kit_value": 55_000, "rc_endorsed": True}),
        ProductEvent(key="accessories", title="Added accessories",
                     what="Alloy wheels, a music system or a dash camera fitted later are covered only if declared.",
                     fields=[money("value_added", "Value of the accessories")],
                     example={"value_added": 40_000}),
        ProductEvent(key="new_vehicle", title="Bought a new car in place of the old one",
                     what="The policy moves to the new car and your no-claim bonus goes with you.",
                     fields=[text("make_model", "Make and model", optional=False),
                             select("fuel", "Fuel", FUEL),
                             number("engine_cc", "Engine size (cc)", "0 for electric", lo=0, hi=8000),
                             number("power_kw", "Motor power (kW), electric only", lo=0, hi=1000, optional=True),
                             money("ex_showroom", "Ex-showroom price")],
                     example={"make_model": "Hyundai Creta 1.5", "fuel": "petrol", "engine_cc": 1497,
                              "ex_showroom": 1_400_000}),
        ProductEvent(key="move_city", title="Moved to another city",
                     what="The own-damage rate depends on where the car is kept and registered.",
                     fields=[select("city_zone", "New city", ZONE)],
                     example={"city_zone": "A"}),
        ProductEvent(key="commercial_use", title="Started using the car for taxi or delivery work",
                     what="A private car policy does not cover hire or reward; claims made while working are refused.",
                     example={}),
        ProductEvent(key="sell_vehicle", title="Sold the car",
                     what="The policy goes to the buyer; the no-claim bonus stays with you for your next car.",
                     fields=[text("new_owner", "Name of the buyer", optional=False)],
                     example={"new_owner": "R. Kumar"}),
    ],
    gst_percent=18,
    rule_ids=["MOTOR-IDV", "MOTOR-NCB", "MOTOR-TP"],
)

BIKE_WORDING = {
    "accessories": ("Added accessories", "Crash guards, a top box or a phone mount fitted later are covered only if "
                                         "declared."),
    "move_city": ("Moved to another city", "The own-damage rate depends on where the two-wheeler is kept and registered."),
    "sell_vehicle": ("Sold the two-wheeler", "The policy goes to the buyer; the no-claim bonus stays with you for your "
                                             "next vehicle."),
}


def _for_bike(event: ProductEvent) -> ProductEvent:
    title, what = BIKE_WORDING[event.key]
    return event.model_copy(update={"title": title, "what": what})


BIKE_SECURE = Product(
    id="bike-secure", name="Two-Wheeler Secure", line="motor", insurer=INSURER,
    tagline="Comprehensive cover for scooters and motorcycles.",
    description=("Own damage up to the IDV, third-party liability required by law and the owner-driver's accident "
                 "cover. Includes the change many riders forget to report: starting delivery work."),
    for_whom="Owners of scooters and motorcycles.",
    term="One year, renewable every year",
    sections=[
        CoverSection(name="Own damage", what="Accident, fire, theft and flood damage, up to the IDV."),
        CoverSection(name="Third-party liability", what="Death or injury to others (no limit) and damage to their "
                                                       "property (up to Rs 1 lakh)."),
        CoverSection(name="Owner-driver accident cover", what="Rs 15 lakh for death or permanent disability."),
    ],
    addons=[a for a in CAR_SECURE.addons if a.key in ("zero_dep", "consumables", "ncb_protect")] + [
        AddOnSpec(key="rsa", name="Roadside assistance", what="Towing, flat tyre and fuel delivery.",
                  price="Rs 99 a year")],
    exclusions=MOTOR_EXCLUSIONS,
    customer_benefits=CAR_SECURE.customer_benefits[:2] + ["Changes mid-year are charged only for the days left."],
    insurer_benefits=CAR_SECURE.insurer_benefits[1:],
    risk_fields=_motor_fields(car=False),
    cover_fields=CAR_SECURE.cover_fields,
    events=[_for_bike(e) for e in CAR_SECURE.events if e.key in ("accessories", "move_city", "sell_vehicle")] + [
        ProductEvent(key="new_vehicle", title="Bought a new two-wheeler in place of the old one",
                     what="The policy moves to the new vehicle and your no-claim bonus goes with you.",
                     fields=[text("make_model", "Make and model", optional=False),
                             select("fuel", "Fuel", [f for f in FUEL if f[0] != "cng"]),
                             number("engine_cc", "Engine size (cc)", "0 for electric", lo=0, hi=2000),
                             number("power_kw", "Motor power (kW), electric only", lo=0, hi=100, optional=True),
                             money("ex_showroom", "Ex-showroom price")],
                     example={"make_model": "Ather 450X", "fuel": "electric", "engine_cc": 0, "power_kw": 6.4,
                              "ex_showroom": 150_000}),
        ProductEvent(key="commercial_use", title="Started food or parcel delivery on it",
                     what="Delivery work is hire or reward: a private policy does not cover it.", example={}),
    ],
    gst_percent=18,
    rule_ids=["MOTOR-IDV", "MOTOR-NCB", "MOTOR-TP"],
)


# ---------------------------------------------------------------- life

TERM_LIFE = Product(
    id="term-life", name="Term Life Protect", line="life", insurer=INSURER,
    tagline="Pure life cover at a level premium, that grows with your family.",
    description=("Pays the sum assured to your nominee if you die during the term. The premium is fixed at the age you "
                 "join. When you marry, have a child or take a home loan, you can raise the cover without new medical "
                 "tests; if you give up tobacco, you move to non-tobacco rates."),
    for_whom="Earning adults from 18 to 60 with people who depend on their income.",
    term="To age 60, 65, 70 or 75, with a yearly premium",
    sections=[
        CoverSection(name="Death benefit", what="The sum assured, plus every increase, paid to the nominee."),
        CoverSection(name="Life-stage increases", what="Raise the cover without medical tests within 6 months of "
                     "marriage (+50% of the original cover), a child's birth (+25% each) or a home loan (up to the "
                     "loan), before age 50, up to double the original cover and at most Rs 1 crore in all."),
    ],
    addons=[
        AddOnSpec(key="adb", name="Accidental death benefit", what="Pays the sum assured again (up to Rs 1 crore) "
                  "if death is caused by an accident.", price="Rs 0.40 per Rs 1,000"),
        AddOnSpec(key="ci", name="Critical illness", what="Pays 25% of the sum assured (up to Rs 25 lakh) on "
                  "diagnosis of one of 34 listed illnesses.", price="By age, from Rs 1.20 per Rs 1,000"),
        AddOnSpec(key="wop", name="Waiver of premium", what="Future premiums are waived after permanent disability "
                  "or a critical illness; the cover continues.", price="4% of the life premium"),
    ],
    exclusions=["Suicide within the first 12 months (80% of premiums paid are returned)",
                "Death from a hazardous activity or job not declared to us",
                "Death from a tobacco-related illness if tobacco use was hidden"],
    customer_benefits=[
        "The premium is fixed for the whole term at your joining age.",
        "Life-stage increases without new medical tests.",
        "Lower non-tobacco rates once you have been tobacco-free for 12 months.",
        "No GST on individual life insurance premiums.",
    ],
    insurer_benefits=[
        "More cover is sold to customers it already knows, with no new medical cost.",
        "Cover is capped by income, which keeps the sum assured in line with the real financial loss.",
        "Rewarding quitting tobacco lowers mortality in the book and keeps good risks from leaving.",
    ],
    risk_fields=[
        day("birth_date", "Date of birth"),
        flag("tobacco", "Uses tobacco in any form"),
        money("annual_income", "Annual income"),
        select("occupation_class", "Work", OCCUPATION),
        select("marital", "Marital status", [("single", "Single"), ("married", "Married")]),
        number("children", "Children", lo=0, hi=10),
        money("home_loan", "Home loan outstanding", optional=True),
        flag("hazardous_hobby", "Hazardous hobby (diving, skydiving, mountaineering, motor racing)"),
        select("residence", "Lives in", [("india", "India"), ("abroad", "Outside India")]),
        text("nominee", "Nominee"),
    ],
    cover_fields=[
        money("sum_assured", "Sum assured"),
        select("cover_to_age", "Cover until age", [(str(a), str(a)) for a in (60, 65, 70, 75)]),
    ],
    events=[
        ProductEvent(key="marriage", title="Got married",
                     what="A spouse now depends on your income, and the nominee should be updated.",
                     fields=[day("event_date", "Date of marriage", "Leave empty if it is the date of the change",
                                 optional=True),
                             text("new_nominee", "New nominee"),
                             money("increase", "Extra cover wanted", "Leave empty for our recommendation (half the "
                                   "original cover); 0 for none", optional=True)],
                     example={"new_nominee": "Kavya Mehta (wife)"}),
        ProductEvent(key="child_birth", title="Had a child",
                     what="Another dependant, for many years.",
                     fields=[day("event_date", "Date of birth of the child", "Leave empty if it is the date of the "
                                 "change", optional=True),
                             money("increase", "Extra cover wanted", "Leave empty for our recommendation (a quarter of "
                                   "the original cover); 0 for none", optional=True)],
                     example={}),
        ProductEvent(key="home_loan", title="Took a home loan",
                     what="If you die, your family must still repay the loan.",
                     fields=[money("loan_amount", "Loan amount"), number("loan_years", "Loan term (years)", lo=1, hi=30),
                             day("event_date", "Date the loan was taken", "Leave empty if it is the date of the change",
                                 optional=True),
                             money("increase", "Extra cover wanted", "Leave empty to cover the loan; 0 for none",
                                   optional=True)],
                     example={"loan_amount": 4_000_000, "loan_years": 20}),
        ProductEvent(key="income_rise", title="Income went up",
                     what="Cover of 10 to 15 times income replaces what the family would lose.",
                     fields=[money("new_income", "New annual income"),
                             money("increase", "Extra cover wanted", "Leave empty for our recommendation",
                                   optional=True)],
                     example={"new_income": 2_400_000}),
        ProductEvent(key="quit_tobacco", title="Gave up tobacco",
                     what="After 12 months without tobacco and a negative test, you move to non-tobacco rates.",
                     fields=[number("months_free", "Months without tobacco", lo=0, hi=600),
                             flag("test_negative", "Cotinine test came back negative")],
                     example={"months_free": 14, "test_negative": True}),
        ProductEvent(key="hazardous_hobby", title="Took up a hazardous hobby",
                     what="Diving, skydiving or mountaineering must be declared, or a death caused by it is not paid.",
                     fields=[text("activity", "Activity", optional=False)], example={"activity": "Scuba diving"}),
        ProductEvent(key="move_abroad", title="Moving to live abroad",
                     what="The cover continues worldwide once the new country is declared.",
                     fields=[text("country", "Country", optional=False)], example={"country": "Canada"}),
    ],
    gst_percent=0,
    gst_note="individual life insurance premiums paid from 22 September 2025 carry no GST.",
    rule_ids=["GST-LIFE"],
)


# ---------------------------------------------------------------- personal accident

ACCIDENT_GUARD = Product(
    id="accident-guard", name="Accident Guard", line="accident", insurer=INSURER,
    tagline="Income protection for accidents, priced by the work you do.",
    description=("Pays the sum insured for accidental death or permanent total disability, a share for partial "
                 "disability, and (with the add-on) a weekly income while you cannot work. The price follows your "
                 "occupation, so a change of job is a change to the policy."),
    for_whom="Earning adults from 18 to 65, especially those who travel or do physical work.",
    term="One year, renewable to age 70",
    sections=[
        CoverSection(name="Accidental death", what="100% of the sum insured."),
        CoverSection(name="Permanent total disability", what="100% of the sum insured (loss of both eyes or limbs, "
                                                             "total paralysis)."),
        CoverSection(name="Permanent partial disability", what="A share of the sum insured from the policy's scale, "
                                                              "e.g. 50% for one hand."),
    ],
    addons=[
        AddOnSpec(key="ttd", name="Weekly income (temporary disability)", what="0.5% of the sum insured a week, up to "
                  "Rs 20,000 a week, for up to 104 weeks while you cannot work.", price="40% of the base premium"),
        AddOnSpec(key="education", name="Children's education", what="Rs 50,000 for each child (up to two) after "
                  "accidental death or permanent disability.", price="Rs 300 a year"),
        AddOnSpec(key="hospital", name="Accident hospital bills", what="Hospital bills after an accident, up to 10% of "
                  "the sum insured.", price="20% of the base premium"),
        AddOnSpec(key="adventure", name="Adventure sports", what="Covers accidents while trekking, diving, rafting or "
                  "paragliding, which are otherwise excluded.", price="50% of the base premium"),
    ],
    exclusions=["Adventure sports unless the add-on is taken", "Accidents under alcohol or drugs",
                "Self-inflicted injury", "Illness (this is accident cover only)", "War and armed forces in combat"],
    customer_benefits=["Cover up to 10 times your annual income.", "A claim-free discount of 5% a year, up to 20%.",
                       "Worldwide, 24 hours a day."],
    insurer_benefits=["Occupation-based pricing keeps premiums fair across the book.",
                      "Income-based limits match payouts to the real loss of income."],
    risk_fields=[
        day("birth_date", "Date of birth"),
        select("occupation_class", "Work", OCCUPATION),
        money("annual_income", "Annual income"),
        flag("adventure_sports", "Does adventure sports"),
        number("children", "Children", lo=0, hi=10),
    ],
    cover_fields=[money("sum_insured", "Sum insured", "Up to 10 times your annual income")],
    events=[
        ProductEvent(key="job_change", title="Changed job",
                     what="The premium depends on how risky the work is.",
                     fields=[select("occupation_class", "New work", OCCUPATION),
                             money("new_income", "New annual income", "Leave empty if it did not change",
                                   optional=True)],
                     example={"occupation_class": "2", "new_income": 900_000}),
        ProductEvent(key="income_rise", title="Income went up",
                     what="A higher income can be protected with a higher sum insured.",
                     fields=[money("new_income", "New annual income"),
                             money("sum_insured", "New sum insured", "Leave empty for 10 times income", optional=True)],
                     example={"new_income": 1_200_000}),
        ProductEvent(key="adventure", title="Started adventure sports",
                     what="Accidents during adventure sports are excluded unless the add-on is taken.",
                     example={}),
        ProductEvent(key="child_birth", title="Had a child", what="The education add-on protects a child's schooling.",
                     example={}),
    ],
    gst_percent=18,
    gst_note="the exemption for individual health insurance may not reach a standalone accident policy, so GST is "
             "charged here.",
)


# ---------------------------------------------------------------- travel

TRAVEL_SAFE = Product(
    id="travel-safe", name="Travel Safe", line="travel", insurer=INSURER,
    tagline="Medical and trip cover abroad, changed on the go when plans change.",
    description=("Emergency medical treatment and evacuation abroad, plus lost baggage and passport, for one trip. "
                 "If the trip is extended, a country is added or someone joins, the policy is changed for the days "
                 "left; if the trip is cancelled before departure, the premium is refunded."),
    for_whom="Indian residents travelling abroad for holidays or business, up to age 80.",
    term="The days of the trip, up to 180 days",
    sections=[
        CoverSection(name="Medical", what="Emergency treatment, hospital stay and medical evacuation up to the medical "
                                          "sum insured (in US dollars)."),
        CoverSection(name="Travel", what="Lost checked-in baggage (USD 500), lost passport (USD 250), personal "
                                         "liability (USD 100,000)."),
    ],
    addons=[
        AddOnSpec(key="cancellation", name="Trip cancellation", what="Refunds prepaid, non-refundable bookings if the "
                  "trip is cancelled for illness, death in the family or a visa refusal.",
                  price="4% of the trip cost"),
        AddOnSpec(key="adventure", name="Adventure activities", what="Skiing, diving and trekking up to 4,000 m.",
                  price="35% of the premium"),
    ],
    exclusions=["Illness that existed before the trip (unless life-threatening)", "Travel against medical advice",
                "Adventure activities without the add-on", "Trips longer than 180 days"],
    customer_benefits=["Meets the Schengen visa requirement (at least EUR 30,000 of medical cover).",
                       "Extend the trip from abroad, before the policy ends.",
                       "Full refund less Rs 250 if the trip is cancelled before departure."],
    insurer_benefits=["Short, well-defined risk with prices by region, age and days.",
                      "Extensions are sold before a claim, not after: no extension once something has happened."],
    risk_fields=[
        select("region", "Where you are going", REGION),
        day("trip_start", "Leaving on"), day("trip_end", "Back on"),
        number("adults", "Travellers aged 18 to 60", lo=0, hi=20),
        number("children", "Children under 18", lo=0, hi=20),
        number("seniors", "Travellers aged 61 to 70", lo=0, hi=20),
        number("elders", "Travellers aged 71 to 80", lo=0, hi=20),
        money("trip_cost", "Prepaid trip cost", "Needed for cancellation cover", optional=True),
        flag("adventure", "Adventure activities planned"),
    ],
    cover_fields=[select("medical_usd", "Medical sum insured",
                         [(str(v), f"USD {v:,}") for v in (50_000, 100_000, 250_000, 500_000)])],
    events=[
        ProductEvent(key="extend_trip", title="Extending the trip",
                     what="Extend before the policy ends; an illness that began on the trip is not covered in the "
                          "extra days.",
                     fields=[day("new_end", "New return date"),
                             flag("had_claim", "A claim was made or treatment needed on this trip")],
                     example={"had_claim": False}),
        ProductEvent(key="add_destination", title="Adding a country",
                     what="Travelling to a costlier region raises the premium for the days left.",
                     fields=[select("region", "New region", REGION)], example={"region": "world"}),
        ProductEvent(key="add_traveller", title="Someone joins the trip",
                     what="Each traveller is priced for their age and the days left.",
                     fields=[number("adults", "Extra travellers aged 18 to 60", lo=0, hi=20),
                             number("children", "Extra children", lo=0, hi=20),
                             number("seniors", "Extra travellers aged 61 to 70", lo=0, hi=20)],
                     example={"adults": 1, "children": 0, "seniors": 0}),
        ProductEvent(key="cancel_trip", title="Trip cancelled",
                     what="Before departure the premium is refunded, less a Rs 250 fee.", example={}),
    ],
    gst_percent=18,
    gst_note="the exemption for individual health insurance may not reach a standalone travel policy, so GST is "
             "charged here.",
)

GENERAL_PRODUCTS = [HOME_SHIELD, RENTERS_SHIELD, CAR_SECURE, BIKE_SECURE, TERM_LIFE, ACCIDENT_GUARD, TRAVEL_SAFE]
BY_ID = {p.id: p for p in GENERAL_PRODUCTS}
PREFIX = {"home-shield": "HS", "renters-shield": "RS", "car-secure": "CS", "bike-secure": "TW", "term-life": "TL",
          "accident-guard": "AG", "travel-safe": "TS"}


# ---------------------------------------------------------------- health (from the health plans)

HEALTH_EVENTS = [
    ProductEvent(key="new_illness", title="Diagnosed with a new illness",
                 what="An illness that began after joining brings no new loading; one hidden before joining is reviewed."),
    ProductEvent(key="new_member", title="Married or had a baby",
                 what="The new member is underwritten and serves their own waiting periods from the day they join."),
    ProductEvent(key="more_cover", title="Needs more cover",
                 what="The extra sum insured serves the waiting periods again; the old amount keeps its credit."),
    ProductEvent(key="move_city", title="Moved city", what="The premium zone changes with the city."),
    ProductEvent(key="copay", title="Wants a lower premium", what="A co-pay lowers the premium and every payout."),
]


def health_product(plan: Plan) -> Product:
    t = plan.terms
    w = t.waiting
    waits = "; ".join([f"{w.initial_days}-day initial wait (not for accidents)"]
                      + ([f"listed illnesses after {w.specific_disease_months} months"] if w.specific_disease_months else [])
                      + ([f"pre-existing illnesses after {w.pre_existing_months} months"] if w.pre_existing_months else []))
    return Product(
        id=f"health-{plan.id}", name=plan.name, line="health", insurer=INSURER, plan_id=plan.id,
        tagline=plan.description or "Health insurance for hospital stays.",
        description=(f"Hospital treatment for the family up to the sum insured, from Rs "
                     f"{min(plan.sums_insured):,.0f} to Rs {max(plan.sums_insured):,.0f}. Priced by age, city and "
                     "cover; each member is underwritten. Changes are reassessed and issued as endorsements."),
        for_whom="Individuals and families." if plan.min_entry_age < 50 else "People aged 50 and over.",
        term="One year, renewable for life",
        sections=[CoverSection(name="Hospital treatment", what="In-patient treatment, day-care, pre- and "
                                                               "post-hospitalisation and ambulance."),
                  CoverSection(name="Waiting periods", what=waits)],
        addons=[AddOnSpec(key=a.key, name=a.name, what=a.what, price=f"{a.loading_percent:g}% of the premium")
                for a in plan.addons],
        exclusions=t.exclusions[:6],
        customer_benefits=["No GST on individual health premiums.",
                           "Claims cannot be questioned for non-disclosure after 5 years of continuous cover.",
                           "Renewal cannot be refused because you claimed."],
        insurer_benefits=["Underwriting by member keeps the premium in line with each person's risk.",
                          "Waiting periods and the layer rule stop people buying cover only when they need it."],
        events=HEALTH_EVENTS, gst_percent=0, gst_note="individual health insurance premiums carry no GST.",
        rule_ids=["GST-HEALTH", "MORA-60", "RENEW-01"],
    )


def all_products(plans: list[Plan]) -> list[Product]:
    return GENERAL_PRODUCTS + [health_product(p) for p in plans]


def get_product(product_id: str) -> Product:
    try:
        return BY_ID[product_id]
    except KeyError:
        raise LookupError(f"No product '{product_id}'.") from None
