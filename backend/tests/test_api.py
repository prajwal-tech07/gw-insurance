"""The API end to end: buying a policy, changing it when life changes, renewing it, and the insurer's book."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import db
from app.engine.updates import issue
from app.main import app
from app.models import BuyProductInput
from app.products.catalogue import get_product
from tests.factories import policy

TODAY = date.today()


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def home_proposal(**overrides):
    body = {"holder": "Test Holder", "start": str(TODAY),
            "risk": {"city": "Nagpur", "built_up_sqft": 1000, "construction": "standard", "year_built": 2015,
                     "hazard_zone": "low", "contents_value": 300_000},
            "cover": {"addons": ["inflation"]}}
    body.update(overrides)
    return body


def test_health_rules_and_alerts(client):
    assert client.get("/api/health").json() == {"status": "ok", "version": "2.0.0"}
    ids = {r["id"] for r in client.get("/api/rules").json()}
    assert {"GST-LIFE", "MOTOR-NCB", "MOTOR-IDV", "MOTOR-TP", "PED-DEF-36"} <= ids
    assert isinstance(client.get("/api/alerts").json(), list)


def test_products(client):
    products = client.get("/api/products").json()
    assert len(products) == 10
    assert [p["id"] for p in products][:7] == ["home-shield", "renters-shield", "car-secure", "bike-secure",
                                               "term-life", "accident-guard", "travel-safe"]
    home = client.get("/api/products/home-shield").json()
    assert any(e["key"] == "renovation" for e in home["events"])
    health = next(p for p in products if p["line"] == "health")
    assert client.get(f"/api/products/{health['id']}").json()["plan_id"] == health["plan_id"]
    assert client.get("/api/products/pet-insurance").status_code == 404


def test_quote_shows_every_step_and_refuses_backdating(client):
    q = client.post("/api/products/home-shield/quote", json=home_proposal())
    assert q.status_code == 200, q.text
    body = q.json()
    assert body["decision"] == "accept" and body["steps"][-1]["amount"] == body["total"]
    yesterday = str(TODAY - timedelta(days=1))
    assert client.post("/api/products/home-shield/quote", json=home_proposal(start=yesterday)).status_code == 400
    bad = client.post("/api/products/car-secure/quote", json={"start": str(TODAY), "risk": {"engine_cc": 1197}})
    assert bad.status_code == 400 and "Make and model" in bad.json()["detail"]


def test_buy_issues_version_one_with_a_schedule(client):
    r = client.post("/api/products/home-shield/buy", json=home_proposal())
    assert r.status_code == 200, r.text
    issued = r.json()
    p = issued["policy"]
    assert p["number"] == f"HS-{TODAY.year}-{p['id']:06d}" and p["version"] == 1
    assert "POLICY SCHEDULE" in issued["document"] and p["number"] in issued["document"]
    versions = client.get(f"/api/customer-policies/{p['id']}/versions").json()
    assert [(v["version"], v["kind"]) for v in versions] == [(1, "issued")]
    assert client.post("/api/products/home-shield/buy", json=home_proposal(holder="")).status_code == 422


def test_a_proposal_an_underwriter_must_see_is_not_issued(client):
    before = len(client.get("/api/customer-policies").json())
    proposal = {"holder": "Big Cover", "start": str(TODAY),
                "risk": {"birth_date": "1994-05-01", "annual_income": 1_000_000, "occupation_class": 1},
                "cover": {"sum_assured": 50_000_000, "cover_to_age": 60}}
    r = client.post("/api/products/term-life/buy", json=proposal)
    assert r.status_code == 409 and "underwriter" in r.json()["detail"]
    assert len(client.get("/api/customer-policies").json()) == before
    with db.connect() as conn:  # no half-made policy is left behind
        assert conn.execute("SELECT COUNT(*) FROM customer_policies WHERE data_json = ?", (db.EMPTY,)).fetchone()[0] == 0


def test_update_a_sample_home_after_a_renovation(client):
    created = client.post("/api/customer-policies/sample", json={"product_id": "home-shield"})
    assert created.status_code == 200, created.text
    home = created.json()
    assert home["holder"] == "Anita Rao" and home["version"] == 6  # issued 5 years ago, renewed 5 times
    example = next(e for e in get_product("home-shield").events if e.key == "renovation").example
    req = {"event": "renovation", "on": str(TODAY), "inputs": example}

    a = client.post(f"/api/customer-policies/{home['id']}/assess", json=req).json()
    assert a["decision"] == "inspect" and a["after"]["total"] > a["before"]["total"] and a["payable_now"] > 0
    assert a["claim_example"]["with_update"] > a["claim_example"]["without_update"]
    assert client.get(f"/api/customer-policies/{home['id']}").json()["version"] == 6  # assessing saves nothing

    applied = client.post(f"/api/customer-policies/{home['id']}/apply", json=req)
    assert applied.status_code == 200, applied.text
    out = applied.json()
    assert out["endorsement_number"] == f"{home['number']}-E07"
    assert out["policy"]["version"] == 7 and out["policy"]["cover"]["building_si"] == a["new_cover"]["building_si"]
    assert out["policy"]["conditions"] == a["conditions"]
    assert "ENDORSEMENT" in out["document"]
    kinds = [v["kind"] for v in client.get(f"/api/customer-policies/{home['id']}/versions").json()]
    assert kinds == ["issued"] + ["renewal"] * 5 + ["endorsement"]

    earlier = {"event": "vacancy", "on": str(TODAY - timedelta(days=1)), "inputs": {"vacant_days": 40}}
    if TODAY - timedelta(days=1) >= date.fromisoformat(home["period_start"]):
        r = client.post(f"/api/customer-policies/{home['id']}/assess", json=earlier)
        assert r.status_code == 400 and "last change" in r.json()["detail"]


def test_a_declined_change_is_not_applied(client):
    car = client.post("/api/customer-policies/sample", json={"product_id": "car-secure"}).json()
    r = client.post(f"/api/customer-policies/{car['id']}/apply", json={"event": "commercial_use", "on": str(TODAY)})
    assert r.status_code == 409 and "commercial" in r.json()["detail"]
    assert client.get(f"/api/customer-policies/{car['id']}").json()["version"] == car["version"]
    unknown = client.post(f"/api/customer-policies/{car['id']}/assess", json={"event": "nope", "on": str(TODAY)})
    assert unknown.status_code == 400


def test_renewal_preview_any_time_and_renewal_in_the_window(client):
    life = client.post("/api/customer-policies/sample", json={"product_id": "term-life"}).json()
    early = client.post(f"/api/customer-policies/{life['id']}/renew", json={})
    assert early.status_code == 400 and "Renewal opens" in early.json()["detail"]
    preview = client.post(f"/api/customer-policies/{life['id']}/renew", json={"preview": True})
    assert preview.status_code == 200 and preview.json()["policy"]["version"] == life["version"] + 1
    assert client.get(f"/api/customer-policies/{life['id']}").json()["version"] == life["version"]  # not saved

    # a policy that ends within 60 days: issued by the engine 11 months ago and stored as the API would store it
    start = TODAY - timedelta(days=330)
    policy_id, number = db.reserve_customer_policy("HS", start.year)
    body = home_proposal(start=str(start))
    pol, version, _ = issue(get_product("home-shield"), BuyProductInput(**body), number, start)
    db.save_customer_policy(pol.model_copy(update={"id": policy_id}), [version], 0)
    renewed = client.post(f"/api/customer-policies/{policy_id}/renew", json={"claimed": False})
    assert renewed.status_code == 200, renewed.text
    new = renewed.json()["policy"]
    assert new["version"] == 2 and new["claim_free_years"] == 1
    assert date.fromisoformat(new["period_start"]) == date.fromisoformat(pol.period_end.isoformat()) + timedelta(days=1)
    numbers = [v["number"] for v in client.get(f"/api/customer-policies/{policy_id}/versions").json()]
    assert numbers == [number, f"{number}-R{new['period_start'][:4]}"]


def test_travel_cancellation_and_delete(client):
    trip = client.post("/api/customer-policies/sample", json={"product_id": "travel-safe"}).json()
    r = client.post(f"/api/customer-policies/{trip['id']}/apply", json={"event": "cancel_trip", "on": str(TODAY)})
    assert r.status_code == 200 and r.json()["policy"]["status"] == "cancelled"
    assert r.json()["assessment"]["payable_now"] == -(trip["premium"] - 250)
    assert client.post(f"/api/customer-policies/{trip['id']}/renew", json={"preview": True}).status_code == 400
    assert client.delete(f"/api/customer-policies/{trip['id']}").status_code == 200
    assert client.get(f"/api/customer-policies/{trip['id']}").status_code == 404
    assert client.get(f"/api/customer-policies/{trip['id']}/versions").status_code == 404
    assert client.delete(f"/api/customer-policies/{trip['id']}").status_code == 404


def test_book_and_story(client):
    client.post("/api/customer-policies/sample", json={"product_id": "bike-secure"})
    book = client.get("/api/book").json()
    in_force = [p for p in client.get("/api/customer-policies").json() if p["status"] == "in_force"]
    assert book["policies"] == len(in_force)
    assert book["premium"] == pytest.approx(sum(p["premium"] for p in in_force))
    assert book["changes"] >= 1 and book["recent"]
    story = client.get("/api/stories/home-renovation").json()
    assert story["steps"][0]["title"] == "Anita buys Home Shield" and len(story["lessons"]) == 5


def test_a_stale_change_is_refused():
    car_id, number = db.reserve_customer_policy("CS", TODAY.year)
    proposal = BuyProductInput(holder="X", start=TODAY, risk={
        "make_model": "Test", "fuel": "petrol", "engine_cc": 1197, "purchase_date": str(TODAY),
        "ex_showroom": 600_000})
    pol, version, _ = issue(get_product("car-secure"), proposal, number, TODAY)
    saved = db.save_customer_policy(pol.model_copy(update={"id": car_id}), [version], 0)
    changed = saved.model_copy(update={"version": 2})
    with pytest.raises(ValueError, match="changed meanwhile"):
        db.save_customer_policy(changed, [], expected_version=5)
    assert db.get_customer_policy(car_id).version == 1


def test_health_policy_crud_and_unreadable_rows(client):
    terms = policy().model_dump(mode="json")
    created = client.post("/api/policies", json={"name": "Family health", "terms": terms}).json()
    pid = created["id"]
    updated = client.put(f"/api/policies/{pid}", json={"name": "Renamed", "terms": terms | {"copay_percent": 20}})
    assert updated.json()["name"] == "Renamed" and updated.json()["terms"]["copay_percent"] == 20
    assert client.get("/api/policies/99999").status_code == 404
    minimal = client.post("/api/policies", json={"name": "Old", "terms": {"sum_insured": 200000}}).json()
    assert minimal["terms"]["premium_mode"] == "yearly"  # rows saved by older versions still load
    with db.connect() as conn:
        conn.execute("INSERT INTO policies (name, terms_json, created_at, updated_at) VALUES (?, ?, ?, ?)",
                     ("Broken", '{"sum_insured": "not a number"}', "2026-01-01", "2026-01-01"))
        conn.execute("INSERT INTO customer_policies (version, data_json, created_at, updated_at) VALUES (1, ?, ?, ?)",
                     ('{"product_id": 5}', "2026-01-01", "2026-01-01"))
    names = [p["name"] for p in client.get("/api/policies").json()]
    assert "Renamed" in names and "Broken" not in names
    assert client.get("/api/customer-policies").status_code == 200
    assert client.get("/api/book").status_code == 200
    for p in (pid, minimal["id"]):
        assert client.delete(f"/api/policies/{p}").status_code == 200
    assert client.delete(f"/api/policies/{pid}").status_code == 404
