"""ClaimSaathi API. Run from the backend folder:  python -m uvicorn app.main:app --reload

A fictional insurer, Saathi Insurance: ten policies (home, renters, car, two-wheeler, term life, personal accident,
travel and three health plans), how each is priced, and how each changes when the customer's life changes.
"""

import logging
from datetime import date

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app import config, db
from app.alerts import build_alerts
from app.engine.adequacy import check_adequacy
from app.engine.changes import simulate_change
from app.engine.continuity import plan_continuity
from app.engine.customers import build_book, first_day, sample_policy, with_example
from app.engine.disclosure import check_disclosure
from app.engine.eligibility import check_eligibility
from app.engine.endorse import endorse
from app.engine.journey import build_journey
from app.engine.premium import issue_policy, quote
from app.engine.rulebook import build_rulebook
from app.engine.stories import home_renovation_story
from app.engine.updates import NotApproved, apply_update, assess, issue, renew_policy
from app.engine.updates import quote as product_quote
from app.models import (
    AdequacyInput,
    AdequacyResult,
    Alert,
    Book,
    BuyInput,
    BuyProductInput,
    BuyResult,
    ChangeInput,
    ChangeResult,
    ContinuityInput,
    ContinuityResult,
    CustomerPolicy,
    CustomerVersion,
    DisclosureInput,
    DisclosureResult,
    EligibilityFacts,
    EligibilityInput,
    EligibilityResult,
    EndorseInput,
    EndorsementRequest,
    EndorsementResult,
    EndorseSaved,
    IssuedPolicy,
    Journey,
    Plan,
    PolicyTerms,
    PolicyVersion,
    Pricing,
    Product,
    ProductQuoteInput,
    Quote,
    QuoteInput,
    RenewalResult,
    RenewInput,
    Rulebook,
    SampleInput,
    SavedPolicy,
    SavePolicyInput,
    Story,
    UpdateApplied,
    UpdateAssessment,
    UpdateRequest,
)
from app.products.catalogue import PREFIX, all_products, get_product, health_product
from app.rules import Rule, all_rules

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="ClaimSaathi", version="2.0.0",
              description="A fictional insurer's policies and how each one changes when the customer's life changes: "
                          "the impact on cover, the changes required, the premium adjustment and the endorsement.")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(ValueError)
async def value_error(_: Request, exc: ValueError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(LookupError)
async def not_found(_: Request, exc: LookupError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc.args[0]) if exc.args else "Not found."})


@app.exception_handler(NotApproved)
async def not_approved(_: Request, exc: NotApproved) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


# ---------------------------------------------------------------- info

@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "version": app.version}


@app.get("/api/rules", response_model=list[Rule])
def rules() -> list[Rule]:
    return all_rules()


@app.get("/api/alerts", response_model=list[Alert])
def alerts() -> list[Alert]:
    return build_alerts(db.list_policies(), db.list_customer_policies())


# ---------------------------------------------------------------- the insurer's products

@app.get("/api/products", response_model=list[Product])
def list_products() -> list[Product]:
    """All ten policies: seven priced by the product engine, three health plans priced by the health plan engine."""
    today = date.today()
    return [with_example(p, today) for p in all_products(db.list_plans())]


@app.get("/api/products/{product_id}", response_model=Product)
def get_one_product(product_id: str) -> Product:
    if product_id.startswith("health-"):
        return health_product(_plan(product_id.removeprefix("health-")))
    return with_example(get_product(product_id), date.today())


def _no_backdating(start: date) -> None:
    if start < date.today():
        raise ValueError("Cover cannot start in the past: choose today or a later date.")


@app.post("/api/products/{product_id}/quote", response_model=Pricing)
def product_quote_endpoint(product_id: str, body: ProductQuoteInput) -> Pricing:
    """The premium step by step, the cover it buys and the underwriting decision. Nothing is saved."""
    _no_backdating(body.start)
    return product_quote(get_product(product_id), body)


@app.post("/api/products/{product_id}/buy", response_model=IssuedPolicy)
def buy_product(product_id: str, body: BuyProductInput) -> IssuedPolicy:
    """Issue a policy: saved as version 1, with its schedule. Refused (409) if an underwriter must decide first."""
    product = get_product(product_id)
    _no_backdating(body.start)
    pricing = product_quote(product, body)  # checked before a number is taken
    policy_id, number = db.reserve_customer_policy(PREFIX[product.id], pricing.period_start.year)
    try:
        policy, version, pricing = issue(product, body, number, date.today())
        saved = db.save_customer_policy(policy.model_copy(update={"id": policy_id}), [version], 0)
    except Exception:
        db.delete_customer_policy(policy_id)
        raise
    return IssuedPolicy(policy=saved, pricing=pricing, document=version.document)


# ---------------------------------------------------------------- customers' policies and their updates

def _customer(policy_id: int) -> CustomerPolicy:
    policy = db.get_customer_policy(policy_id)
    if policy is None:
        raise HTTPException(404, "Policy not found.")
    return policy


def _last_effective(policy_id: int) -> date | None:
    versions = db.list_customer_versions(policy_id)
    return versions[-1].effective_from if versions else None


@app.get("/api/customer-policies", response_model=list[CustomerPolicy])
def list_customer_policies() -> list[CustomerPolicy]:
    return db.list_customer_policies()


@app.post("/api/customer-policies/sample", response_model=CustomerPolicy)
def create_sample(body: SampleInput) -> CustomerPolicy:
    """A sample customer with a few years of history: issued years ago and renewed every year by the engines."""
    product = get_product(body.product_id)
    today = date.today()
    policy_id, number = db.reserve_customer_policy(PREFIX[product.id], first_day(product.id, today).year)
    try:
        policy, versions = sample_policy(product.id, number, today)
        return db.save_customer_policy(policy.model_copy(update={"id": policy_id}), versions, 0)
    except Exception:
        db.delete_customer_policy(policy_id)
        raise


@app.get("/api/customer-policies/{policy_id}", response_model=CustomerPolicy)
def get_customer_policy(policy_id: int) -> CustomerPolicy:
    return _customer(policy_id)


@app.delete("/api/customer-policies/{policy_id}")
def delete_customer_policy(policy_id: int) -> dict:
    if not db.delete_customer_policy(policy_id):
        raise HTTPException(404, "Policy not found.")
    return {"deleted": policy_id}


@app.get("/api/customer-policies/{policy_id}/versions", response_model=list[CustomerVersion])
def customer_versions(policy_id: int) -> list[CustomerVersion]:
    _customer(policy_id)
    return db.list_customer_versions(policy_id)


@app.post("/api/customer-policies/{policy_id}/assess", response_model=UpdateAssessment)
def assess_update(policy_id: int, body: UpdateRequest) -> UpdateAssessment:
    """What a change in the customer's life does to the policy: impacts, required and recommended changes, the
    premium before and after, what is payable now, and an example claim with and without the update."""
    return assess(_customer(policy_id), body, _last_effective(policy_id))


@app.post("/api/customer-policies/{policy_id}/apply", response_model=UpdateApplied)
def apply_policy_update(policy_id: int, body: UpdateRequest) -> UpdateApplied:
    """Approve the change and issue the endorsement as a new version (409 if an underwriter must decide)."""
    policy = _customer(policy_id)
    new, version, assessment = apply_update(policy, body, _last_effective(policy_id))
    saved = db.save_customer_policy(new, [version], policy.version)
    return UpdateApplied(policy=saved, assessment=assessment, endorsement_number=version.number,
                         document=version.document)


@app.post("/api/customer-policies/{policy_id}/renew", response_model=RenewalResult)
def renew_customer_policy(policy_id: int, body: RenewInput) -> RenewalResult:
    """Renew for the next year (from 60 days before the end), or preview the renewal at any time."""
    policy = _customer(policy_id)
    new, version, result = renew_policy(policy, body.claimed, date.today(), body.preview)
    if version is None:
        return result
    saved = db.save_customer_policy(new, [version], policy.version)
    return result.model_copy(update={"policy": saved})


@app.get("/api/book", response_model=Book)
def book() -> Book:
    """The insurer's view: policies in force and premium by product, and the latest issues, changes and renewals."""
    plans = {p.id: p.name for p in db.list_plans()}
    return build_book(db.list_customer_policies(), db.all_customer_versions(), db.list_policies(), plans)


@app.get("/api/stories/home-renovation", response_model=Story)
def home_renovation() -> Story:
    """Five years of a home policy, then a renovation: worked out live by the engines."""
    return home_renovation_story(date.today())


# ---------------------------------------------------------------- health policies

@app.get("/api/policies", response_model=list[SavedPolicy])
def list_policies() -> list[SavedPolicy]:
    return db.list_policies()


@app.post("/api/policies", response_model=SavedPolicy)
def save_policy(body: SavePolicyInput) -> SavedPolicy:
    return db.create_policy(body.name, body.terms)


@app.get("/api/policies/{policy_id}", response_model=SavedPolicy)
def get_policy(policy_id: int) -> SavedPolicy:
    return _saved(policy_id)


@app.put("/api/policies/{policy_id}", response_model=SavedPolicy)
def update_policy(policy_id: int, body: SavePolicyInput) -> SavedPolicy:
    policy = db.update_policy(policy_id, body.name, body.terms)
    if not policy:
        raise HTTPException(404, "Policy not found.")
    return policy


@app.delete("/api/policies/{policy_id}")
def delete_policy(policy_id: int) -> dict:
    if not db.delete_policy(policy_id):
        raise HTTPException(404, "Policy not found.")
    return {"deleted": policy_id}


@app.post("/api/policy/rulebook", response_model=Rulebook)
def policy_rulebook(terms: PolicyTerms) -> Rulebook:
    """The policy explained rule by rule, with IRDAI checks."""
    return build_rulebook(terms)


@app.post("/api/policy/eligibility", response_model=EligibilityResult)
def policy_eligibility(body: EligibilityInput) -> EligibilityResult:
    """Can this claim be made? Every condition, and the payout if a bill estimate is given."""
    return check_eligibility(body)


@app.post("/api/policy/change", response_model=ChangeResult)
def policy_change(body: ChangeInput) -> ChangeResult:
    """What a change to the policy does to its terms, its waiting periods and an example claim."""
    return simulate_change(body)


@app.post("/api/policy/adequacy", response_model=AdequacyResult)
def policy_adequacy(body: AdequacyInput) -> AdequacyResult:
    """Is the cover still enough for today's room rents and treatment costs (underinsurance)?"""
    return check_adequacy(body)


def _plan_for(terms) -> Plan | None:
    return db.get_plan(terms.plan_id) if terms.plan_id else None


@app.post("/api/policy/endorse", response_model=EndorsementResult)
def policy_endorse(body: EndorseInput) -> EndorsementResult:
    """Reassess a requested change (preview): terms, underwriting, premium and the endorsement text."""
    return endorse(body.terms, body.request, _plan_for(body.terms))


# ---------------------------------------------------------------- health plans

def _plan(plan_id: str) -> Plan:
    plan = db.get_plan(plan_id)
    if plan is None:
        raise HTTPException(404, "Plan not found.")
    return plan


@app.get("/api/plans", response_model=list[Plan])
def list_plans() -> list[Plan]:
    return db.list_plans()


@app.get("/api/plans/{plan_id}", response_model=Plan)
def get_plan(plan_id: str) -> Plan:
    return _plan(plan_id)


@app.post("/api/plans", response_model=Plan)
def create_plan(plan: Plan) -> Plan:
    if db.get_plan(plan.id):
        raise HTTPException(409, f"A plan with id '{plan.id}' already exists.")
    return db.save_plan(plan)


@app.put("/api/plans/{plan_id}", response_model=Plan)
def update_plan(plan_id: str, plan: Plan) -> Plan:
    _plan(plan_id)
    if plan.id != plan_id:
        raise HTTPException(400, "The plan id cannot be changed.")
    return db.save_plan(plan)


@app.delete("/api/plans/{plan_id}")
def delete_plan(plan_id: str) -> dict:
    if not db.delete_plan(plan_id):
        raise HTTPException(404, "Plan not found.")
    return {"deleted": plan_id}


@app.post("/api/plans/reset", response_model=list[Plan])
def reset_plans() -> list[Plan]:
    """Put back the example plans (undoes the insurer's edits)."""
    return db.reset_plans()


@app.post("/api/plans/{plan_id}/quote", response_model=Quote)
def plan_quote(plan_id: str, body: QuoteInput) -> Quote:
    return quote(_plan(plan_id), body)


@app.post("/api/plans/{plan_id}/buy", response_model=BuyResult)
def plan_buy(plan_id: str, body: BuyInput) -> BuyResult:
    """Issue a policy from a plan: saved with version 1 (the policy schedule)."""
    plan = _plan(plan_id)
    terms, q, doc = issue_policy(plan, body)
    terms.policy_name = body.policy_name or plan.name
    saved = db.create_policy(body.policy_name or plan.name, terms)
    db.add_version(saved.id, body.on, "issued", terms, q.total_premium, doc)
    return BuyResult(policy=saved, quote=q, document=doc)


@app.get("/api/plans/{plan_id}/journey", response_model=Journey)
def plan_journey(plan_id: str) -> Journey:
    """A worked story through a policy's life on this plan, computed by the engines."""
    return build_journey(_plan(plan_id))


# ---------------------------------------------------------------- health policy versions and endorsements

def _saved(policy_id: int) -> SavedPolicy:
    policy = db.get_policy(policy_id)
    if policy is None:
        raise HTTPException(404, "Policy not found.")
    return policy


@app.get("/api/policies/{policy_id}/versions", response_model=list[PolicyVersion])
def policy_versions(policy_id: int) -> list[PolicyVersion]:
    _saved(policy_id)
    return db.list_versions(policy_id)


@app.post("/api/policies/{policy_id}/endorse", response_model=EndorseSaved)
def policy_endorse_saved(policy_id: int, body: EndorsementRequest) -> EndorseSaved:
    """Approve and issue an endorsement: the new version is saved and the old one kept."""
    policy = _saved(policy_id)
    versions = db.list_versions(policy_id)
    if versions and body.on < versions[-1].effective_from:
        raise ValueError(f"The current version of this policy takes effect on "
                         f"{versions[-1].effective_from.strftime('%d %b %Y')}. A change must take effect on or after it.")
    number = f"END-{policy_id:04d}-{(len(versions) or 1) + 1:02d}"
    result = endorse(policy.terms, body, _plan_for(policy.terms), number=number)
    if not result.approved:
        raise HTTPException(409, result.summary)
    if not versions:
        t = policy.terms
        start = t.period_start or t.first_inception_date or date.fromisoformat(policy.created_at[:10])
        db.add_version(policy_id, min(start, body.on), "saved", t, t.annual_premium, "Policy as saved before endorsements.")
    version = db.add_version(policy_id, body.on, "endorsement", result.new_terms, result.new_premium, result.document)
    saved = db.update_policy(policy_id, policy.name, result.new_terms)
    return EndorseSaved(policy=saved, endorsement=result, version=version.version)


@app.post("/api/policies/{policy_id}/eligibility", response_model=EligibilityResult)
def policy_eligibility_saved(policy_id: int, body: EligibilityFacts) -> EligibilityResult:
    """Can I claim? Judged on the version of the policy in force on the admission date."""
    policy = _saved(policy_id)
    version = db.version_on(policy_id, body.admission_date)
    versions = db.list_versions(policy_id)
    terms = version.terms if version else policy.terms
    result = check_eligibility(EligibilityInput(terms=terms, **body.model_dump()))
    if version and len(versions) > 1:
        result.version_note = (f"Judged on version {version.version} of the policy, in force from "
                               f"{version.effective_from.strftime('%d %b %Y')}"
                               + (" (before a later endorsement)." if version.version < versions[-1].version else "."))
    return result


# ---------------------------------------------------------------- health: disclosure and cover continuity

@app.post("/api/disclosure", response_model=DisclosureResult)
def disclosure(body: DisclosureInput) -> DisclosureResult:
    """What to declare on a proposal form, the plan's likely decision, and the moratorium date."""
    return check_disclosure(body, _plan(body.plan_id) if body.plan_id else None)


@app.post("/api/continuity", response_model=ContinuityResult)
def continuity(body: ContinuityInput) -> ContinuityResult:
    """Ways to stay covered when employer cover ends or when porting, with the gaps each leaves."""
    if body.cover_since and body.cover_since > body.cover_ends:
        raise ValueError("The cover start date is after its end date.")
    return plan_continuity(body, _plan(body.plan_id))


# ---------------------------------------------------------------- frontend (after `npm run build`)

if config.FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=config.FRONTEND_DIST, html=True), name="frontend")
