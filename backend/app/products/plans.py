"""Example health plans as an insurer would define them: the cover rules (a PolicyTerms template) and the
premium rating (age bands, sum-insured factors, zones, family discount, co-pay discount, add-ons, underwriting).

The insurer and all rates are fictional and for demonstration: real insurers file their own rates with IRDAI.
The structure (age bands, zones, floater pricing, loadings for declared illnesses) is how retail health plans
in India are commonly priced.
"""

from app.models import AddOn, AgeBand, Plan, PolicyTerms, RoomLimit, SiFactor, UnderwritingRule, WaitingPeriods

INSURER = "Demo Health Insurance (fictional)"

STANDARD_EXCLUSIONS = [
    "Cosmetic or plastic surgery",
    "Obesity or weight control treatment",
    "Treatment for alcoholism or drug abuse",
    "Self-inflicted injury",
    "Hazardous or adventure sports",
    "Experimental or unproven treatment",
    "Change-of-gender treatment",
    "Sterility and infertility",
]

SPECIFIC_DISEASES = ["cataract", "hernia", "knee replacement", "kidney stone", "gall bladder", "piles", "sinusitis",
                     "tonsils", "hysterectomy"]

UNDERWRITING = [
    UnderwritingRule(keywords=["diabetes", "diabetic", "sugar"], label="Diabetes", action="load", loading_percent=15),
    UnderwritingRule(keywords=["hypertension", "blood pressure"], label="High blood pressure", action="load",
                     loading_percent=10),
    UnderwritingRule(keywords=["thyroid", "asthma", "cholesterol"], label="Thyroid / asthma / cholesterol",
                     action="accept"),
    UnderwritingRule(keywords=["heart", "cardiac", "angioplasty", "bypass"], label="Heart disease", action="load",
                     loading_percent=30),
    UnderwritingRule(keywords=["cancer", "tumour", "tumor"], label="Cancer", action="decline"),
    UnderwritingRule(keywords=["kidney failure", "dialysis", "cirrhosis"], label="Organ failure", action="decline"),
]

ADULT_BANDS = [
    AgeBand(max_age=17, premium=3_800), AgeBand(max_age=25, premium=4_900), AgeBand(max_age=35, premium=6_100),
    AgeBand(max_age=40, premium=7_400), AgeBand(max_age=45, premium=9_100), AgeBand(max_age=50, premium=12_300),
    AgeBand(max_age=55, premium=15_800), AgeBand(max_age=60, premium=20_400), AgeBand(max_age=65, premium=26_500),
    AgeBand(max_age=70, premium=33_000), AgeBand(max_age=75, premium=40_500), AgeBand(max_age=120, premium=48_000),
]

SI_FACTORS = [SiFactor(sum_insured=300_000, factor=0.75), SiFactor(sum_insured=500_000, factor=1.0),
              SiFactor(sum_insured=1_000_000, factor=1.4), SiFactor(sum_insured=1_500_000, factor=1.65),
              SiFactor(sum_insured=2_500_000, factor=2.0), SiFactor(sum_insured=5_000_000, factor=2.6)]

ADDONS = [
    AddOn(key="room_rent_waiver", name="Room-rent waiver", loading_percent=8,
          what="Removes the room-rent limit, so no proportionate cut on doctor, nursing and OT charges."),
    AddOn(key="consumables", name="Consumables cover", loading_percent=5,
          what="Pays IRDAI List I items (gloves, masks, PPE...) that are otherwise not paid."),
]


def default_plans() -> list[Plan]:
    essential = Plan(
        id="essential-care", name="Essential Care", insurer=INSURER,
        description=("A basic plan for individuals and young families. Room rent up to 1% of the sum insured per day, "
                     "standard waiting periods, no co-pay."),
        terms=PolicyTerms(
            policy_name="Essential Care", insurer=INSURER, sum_insured=500_000,
            room_rent=RoomLimit(kind="percent_of_si", percent=1), icu_limit=RoomLimit(kind="percent_of_si", percent=2),
            waiting=WaitingPeriods(initial_days=30, pre_existing_months=36, specific_disease_months=24,
                                   specific_diseases=SPECIFIC_DISEASES, maternity_months=None),
            exclusions=STANDARD_EXCLUSIONS, pre_hospitalisation_days=30, post_hospitalisation_days=60),
        age_bands=ADULT_BANDS, si_factors=SI_FACTORS, addons=ADDONS, underwriting=UNDERWRITING,
        sums_insured=[300_000, 500_000, 1_000_000, 1_500_000], max_entry_age=65,
    )
    family = Plan(
        id="family-shield", name="Family Shield Plus", insurer=INSURER,
        description=("A wider family plan: no room-rent limit, consumables included, shorter pre-existing waiting "
                     "(24 months) and maternity cover after 24 months. Costs about 30% more."),
        terms=PolicyTerms(
            policy_name="Family Shield Plus", insurer=INSURER, sum_insured=1_000_000,
            room_rent=RoomLimit(kind="none"), icu_limit=RoomLimit(kind="none"), consumables_cover=True,
            waiting=WaitingPeriods(initial_days=30, pre_existing_months=24, specific_disease_months=24,
                                   specific_diseases=SPECIFIC_DISEASES, maternity_months=24),
            exclusions=STANDARD_EXCLUSIONS, pre_hospitalisation_days=60, post_hospitalisation_days=180),
        age_bands=[AgeBand(max_age=b.max_age, premium=round(b.premium * 1.3, -1)) for b in ADULT_BANDS],
        si_factors=SI_FACTORS, addons=[], underwriting=UNDERWRITING,
        sums_insured=[500_000, 1_000_000, 1_500_000, 2_500_000, 5_000_000], max_entry_age=65,
    )
    senior = Plan(
        id="senior-secure", name="Senior Secure", insurer=INSURER,
        description=("For people aged 56 to 75. A 20% co-pay on every claim keeps the premium down; pre-existing "
                     "illnesses are covered after 24 months."),
        terms=PolicyTerms(
            policy_name="Senior Secure", insurer=INSURER, sum_insured=500_000, copay_percent=20,
            room_rent=RoomLimit(kind="percent_of_si", percent=1), icu_limit=RoomLimit(kind="percent_of_si", percent=2),
            waiting=WaitingPeriods(initial_days=30, pre_existing_months=24, specific_disease_months=24,
                                   specific_diseases=SPECIFIC_DISEASES),
            exclusions=STANDARD_EXCLUSIONS, pre_hospitalisation_days=30, post_hospitalisation_days=60),
        age_bands=[AgeBand(max_age=b.max_age, premium=round(b.premium * 0.8, -1)) for b in ADULT_BANDS if b.max_age > 55],
        si_factors=SI_FACTORS, addons=ADDONS[:1], underwriting=UNDERWRITING,
        sums_insured=[300_000, 500_000, 1_000_000], copay_discounts={"20": 0}, max_entry_age=75,
        medical_tests_from_age=56, min_entry_age=56,
    )
    return [essential, family, senior]
