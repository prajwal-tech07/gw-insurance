"""The insurer's ten policies and how each line is priced. Expected figures are worked out by hand in the comments."""

from datetime import date

import pytest

from app.engine.customers import SAMPLES
from app.engine.rating import (
    HOME_DEDUCTIBLE,
    MotorRisk,
    cost_index,
    depreciation,
    gst_for,
    home_claim,
    idv,
    next_ncb,
    price,
    rebuild_value,
    third_party,
    HomeRisk,
)
from app.products.catalogue import BY_ID, GENERAL_PRODUCTS, PREFIX, all_products, get_product
from app.products.plans import default_plans

ON = date(2026, 12, 8)


def test_the_catalogue_has_ten_policies():
    products = all_products(default_plans())
    assert len(products) == 10
    assert len({p.id for p in products}) == 10
    assert {p.line for p in products} == {"home", "motor", "life", "accident", "travel", "health"}
    assert set(PREFIX) == set(BY_ID)
    with pytest.raises(LookupError):
        get_product("pet-insurance")


@pytest.mark.parametrize("product", GENERAL_PRODUCTS, ids=lambda p: p.id)
def test_every_product_explains_itself_and_its_changes(product):
    assert product.customer_benefits and product.insurer_benefits and product.sections and product.exclusions
    assert product.risk_fields
    assert len(product.events) >= 3
    for event in product.events:
        keys = {f.key for f in event.fields}
        assert set(event.example) <= keys, f"{event.key}: example answers a question the form does not ask"
        for f in event.fields:
            if f.kind == "select":
                assert f.options, f"{event.key}.{f.key} has no options"


@pytest.mark.parametrize("product_id", list(SAMPLES))
def test_every_sample_customer_can_be_priced(product_id):
    product = get_product(product_id)
    sample = SAMPLES[product_id]
    p = price(product, sample.risk(ON, ON), sample.cover, ON)
    assert p.total == p.net + p.gst > 0
    assert p.gst == round(p.net * p.gst_percent / 100)
    assert p.steps[-1].amount == p.total  # every step shows the running premium, ending at what is paid
    assert p.decision == "accept"


def test_third_party_premium_is_the_government_rate():
    def car(cc, **kw):
        return MotorRisk(make_model="x", purchase_date=ON, ex_showroom=500_000, engine_cc=cc, **kw)
    assert third_party(car(999)) == 2094
    assert third_party(car(1000)) == 2094
    assert third_party(car(1197)) == 3416
    assert third_party(car(1500)) == 3416
    assert third_party(car(1501)) == 7897
    assert third_party(car(1197, cng_kit_value=50_000)) == 3416 + 60  # a CNG or LPG kit adds Rs 60
    assert third_party(car(0, fuel="electric", power_kw=30)) == 1780
    bike = MotorRisk(vehicle="two_wheeler", make_model="x", purchase_date=ON, ex_showroom=90_000, engine_cc=124)
    assert third_party(bike) == 714


def test_insured_value_follows_the_depreciation_scale():
    bought = date(2020, 1, 15)
    assert depreciation(bought, date(2020, 7, 15)) == 0.05  # 6 months
    assert depreciation(bought, date(2020, 7, 16)) == 0.15  # just over 6 months
    assert depreciation(bought, date(2021, 1, 15)) == 0.15  # 1 year
    assert depreciation(bought, date(2022, 1, 15)) == 0.20  # 2 years
    assert depreciation(bought, date(2023, 1, 15)) == 0.30
    assert depreciation(bought, date(2024, 1, 15)) == 0.40
    assert depreciation(bought, date(2025, 1, 15)) == 0.50  # 5 years
    assert depreciation(bought, date(2025, 2, 15)) == 0.55  # past 5 years: agreed, 5% a year more
    risk = MotorRisk(make_model="x", purchase_date=bought, ex_showroom=750_000, engine_cc=1197, accessories_value=20_000)
    assert idv(risk, date(2023, 1, 15)) == 750_000 * 0.70 + 20_000  # Rs 5,45,000


def test_no_claim_bonus_steps():
    steps = [0]
    for _ in range(6):
        steps.append(next_ncb(steps[-1]))
    assert steps == [0, 20, 25, 35, 45, 50, 50]


def test_gst_on_life_premiums_ends_on_22_september_2025():
    life = get_product("term-life")
    assert gst_for(life, date(2025, 9, 21)) == (18.0, None)
    assert gst_for(life, date(2025, 9, 22)) == (0.0, "GST-LIFE")
    assert gst_for(get_product("home-shield"), date(2026, 1, 1)) == (18, None)


def test_home_claims_are_cut_in_proportion_when_under_insured():
    # Rs 10 lakh fire; house insured for Rs 21.2 lakh but costing Rs 51 lakh to rebuild (42%, under the 85% limit):
    # 10,00,000 x 21.2 / 51 = 4,15,686, less the Rs 5,000 deductible.
    assert home_claim(1_000_000, 2_120_000, 5_100_000) == 410_686
    assert home_claim(1_000_000, 4_340_000, 5_100_000) == 1_000_000 - HOME_DEDUCTIBLE  # 85%: paid in full
    assert home_claim(3_000_000, 2_000_000, 2_000_000) == 2_000_000 - HOME_DEDUCTIBLE  # never more than insured


def test_rebuild_cost_moves_with_building_costs():
    house = HomeRisk(built_up_sqft=1200, construction="standard", fixtures_value=0)
    assert rebuild_value(house, date(2026, 6, 1)) == 1200 * 2200  # Rs 26,40,000
    assert rebuild_value(house, date(2021, 6, 1)) == 2_120_000  # 26.4 lakh x 0.80
    assert cost_index(2027) == pytest.approx(1.05)


def test_underwriting_decisions_at_purchase():
    life = get_product("term-life")
    person = {"birth_date": "1994-05-01", "tobacco": False, "annual_income": 1_000_000, "occupation_class": 1}
    assert price(life, person, {"sum_assured": 10_000_000, "cover_to_age": 60}, ON).decision == "accept"
    too_much = price(life, person, {"sum_assured": 30_000_000, "cover_to_age": 60}, ON)
    assert too_much.decision == "refer"  # more than 25 times the income at 32
    assert {r.level for r in too_much.reasons} == {"refer", "inspect"}
    assert price(life, person | {"occupation_class": 4}, {"sum_assured": 5_000_000, "cover_to_age": 60},
                 ON).decision == "refer"
    long_trip = {"region": "asia", "trip_start": "2027-01-01", "trip_end": "2027-07-30", "adults": 1}
    assert price(get_product("travel-safe"), long_trip, {}, ON).decision == "decline"


def test_travel_sums_carry_their_units():
    trip = {"region": "schengen", "trip_start": "2027-01-01", "trip_end": "2027-01-14", "adults": 2, "children": 1,
            "trip_cost": 300_000}
    p = price(get_product("travel-safe"), trip, {"medical_usd": 100_000, "addons": ["cancellation"]}, ON)
    assert [(s.amount, s.unit) for s in p.sums] == [(100_000, "usd"), (14, "days"), (300_000, "inr")]
    # (1 child x 0.6 + 2 adults) x 14 days x Rs 60 = 2,184; x1.3 for USD 100,000 = 2,839; + 4% of Rs 3 lakh = 14,839
    assert p.net == 14_839 and p.total == 14_839 + round(14_839 * 0.18)


def test_form_errors_name_the_field_as_the_form_does():
    with pytest.raises(ValueError, match="Make and model"):
        price(get_product("car-secure"), {"purchase_date": "2026-01-01", "ex_showroom": 500_000, "engine_cc": 1197},
              {}, ON)
    with pytest.raises(ValueError, match="engine size"):
        price(get_product("car-secure"), {"make_model": "x", "purchase_date": "2026-01-01", "ex_showroom": 500_000},
              {}, ON)
