"""Disclosure check and cover continuity (health), alerts, and the features the app no longer has."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.alerts import build_alerts
from app.engine.continuity import plan_continuity
from app.engine.customers import sample_policy
from app.engine.disclosure import check_disclosure, medicine_condition
from app.main import app
from app.models import ContinuityInput, DisclosureInput, Member, MemberCondition, SavedPolicy
from app.products.plans import default_plans
from app.rules import all_rules, rule_for
from tests.factories import policy

TODAY = date(2026, 11, 3)
PLANS = {p.id: p for p in default_plans()}


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


# ---------------------------------------------------------------- disclosure check

def person(name="Ravi", birth=date(1975, 5, 10), facts=(), relation="self"):
    return {"name": name, "relation": relation, "birth_date": birth, "facts": list(facts)}


def test_medicines_point_to_illnesses():
    assert medicine_condition("Tab. Metformin 500 mg") == "diabetes"
    assert medicine_condition("Telmisartan 40") == "hypertension"
    assert medicine_condition("Vitamin D") is None


def test_disclosure_advice_lookback_and_record():
    inp = DisclosureInput(start_date=date(2026, 12, 15), plan_id="essential-care", people=[
        person(facts=[{"kind": "medicine", "name": "Metformin", "since": date(2023, 6, 1)},
                      {"kind": "condition", "name": "jaundice", "since": date(2018, 2, 1), "ongoing": False},
                      {"kind": "condition", "name": "heart attack", "since": date(2015, 1, 1), "ongoing": False},
                      {"kind": "habit", "name": "smoking"}]),
        person("Meera", date(1980, 1, 1), relation="spouse")])
    r = check_disclosure(inp, PLANS["essential-care"], today=TODAY)
    assert r.lookback_months == 36 and r.lookback_from == date(2023, 12, 15)
    adv = {a.name: a for a in r.advice}
    assert adv["Metformin"].declare == "must" and adv["Metformin"].condition == "diabetes" and adv["Metformin"].pre_existing
    assert adv["jaundice"].declare == "should" and adv["jaundice"].pre_existing is False
    assert adv["heart attack"].declare == "must" and adv["heart attack"].pre_existing is False  # forms ask "ever"
    assert adv["smoking"].declare == "must"
    assert any("no illness like diabetes" in w.text for w in r.warnings)
    assert any("Nothing listed for Meera" in w.text for w in r.warnings)
    ravi = r.decisions[0]
    # Diabetes is underwritten even though only the medicine was listed; the old heart attack is reviewed.
    assert ravi.loading_percent == 15 and ravi.decision in ("load", "refer")
    assert r.ped_covered_from == date(2029, 12, 15) and r.moratorium_from == date(2031, 12, 15)
    assert "MUST DECLARE" in r.record and r.record.endswith(r.record_hash) and len(r.record_hash) == 64
    # Same facts, same fingerprint.
    assert check_disclosure(inp, PLANS["essential-care"], today=TODAY).record_hash == r.record_hash


def test_disclosure_lookback_was_48_months_before_april_2024():
    assert rule_for("ped_definition", date(2024, 3, 31)).months == 48
    r = check_disclosure(DisclosureInput(start_date=date(2024, 3, 1), people=[
        person(facts=[{"kind": "condition", "name": "asthma", "since": date(2020, 6, 1), "ongoing": False}])]), today=TODAY)
    assert r.lookback_months == 48 and r.advice[0].pre_existing is True


def test_porting_carries_the_moratorium_and_declines_are_flagged():
    r = check_disclosure(DisclosureInput(start_date=date(2027, 3, 1), via="port", continuous_since=date(2021, 3, 1),
                                         plan_id="essential-care", people=[
                                             person(facts=[{"kind": "condition", "name": "cancer", "since": date(2025, 1, 1)}])]),
                         PLANS["essential-care"], today=TODAY)
    assert r.moratorium_from == date(2026, 3, 1) and r.ped_covered_from == date(2024, 3, 1)
    assert any("PORT-01" in w.rule_ids or "Porting" in c for w in r.warnings for c in r.checklist)
    assert r.decisions[0].decision == "decline" and any("would not accept" in w.text for w in r.warnings)


def test_disclosure_api(client):
    body = {"start_date": "2026-12-15", "plan_id": "essential-care",
            "people": [{"name": "Ravi", "birth_date": "1975-05-10", "facts": [{"kind": "condition", "name": "diabetes"}]}]}
    r = client.post("/api/disclosure", json=body)
    assert r.status_code == 200 and r.json()["advice"][0]["declare"] == "must"
    assert client.post("/api/disclosure", json=body | {"plan_id": "nope"}).status_code == 404
    assert client.post("/api/disclosure", json=body | {"people": []}).status_code == 422


# ---------------------------------------------------------------- cover continuity

def family():
    return [Member(name="Ravi", birth_date=date(1975, 5, 10), conditions=[
        MemberCondition(name="diabetes", since=date(2023, 6, 1)), MemberCondition(name="hypertension", since=date(2017, 1, 1))]),
        Member(name="Meera", relation="spouse", birth_date=date(1978, 8, 1))]


def test_leaving_a_job_compares_convert_buy_now_and_buy_after():
    r = plan_continuity(ContinuityInput(event="leaving_job", on=date(2026, 12, 7), cover_ends=date(2027, 3, 31),
                                        cover_since=date(2019, 7, 1), cover_sum_insured=500_000, people=family(),
                                        plan_id="essential-care", sum_insured=500_000), PLANS["essential-care"])
    assert r.days_left == 114 and r.best == "convert"
    opts = {o.key: o for o in r.options}
    assert set(opts) == {"convert", "buy_now", "buy_after"}
    assert not opts["convert"].uncovered and opts["convert"].decision == "refer" and opts["convert"].premium is None
    # Diabetes began during the group cover, so the conversion treats it as already covered.
    assert any("diabetes" in w.label and "not pre-existing" in w.label for w in opts["convert"].waits)
    diabetes_now = next(w for w in opts["buy_now"].waits if "diabetes" in w.label)
    diabetes_after = next(w for w in opts["buy_after"].waits if "diabetes" in w.label)
    assert diabetes_now.covered_from == date(2029, 12, 7) and diabetes_after.covered_from == date(2030, 4, 1)
    assert diabetes_now.gap and diabetes_after.gap
    assert opts["buy_now"].premium == opts["buy_after"].premium and opts["buy_now"].premium > 0
    assert len(opts["buy_after"].uncovered) > len(opts["buy_now"].uncovered) - 1


def test_porting_keeps_credit_up_to_the_old_cover():
    r = plan_continuity(ContinuityInput(event="porting", on=date(2026, 12, 7), cover_ends=date(2027, 2, 28),
                                        cover_since=date(2021, 3, 1), cover_sum_insured=300_000,
                                        people=[family()[0]], plan_id="family-shield", sum_insured=1_000_000),
                        PLANS["family-shield"])
    port = next(o for o in r.options if o.key == "port")
    assert r.best == "port" and not port.uncovered
    extra = next(w for w in port.waits if "above Rs 3,00,000" in w.label)
    assert not extra.gap  # the credited Rs 3 lakh still covers in the meantime
    fresh = next(o for o in r.options if o.key == "buy_after")
    assert fresh.uncovered


def test_family_facts_follow_the_disclosure_rules(client):
    # The same family as the Protect page example: Metformin read as diabetes; jaundice cleared in 2018 is not
    # pre-existing (outside the look-back and no longer present), so it gets no waiting period.
    fam = [
        {"name": "Ravi", "relation": "self", "birth_date": "1975-05-10", "facts": [
            {"kind": "medicine", "name": "Metformin 500", "since": "2023-06-01", "ongoing": True},
            {"kind": "condition", "name": "hypertension", "since": "2017-01-01", "ongoing": True},
            {"kind": "habit", "name": "smoking, 5 a day", "since": None, "ongoing": True}]},
        {"name": "Meera", "relation": "spouse", "birth_date": "1978-08-01", "facts": [
            {"kind": "condition", "name": "jaundice", "since": "2018-02-01", "ongoing": False}]},
    ]
    body = {"event": "leaving_job", "on": "2026-12-07", "cover_ends": "2027-03-31", "cover_since": "2019-07-01",
            "cover_sum_insured": 500000, "family": fam, "plan_id": "essential-care", "sum_insured": 500000}
    r = client.post("/api/continuity", json=body)
    assert r.status_code == 200, r.text
    labels = [w["label"] for o in r.json()["options"] for w in o["waits"]]
    assert any(label.startswith("Ravi: diabetes") for label in labels)
    assert any(label.startswith("Ravi: hypertension") for label in labels)
    assert not any("jaundice" in label or "smoking" in label or "Metformin" in label for label in labels)
    # The disclosure check agrees on what is pre-existing.
    d = client.post("/api/disclosure", json={"people": fam, "start_date": "2027-04-01"}).json()
    pre = {a["name"] for a in d["advice"] if a["pre_existing"]}
    assert "jaundice" not in pre and "hypertension" in pre
    assert client.post("/api/continuity", json=body | {"family": []}).status_code == 422


def test_retiring_senior_gets_notes(client):
    body = {"event": "retiring", "on": "2026-12-07", "cover_ends": "2026-11-30", "plan_id": "senior-secure",
            "sum_insured": 500000, "people": [{"name": "Asha", "birth_date": "1964-01-01"}]}
    r = client.post("/api/continuity", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["days_left"] < 0 and "ended" in out["headline"]
    assert {o["key"] for o in out["options"]} == {"convert", "buy_after"}  # too late to buy before it ends
    assert any("retiree" in n["text"] for n in out["notes"]) and any("10%" in n["text"] for n in out["notes"])
    assert client.post("/api/continuity", json=body | {"plan_id": "nope"}).status_code == 404
    bad = client.post("/api/continuity", json=body | {"cover_since": "2027-01-01"})
    assert bad.status_code == 400


# ---------------------------------------------------------------- removed features and rules

def test_removed_features_are_gone(client):
    for path in ("/api/vault", "/api/death-claim", "/api/scam-check", "/api/bills/parse-text", "/api/settlement/audit",
                 "/api/complaints", "/api/post-hosp", "/api/policies/extract", "/api/estimate", "/api/analyze"):
        assert client.post(path, json={}).status_code in (404, 405), path
    ids = {r.id for r in all_rules()}
    assert not ids & {"LIFE-45", "DEATH-TAT", "SPURIOUS-01", "NOMINEE-01"}
    assert {"PED-DEF-36", "PED-DEF-48", "GROUP-MIGRATE", "REASONS-01", "RC-DEF"} <= ids
    assert {"GST-LIFE", "MOTOR-NCB", "MOTOR-IDV", "MOTOR-TP"} <= ids


# ---------------------------------------------------------------- alerts

def test_alerts_for_renewals_and_open_conditions():
    health = SavedPolicy(id=1, name="Health", created_at="", updated_at="",
                         terms=policy(period_start=date(2025, 12, 1), period_end=date(2026, 11, 30)))
    home, _ = sample_policy("home-shield", "HS-1", date(2026, 12, 8))
    home = home.model_copy(update={"conditions": ["Survey within 30 days."]})
    out = build_alerts([health], [home], today=home.period_end - timedelta(days=10))
    titles = [a.title for a in out]
    assert "Health: renewal" in titles
    assert "Home Shield HS-1: renewal due" in titles
    assert "Home Shield HS-1: open condition" in titles
    assert all(a.tab == "policies" for a in out)
    assert [a.level for a in out] == sorted((a.level for a in out), key=["bad", "warn", "info", "good"].index)
    ended = build_alerts([], [home], today=home.period_end + timedelta(days=1))
    assert ended[0].level == "bad" and "ended" in ended[0].title
    cancelled = home.model_copy(update={"status": "cancelled"})
    assert build_alerts([], [cancelled], today=home.period_end) == []
