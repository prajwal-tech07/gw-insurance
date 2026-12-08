"""Sample customers with a few years of history, and the insurer's book of business.

A sample is made by the real engines: the policy is issued on its first day and renewed every year up to today,
so its versions, premiums and documents are exactly what the app would have produced over those years.
"""

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta

from app.engine.updates import issue, renew_policy
from app.models import Book, BookEvent, BookLine, BuyProductInput, CustomerPolicy, CustomerVersion, Product, SavedPolicy
from app.products.catalogue import get_product


@dataclass
class Sample:
    holder: str
    years: int  # with the insurer; 0 = bought today
    risk: Callable[[date, date], dict]  # (first day of cover, today) -> details on the proposal form
    cover: dict = field(default_factory=dict)


def _born(inception: date, age: int) -> str:
    """A birth date that makes the customer `age` on the first day of cover."""
    return (inception.replace(year=inception.year - age) - timedelta(days=200)).isoformat()


SAMPLES: dict[str, Sample] = {
    "home-shield": Sample("Anita Rao", 5, lambda first, today: {
        "city": "Nagpur", "built_up_sqft": 1200, "construction": "standard", "year_built": first.year - 6,
        "hazard_zone": "low", "occupancy": "self", "contents_value": 500_000}),
    "renters-shield": Sample("Kabir Shah", 1, lambda first, today: {
        "city": "Pune", "hazard_zone": "low", "contents_value": 300_000}, {"addons": ["tenant_liability"]}),
    "car-secure": Sample("Vikram Singh", 3, lambda first, today: {
        "make_model": "Maruti Baleno 1.2", "registration": "MH 31 ZZ 0001", "fuel": "petrol", "engine_cc": 1197,
        "purchase_date": first.isoformat(), "ex_showroom": 750_000, "city_zone": "B", "ncb_percent": 0},
        {"addons": ["zero_dep", "rsa"]}),
    "bike-secure": Sample("Priya Nair", 2, lambda first, today: {
        "make_model": "Honda Activa 125", "registration": "KA 19 ZZ 0002", "fuel": "petrol", "engine_cc": 124,
        "purchase_date": first.isoformat(), "ex_showroom": 90_000, "city_zone": "B"}),
    "term-life": Sample("Arjun Mehta", 4, lambda first, today: {
        "birth_date": _born(first, 29), "tobacco": True, "annual_income": 1_200_000, "occupation_class": 1,
        "marital": "single", "nominee": "Sunita Mehta (mother)"}, {"sum_assured": 10_000_000, "cover_to_age": 65}),
    "accident-guard": Sample("Suresh Patil", 2, lambda first, today: {
        "birth_date": _born(first, 37), "occupation_class": 1, "annual_income": 800_000},
        {"sum_insured": 5_000_000, "addons": ["ttd"]}),
    "travel-safe": Sample("Meera Iyer", 0, lambda first, today: {
        "region": "schengen", "trip_start": (today + timedelta(days=20)).isoformat(),
        "trip_end": (today + timedelta(days=33)).isoformat(), "adults": 2, "children": 1, "trip_cost": 300_000},
        {"medical_usd": 100_000, "addons": ["cancellation"]}),
}


def with_example(product: Product, today: date) -> Product:
    """The product with its sample customer's proposal, as if bought today, for the demo's buy form."""
    sample = SAMPLES.get(product.id)
    if sample is None:
        return product
    return product.model_copy(update={"example_holder": sample.holder, "example_risk": sample.risk(today, today),
                                      "example_cover": copy.deepcopy(sample.cover)})


def first_day(product_id: str, today: date) -> date:
    years = SAMPLES[product_id].years
    return today if years == 0 else date(today.year - years, today.month, 1)


def sample_policy(product_id: str, number: str, today: date) -> tuple[CustomerPolicy, list[CustomerVersion]]:
    """A sample customer's policy as it stands today, with every version since it was bought."""
    product = get_product(product_id)
    sample = SAMPLES.get(product_id)
    if sample is None:
        raise ValueError(f"There is no sample customer for {product.name}.")
    start = first_day(product_id, today)
    inp = BuyProductInput(holder=sample.holder, start=start, risk=sample.risk(start, today), cover=sample.cover)
    policy, version, _ = issue(product, inp, number, start)
    versions = [version]
    while policy.period_end < today:
        policy, version, _ = renew_policy(policy, claimed=False, today=policy.period_end)
        versions.append(version)
    return policy, versions


def build_book(policies: list[CustomerPolicy], versions: list[tuple[int, CustomerVersion]],
               health: list[SavedPolicy], plan_names: dict[str, str]) -> Book:
    """What the insurer has sold and changed: policies in force and premium by product, and the latest events."""
    lines: dict[str, BookLine] = {}
    for p in policies:
        if p.status != "in_force":
            continue
        line = lines.setdefault(p.product_id, BookLine(product_id=p.product_id, product_name=p.product_name,
                                                       line=p.line, policies=0, premium=0))
        line.policies += 1
        line.premium += p.premium
    for h in health:
        if not h.terms.plan_id:
            continue
        key = f"health-{h.terms.plan_id}"
        line = lines.setdefault(key, BookLine(product_id=key, product_name=plan_names.get(h.terms.plan_id,
                                                                                         h.terms.plan_id),
                                              line="health", policies=0, premium=0))
        line.policies += 1
        line.premium += h.terms.annual_premium or 0
    by_id = {p.id: p for p in policies}
    latest = sorted((pv for pv in versions if pv[0] in by_id),
                    key=lambda pv: (pv[1].effective_from, pv[1].created_at, pv[1].version), reverse=True)[:12]
    recent = [BookEvent(number=v.number, holder=by_id[pid].holder, product_name=by_id[pid].product_name, kind=v.kind,
                        title=v.title, effective=v.effective_from, charged=v.charged) for pid, v in latest]
    ordered = sorted(lines.values(), key=lambda line: -line.premium)
    return Book(policies=sum(line.policies for line in ordered), premium=round(sum(line.premium for line in ordered)),
                changes=sum(1 for _, v in versions if v.kind == "endorsement"), lines=ordered, recent=recent)
