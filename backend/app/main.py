"""ClaimSaathi API. Run from the backend folder:  python -m uvicorn app.main:app --reload"""

import json
import logging
from datetime import date

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app import config, db, samples
from app.alerts import build_alerts
from app.analyzer.rejection import analyze
from app.analyzer.settlement import audit_settlement, parse_settlement
from app.complaints.drafter import draft
from app.complaints.tracker import timeline
from app.engine.bill_checks import overcharges
from app.engine.calculator import calculate_claim
from app.engine.adequacy import check_adequacy
from app.engine.changes import simulate_change
from app.engine.continuity import plan_continuity
from app.engine.disclosure import check_disclosure
from app.engine.endorse import endorse
from app.engine.journey import build_journey
from app.engine.premium import issue_policy, quote
from app.engine.classifier import classify_items
from app.engine.eligibility import check_eligibility
from app.engine.estimator import estimate
from app.engine.optimizer import optimize
from app.engine.post_hosp import track
from app.engine.renewal import renewal_events, renewal_status
from app.engine.rulebook import build_rulebook
from app.engine.waiting import check_waiting
from app.extraction.benefits import catalogue
from app.extraction.bills import BillLines, parse_bill_file, parse_bill_text
from app.extraction.documents import file_text, ocr_available
from app.extraction.parsing import inr
from app.extraction.service import extract_policy
from app.ics import calendar
from app.models import (
    ContinuityInput,
    ContinuityResult,
    DisclosureInput,
    DisclosureResult,
    ParsedSettlement,
    SettlementAudit,
    SettlementAuditInput,
    AdequacyInput,
    AdequacyResult,
    BuyInput,
    BuyResult,
    EligibilityFacts,
    EndorseInput,
    EndorsementRequest,
    EndorsementResult,
    EndorseSaved,
    Journey,
    Plan,
    PolicyVersion,
    Quote,
    QuoteInput,
    Alert,
    ChangeInput,
    ChangeResult,
    EligibilityInput,
    EligibilityResult,
    PolicyTerms,
    Rulebook,
    AnalysisResult,
    BenefitInfo,
    AnalyzeInput,
    CalculateInput,
    Case,
    ClaimResult,
    ClassifiedItem,
    ClassifyInput,
    Complaint,
    ComplaintData,
    DraftInput,
    DraftResult,
    EstimateInput,
    EstimateResult,
    ExtractionResult,
    LetterText,
    OptimizeInput,
    OptimizeResult,
    ParsedBill,
    PostHospData,
    PostHospTracker,
    PrecedentSearchResult,
    RenewalInput,
    RenewalStatus,
    SavedPolicy,
    SavePolicyInput,
    TextInput,
    WaitingInput,
    WaitingStatus,
)
from app.precedents.store import all_cases, search
from app.rules import Rule, all_rules

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="ClaimSaathi", version="1.1.0",
              description="Health insurance for Indian families: how policies are defined, priced and changed, whether a "
                          "claim is payable, and help checking and challenging what the insurer paid.")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(ValueError)
async def value_error(_: Request, exc: ValueError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


async def _read(upload: UploadFile) -> bytes:
    data = await upload.read()
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File is larger than 20 MB.")
    if not data:
        raise HTTPException(400, "The file is empty.")
    return data


# ---------------------------------------------------------------- info

@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "ai_enabled": config.llm_enabled(), "ai_model": config.claude_model(),
            "ocr_available": ocr_available()}


@app.get("/api/rules", response_model=list[Rule])
def rules() -> list[Rule]:
    return all_rules()


@app.get("/api/irdai-lists")
def irdai_lists() -> dict:
    return json.loads((config.DATA_DIR / "irdai_lists.json").read_text(encoding="utf-8"))


@app.get("/api/checklist")
def checklist() -> dict:
    return json.loads((config.DATA_DIR / "checklist.json").read_text(encoding="utf-8"))


@app.get("/api/samples/policy.pdf")
def sample_policy() -> Response:
    return Response(samples.demo_policy_pdf(), media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="sample-policy.pdf"'})


SAMPLE_TEXTS = {"bill": samples.SAMPLE_BILL, "partial-letter": samples.SAMPLE_PARTIAL_LETTER,
                "rejection-letter": samples.SAMPLE_REJECTION_LETTER,
                "settlement": samples.SAMPLE_SETTLEMENT}


@app.get("/api/samples/policy-terms", response_model=PolicyTerms)
def sample_policy_terms() -> PolicyTerms:
    return samples.sample_terms()


@app.get("/api/samples/{name}", response_model=TextInput)
def sample_text(name: str) -> TextInput:
    if name not in SAMPLE_TEXTS:
        raise HTTPException(404, "Unknown sample.")
    return TextInput(text=SAMPLE_TEXTS[name])


@app.get("/api/benefits", response_model=list[BenefitInfo])
def benefits() -> list[BenefitInfo]:
    return catalogue()


@app.get("/api/alerts", response_model=list[Alert])
def alerts() -> list[Alert]:
    return build_alerts(db.list_policies(), db.list_complaints(), db.list_post_hosp())


def _ics(text: str, filename: str) -> Response:
    return Response(text, media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# ---------------------------------------------------------------- policies

@app.post("/api/policies/extract", response_model=ExtractionResult)
async def extract(file: UploadFile = File(...), use_ai: bool = Form(True)) -> ExtractionResult:
    """Read a policy PDF. The file is processed in memory and not stored."""
    pages, warnings = file_text(file.filename or "", await _read(file))
    result = extract_policy(pages, use_ai=use_ai)
    result.warnings = warnings + result.warnings
    return result


@app.get("/api/policies", response_model=list[SavedPolicy])
def list_policies() -> list[SavedPolicy]:
    return db.list_policies()


@app.post("/api/policies", response_model=SavedPolicy)
def save_policy(body: SavePolicyInput) -> SavedPolicy:
    return db.create_policy(body.name, body.terms)


@app.get("/api/policies/{policy_id}", response_model=SavedPolicy)
def get_policy(policy_id: int) -> SavedPolicy:
    policy = db.get_policy(policy_id)
    if not policy:
        raise HTTPException(404, "Policy not found.")
    return policy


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


@app.post("/api/renewal", response_model=RenewalStatus)
def renewal(body: RenewalInput) -> RenewalStatus:
    return renewal_status(body)


@app.get("/api/policies/{policy_id}/renewal.ics")
def renewal_calendar(policy_id: int) -> Response:
    policy = db.get_policy(policy_id)
    if not policy:
        raise HTTPException(404, "Policy not found.")
    events = renewal_events(policy.id, policy.name, policy.terms, date.today())
    if not events:
        raise ValueError("No upcoming renewal dates. Add the policy end date, or renew the policy first.")
    return _ics(calendar(events), f"renewal-reminders-{policy.id}.ics")


@app.post("/api/waiting-periods", response_model=list[WaitingStatus])
def waiting_periods(body: WaitingInput) -> list[WaitingStatus]:
    return check_waiting(body.terms, body.admission_date, body.diagnosis, body.is_accident, body.is_pre_existing)


# ---------------------------------------------------------------- bills and claims

def _parsed(lines: BillLines) -> ParsedBill:
    classified = classify_items(lines.items)
    warnings = list(lines.warnings)
    if not lines.items:
        warnings.append("No bill lines with amounts were found. Type the lines in instead.")
    if lines.discount > 0:
        warnings.append(f"The bill shows a discount of {inr(lines.discount)}. It is not counted as a bill line; "
                        "it is taken off the bill as the hospital discount before the payout is worked out.")
    return ParsedBill(items=classified, total=round(sum(i.amount for i in classified), 2), discount=lines.discount,
                      skipped=lines.skipped, warnings=warnings, overcharges=overcharges(lines.items))


@app.post("/api/bills/parse", response_model=ParsedBill)
async def parse_bill(file: UploadFile = File(...)) -> ParsedBill:
    """Read a bill or estimate (PDF, CSV, text or photo). Processed in memory, not stored."""
    return _parsed(parse_bill_file(file.filename or "", await _read(file)))


@app.post("/api/bills/parse-text", response_model=ParsedBill)
def parse_bill_from_text(body: TextInput) -> ParsedBill:
    return _parsed(parse_bill_text(body.text))


@app.post("/api/bills/classify", response_model=list[ClassifiedItem])
def classify(body: ClassifyInput) -> list[ClassifiedItem]:
    return classify_items(body.items)


@app.post("/api/claims/calculate", response_model=ClaimResult)
def calculate(body: CalculateInput) -> ClaimResult:
    return calculate_claim(body.terms, body.claim)


# ---------------------------------------------------------------- policy rules, eligibility, changes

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


# ---------------------------------------------------------------- insurer plans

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


# ---------------------------------------------------------------- policy versions and endorsements

def _saved(policy_id: int):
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


@app.post("/api/estimate", response_model=EstimateResult)
def estimate_endpoint(body: EstimateInput) -> EstimateResult:
    return estimate(body)


@app.post("/api/optimize", response_model=OptimizeResult)
def optimize_endpoint(body: OptimizeInput) -> OptimizeResult:
    return optimize(body)


@app.get("/api/post-hosp", response_model=list[PostHospTracker])
def list_post_hosp() -> list[PostHospTracker]:
    return [track(tid, data) for tid, data in db.list_post_hosp()]


@app.post("/api/post-hosp", response_model=PostHospTracker)
def create_post_hosp(body: PostHospData) -> PostHospTracker:
    return track(db.create_post_hosp(body), body)


@app.put("/api/post-hosp/{tracker_id}", response_model=PostHospTracker)
def update_post_hosp(tracker_id: int, body: PostHospData) -> PostHospTracker:
    if not db.update_post_hosp(tracker_id, body):
        raise HTTPException(404, "Tracker not found.")
    return track(tracker_id, body)


@app.delete("/api/post-hosp/{tracker_id}")
def delete_post_hosp(tracker_id: int) -> dict:
    if not db.delete_post_hosp(tracker_id):
        raise HTTPException(404, "Tracker not found.")
    return {"deleted": tracker_id}


# ---------------------------------------------------------------- rejections and complaints

@app.post("/api/rejections/read-letter", response_model=LetterText)
async def read_letter(file: UploadFile = File(...)) -> LetterText:
    pages, warnings = file_text(file.filename or "", await _read(file))
    return LetterText(text="\n".join(pages).strip(), warnings=warnings)


@app.post("/api/rejections/analyze", response_model=AnalysisResult)
def analyze_endpoint(body: AnalyzeInput) -> AnalysisResult:
    return analyze(body)


# ---------------------------------------------------------------- settlement audit

@app.post("/api/settlement/parse", response_model=ParsedSettlement)
def settlement_parse(body: TextInput) -> ParsedSettlement:
    """Claimed amount, amount paid and deduction lines from a settlement letter's text."""
    return parse_settlement(body.text)


@app.post("/api/settlement/audit", response_model=SettlementAudit)
def settlement_audit(body: SettlementAuditInput) -> SettlementAudit:
    """Check every deduction against the bill, the policy and IRDAI's rules."""
    return audit_settlement(body)


# ---------------------------------------------------------------- disclosure and cover continuity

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


@app.post("/api/complaints/draft", response_model=DraftResult)
def draft_endpoint(body: DraftInput) -> DraftResult:
    return draft(body)


@app.get("/api/complaints", response_model=list[Complaint])
def list_complaints() -> list[Complaint]:
    return [timeline(cid, data) for cid, data in db.list_complaints()]


@app.post("/api/complaints", response_model=Complaint)
def create_complaint(body: ComplaintData) -> Complaint:
    return timeline(db.create_complaint(body), body)


@app.put("/api/complaints/{complaint_id}", response_model=Complaint)
def update_complaint(complaint_id: int, body: ComplaintData) -> Complaint:
    if not db.update_complaint(complaint_id, body):
        raise HTTPException(404, "Complaint not found.")
    return timeline(complaint_id, body)


@app.delete("/api/complaints/{complaint_id}")
def delete_complaint(complaint_id: int) -> dict:
    if not db.delete_complaint(complaint_id):
        raise HTTPException(404, "Complaint not found.")
    return {"deleted": complaint_id}


# ---------------------------------------------------------------- precedents

@app.get("/api/precedents/all", response_model=list[Case])
def precedents_all() -> list[Case]:
    return all_cases()


@app.get("/api/precedents", response_model=PrecedentSearchResult)
def precedents(q: str = "", reason: str = "") -> PrecedentSearchResult:
    return search(q, [r for r in reason.split(",") if r])


# ---------------------------------------------------------------- frontend (after `npm run build`)

if config.FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=config.FRONTEND_DIST, html=True), name="frontend")
