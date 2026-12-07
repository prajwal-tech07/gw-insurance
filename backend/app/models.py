"""Pydantic schemas shared by the engine, the API and the frontend."""

from datetime import date
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator


# ---------------------------------------------------------------- policy terms

class Citation(BaseModel):
    page: int | None = None
    quote: str | None = None


class RoomLimit(BaseModel):
    """A per-day limit for a normal room or ICU."""

    kind: Literal["none", "percent_of_si", "fixed", "category"] = "none"
    percent: float | None = None  # % of sum insured per day
    amount: float | None = None  # fixed Rs/day, or the cap when kind is percent_of_si
    category: str | None = None  # e.g. "single private AC room"


class SubLimit(BaseModel):
    name: str
    keywords: list[str] = Field(default_factory=list)
    amount: float | None = None
    percent_of_si: float | None = None


class WaitingPeriods(BaseModel):
    initial_days: int = 30
    pre_existing_months: int | None = None
    specific_disease_months: int | None = None
    specific_diseases: list[str] = Field(default_factory=list)
    maternity_months: int | None = None


class SiIncrease(BaseModel):
    """Cover added after the policy began. Waiting periods run afresh on this amount from `since`."""

    amount: float = Field(gt=0)
    since: date
    note: str = ""


ChangeVia = Literal["renewal", "port", "migration", "mid_term"]


class PolicyChangeRecord(BaseModel):
    """One entry in a policy's change history (an endorsement)."""

    on: date
    via: ChangeVia
    summary: list[str] = Field(default_factory=list)


Zone = Literal["A", "B", "C"]  # premium zone: A metros, B other large cities, C rest (illustrative)
Relation = Literal["self", "spouse", "son", "daughter", "father", "mother", "other"]


class MemberCondition(BaseModel):
    """An illness a member has, with when it was first diagnosed (None = before joining, date unknown)."""

    name: str
    since: date | None = None


class Member(BaseModel):
    """A person covered by the policy. `since` is the day they joined: their waiting periods count from then."""

    name: str
    relation: Relation = "self"
    birth_date: date
    since: date | None = None  # None = from the policy's first inception
    conditions: list[MemberCondition] = Field(default_factory=list)


PolicyKind = Literal["individual", "family_floater", "group", "top_up", "super_top_up"]
PremiumMode = Literal["yearly", "half_yearly", "quarterly", "monthly", "single"]
BenefitStatus = Literal["covered", "optional", "not_covered"]


class PolicyBenefit(BaseModel):
    """A benefit people often forget they have (health check-up, teleconsult, AYUSH...)."""

    key: str  # catalogue key, see app/extraction/benefits.py
    status: BenefitStatus = "covered"
    limit: str | None = None  # e.g. "Rs 2,000 per policy year"
    citation: Citation | None = None
    note: str | None = None
    last_used: date | None = None


class PolicyTerms(BaseModel):
    policy_name: str = "My health policy"
    insurer: str | None = None
    policy_kind: PolicyKind = "individual"
    sum_insured: float = Field(default=0, ge=0)
    cumulative_bonus_amount: float = Field(default=0, ge=0)
    room_rent: RoomLimit = Field(default_factory=RoomLimit)
    icu_limit: RoomLimit = Field(default_factory=RoomLimit)
    copay_percent: float = Field(default=0, ge=0, le=100)
    copay_min_age: int | None = None  # co-pay applies only at/above this age
    deductible: float = Field(default=0, ge=0)
    deductible_before_copay: bool = True
    sub_limits: list[SubLimit] = Field(default_factory=list)
    waiting: WaitingPeriods = Field(default_factory=WaitingPeriods)
    exclusions: list[str] = Field(default_factory=list)
    consumables_cover: bool = False
    room_rent_waiver: bool = False
    first_inception_date: date | None = None  # start of continuous cover
    period_start: date | None = None
    period_end: date | None = None
    pre_hospitalisation_days: int | None = None
    post_hospitalisation_days: int | None = None
    no_claim_bonus_at_risk: float = Field(default=0, ge=0)  # Rs of bonus lost if claimed
    premium_mode: PremiumMode = "yearly"  # sets the grace period
    benefits: list[PolicyBenefit] = Field(default_factory=list)
    # sum_insured is the current total; increases list the parts added later, newest last.
    si_increases: list[SiIncrease] = Field(default_factory=list)
    history: list[PolicyChangeRecord] = Field(default_factory=list)
    # Set when the policy was bought from a plan in this app (so the premium can be re-rated).
    plan_id: str | None = None
    zone: Zone | None = None
    members: list[Member] = Field(default_factory=list)
    addons: list[str] = Field(default_factory=list)
    annual_premium: float | None = Field(default=None, ge=0)


class BenefitInfo(BaseModel):
    key: str
    name: str
    what: str
    how_to_use: str
    resets_yearly: bool


class ExtractedField(BaseModel):
    key: str
    label: str
    value: str | None = None
    confidence: float = 0
    citation: Citation | None = None
    source: Literal["rules", "ai", "ai+rules", "not_found"] = "rules"
    needs_review: bool = True
    note: str | None = None


class ExtractionResult(BaseModel):
    terms: PolicyTerms
    fields: list[ExtractedField]
    pages: int
    method: str
    warnings: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- bills

class BillCategory(str, Enum):
    room_rent = "room_rent"
    icu = "icu"
    nursing = "nursing"
    professional_fees = "professional_fees"
    ot_charges = "ot_charges"
    pharmacy = "pharmacy"
    consumables = "consumables"
    implants = "implants"
    diagnostics = "diagnostics"
    ambulance = "ambulance"
    other = "other"


IrdaiList = Literal["I", "II", "III", "IV"]


class BillItem(BaseModel):
    description: str
    amount: float = Field(ge=0)
    category: BillCategory | None = None
    # None = let the classifier decide; "none" = the user says this line is not on any IRDAI list.
    irdai_list: IrdaiList | Literal["none"] | None = None


class ClassifiedItem(BillItem):
    category: BillCategory
    matched_item: str | None = None  # IRDAI list item that matched, if any
    confidence: float = 0
    method: Literal["rules", "model", "user"] = "rules"
    needs_review: bool = False
    payable_separately: bool = True
    reason: str = ""


# ---------------------------------------------------------------- claims

class ClaimInput(BaseModel):
    admission_date: date
    patient_age: int | None = None
    diagnosis: str = ""
    is_accident: bool = False
    is_pre_existing: bool | None = None  # None = not known
    condition_since: date | None = None  # when the illness was first diagnosed: decides pre-existing per cover part
    member: str | None = None  # the policy member treated: their own join date and conditions are used
    room_days: int = Field(default=1, ge=0)
    icu_days: int = Field(default=0, ge=0)
    hospital_differential_billing: bool = True
    eligible_category_rent_per_day: float | None = Field(default=None, ge=0)  # for "single private room" style limits
    items: list[BillItem]
    hospital_discount: float = Field(default=0, ge=0)  # taken off the whole bill by the hospital
    si_already_used: float = Field(default=0, ge=0)  # paid by this policy earlier this year
    deductible_already_met: float = Field(default=0, ge=0)  # super top-up: bills borne this year


class ItemResult(BaseModel):
    description: str
    category: BillCategory
    irdai_list: IrdaiList | None = None
    billed: float
    discount: float = 0  # this line's share of the hospital discount (you do not pay it)
    payable: float
    deducted: float  # cut by the insurer: billed - discount - payable
    reasons: list[str] = Field(default_factory=list)


class Step(BaseModel):
    name: str
    detail: str
    deducted: float = 0
    running_total: float
    rule_ids: list[str] = Field(default_factory=list)


class Issue(BaseModel):
    level: Literal["block", "warn", "info"]
    code: str
    message: str
    rule_ids: list[str] = Field(default_factory=list)


class WaitingStatus(BaseModel):
    name: str
    period: str
    covered_from: date | None = None
    status: Literal["ok", "blocked", "unknown", "not_applicable"]
    explanation: str
    rule_ids: list[str] = Field(default_factory=list)


class ClaimResult(BaseModel):
    total_billed: float
    hospital_discount: float = 0
    insurer_pays: float
    you_pay: float
    payable_if_covered: float
    blocked: bool
    proportion_applied: float | None = None
    eligible_room_rent_per_day: float | None = None
    actual_room_rent_per_day: float | None = None
    items: list[ItemResult]
    steps: list[Step]
    issues: list[Issue]
    waiting: list[WaitingStatus]


# ---------------------------------------------------------------- estimator

class RoomOption(BaseModel):
    name: str
    rent_per_day: float = Field(ge=0)


class EstimateInput(BaseModel):
    terms: PolicyTerms
    admission_date: date
    patient_age: int | None = None
    diagnosis: str = ""
    is_accident: bool = False
    is_pre_existing: bool | None = None
    room_days: int = Field(default=1, ge=0)
    icu_days: int = Field(default=0, ge=0)
    icu_rent_per_day: float = Field(default=0, ge=0)
    hospital_differential_billing: bool = True
    room_options: list[RoomOption] = Field(min_length=1)
    # For "single private room" style limits when no room option matches the category's name.
    eligible_category_rent_per_day: float | None = Field(default=None, ge=0)
    items: list[BillItem] = Field(default_factory=list)  # every cost except room and ICU rent


class OptionResult(BaseModel):
    option: RoomOption
    result: ClaimResult


class EstimateResult(BaseModel):
    options: list[OptionResult]
    recommended: str
    recommendation: str
    eligible_room_rent_per_day: float | None
    waiting: list[WaitingStatus]
    warnings: list[str]
    questions: list[str]
    items_you_pay: list[ItemResult]


# ---------------------------------------------------------------- multi-policy optimiser

class PolicyForClaim(BaseModel):
    label: str
    terms: PolicyTerms
    si_already_used: float = Field(default=0, ge=0)
    deductible_already_met: float = Field(default=0, ge=0)
    eligible_category_rent_per_day: float | None = Field(default=None, ge=0)  # if this policy's room limit is a category


class PolicyPayout(BaseModel):
    label: str
    pays: float
    bonus_lost: float


class OrderResult(BaseModel):
    order: list[str]
    payouts: list[PolicyPayout]
    total_paid: float
    out_of_pocket: float
    bonus_lost: float


class OptimizeInput(BaseModel):
    policies: list[PolicyForClaim] = Field(min_length=1, max_length=5)
    claim: ClaimInput


class OptimizeResult(BaseModel):
    total_billed: float
    best: OrderResult
    all_orders: list[OrderResult]
    explanation: list[str]
    rule_ids: list[str]


# ---------------------------------------------------------------- rejection analysis

Verdict = Literal["valid", "questionable", "likely_wrong", "not_sure"]


class Finding(BaseModel):
    reason_code: str
    reason_label: str
    evidence: str
    verdict: Verdict
    explanation: str
    what_to_do: str
    rule_ids: list[str] = Field(default_factory=list)


class AnalyzeInput(BaseModel):
    letter_text: str = Field(min_length=10)
    terms: PolicyTerms | None = None
    admission_date: date | None = None
    claimed_amount: float | None = None
    settled_amount: float | None = None
    hospital_differential_billing: bool | None = None


# ---------------------------------------------------------------- precedents

class Case(BaseModel):
    id: str
    title: str
    forum: str
    forum_level: Literal["district", "state", "national"]
    place: str | None = None
    decision_date: date | None = None
    date_note: str | None = None
    case_number: str | None = None
    insurer: str
    policy_type: str
    reason_codes: list[str]
    reason_text: str
    outcome: Literal["policyholder", "insurer", "partly"]
    claim_amount: float | None = None
    awarded_amount: float | None = None
    summary: str
    reasoning: str
    source_name: str
    source_url: str
    detail_level: Literal["article", "news_summary"] = "article"


class PrecedentMatch(BaseModel):
    case: Case
    score: float


class PrecedentSearchResult(BaseModel):
    matches: list[PrecedentMatch]
    total_cases: int
    similar_cases: int
    outcome_counts: dict[str, int]
    policyholder_win_rate: float | None
    confidence_note: str
    bias_note: str


class AnalysisResult(BaseModel):
    findings: list[Finding]
    amounts_found: list[float]
    clause_cited: bool
    case_strength: Literal["strong", "moderate", "weak", "unclear"]
    summary: str
    precedents: PrecedentSearchResult


# ---------------------------------------------------------------- complaints

class DraftInput(BaseModel):
    complainant_name: str = Field(min_length=1)
    address: str = ""
    phone: str = ""
    email: str = ""
    insurer: str = Field(min_length=1)
    policy_number: str = Field(min_length=1)
    claim_number: str = ""
    patient_name: str = ""
    hospital: str = ""
    admission_date: date | None = None
    claimed_amount: float = Field(default=0, ge=0)
    paid_amount: float = Field(default=0, ge=0)
    rejection_date: date | None = None
    grievance_filed_on: date | None = None
    grievance_reference: str = ""
    findings: list[Finding] = Field(default_factory=list)
    extra_facts: str = ""
    polish_with_ai: bool = False
    disputed_amount: float | None = Field(default=None, ge=0)  # what to ask back, if not claimed minus paid


class DraftResult(BaseModel):
    insurer_letter: str
    bima_bharosa_text: str
    ombudsman_text: str
    amount_disputed: float
    polished_by_ai: bool
    notes: list[str]


ComplaintStage = Literal["insurer", "bima_bharosa", "ombudsman", "resolved", "closed"]


class ComplaintData(BaseModel):
    title: str = Field(min_length=1)
    insurer: str = ""
    policy_number: str = ""
    claim_number: str = ""
    amount_disputed: float = Field(default=0, ge=0)
    grievance_filed_on: date
    insurer_reply_on: date | None = None
    insurer_outcome: Literal["none", "rejected", "partial", "resolved"] = "none"
    bima_bharosa_filed_on: date | None = None
    ombudsman_filed_on: date | None = None
    stage: ComplaintStage = "insurer"
    notes: str = ""


class Deadline(BaseModel):
    label: str
    due: date
    days_left: int
    status: Literal["upcoming", "due_soon", "passed", "done"]
    rule_ids: list[str] = Field(default_factory=list)


class Complaint(ComplaintData):
    id: int
    next_action: str
    deadlines: list[Deadline]


# ---------------------------------------------------------------- renewal guard

Tone = Literal["bad", "warn", "info", "good"]


class Note(BaseModel):
    level: Tone
    text: str
    rule_ids: list[str] = Field(default_factory=list)


class RenewalInput(BaseModel):
    terms: PolicyTerms
    current_premium: float | None = Field(default=None, ge=0)
    renewal_premium: float | None = Field(default=None, ge=0)
    oldest_member_age: int | None = Field(default=None, ge=0, le=120)


class RenewalStatus(BaseModel):
    status: Literal["unknown", "active", "due_soon", "grace", "lapsed"]
    renew_by: date | None = None
    grace_until: date | None = None
    days_left: int | None = None  # to renew_by; negative once passed
    headline: str
    at_stake: list[str]
    notes: list[Note]
    unused_benefits: list[str]
    premium_check: Note | None = None


# ---------------------------------------------------------------- post-hospitalisation bills

class PostHospBill(BaseModel):
    on: date
    description: str = Field(min_length=1)
    amount: float = Field(ge=0)


class PostHospData(BaseModel):
    title: str = Field(min_length=1)
    discharge_date: date
    post_days: int = Field(ge=1, le=365)
    bills: list[PostHospBill] = Field(default_factory=list)


class PostHospTracker(PostHospData):
    id: int
    window_ends: date
    days_left: int
    status: Literal["open", "closing", "closed"]
    claimable: float
    outside: list[str]
    next_step: str


# ---------------------------------------------------------------- home alerts

class Alert(BaseModel):
    level: Tone
    title: str
    text: str
    tab: Literal["policies", "complaints", "bill"]


# ---------------------------------------------------------------- policy rules, eligibility, changes

class RulebookItem(BaseModel):
    title: str
    value: str
    meaning: str
    status: Literal["ok", "warn", "info"] = "info"
    rule_ids: list[str] = Field(default_factory=list)


class RulebookSection(BaseModel):
    key: str
    title: str
    items: list[RulebookItem]


class Rulebook(BaseModel):
    policy_name: str
    summary: str
    sections: list[RulebookSection]


class EligibilityFacts(BaseModel):
    """A planned or past admission, checked against a policy."""

    admission_date: date
    diagnosis: str = ""
    is_accident: bool = False
    is_pre_existing: bool | None = None
    condition_since: date | None = None
    member: str | None = None
    patient_age: int | None = None
    stay_hours: int | None = Field(default=None, ge=0)  # None = not known yet
    is_day_care: bool = False
    si_already_used: float = Field(default=0, ge=0)
    estimated_bill: float | None = Field(default=None, ge=0)  # to estimate the payout too


class EligibilityInput(EligibilityFacts):
    terms: PolicyTerms


class Condition(BaseModel):
    name: str
    status: Literal["pass", "fail", "check"]
    explanation: str
    rule_ids: list[str] = Field(default_factory=list)


class EligibilityResult(BaseModel):
    verdict: Literal["eligible", "not_eligible", "check"]
    headline: str
    conditions: list[Condition]
    cover_usable: float  # sum insured + bonus this claim can use, minus cover already used
    payout: ClaimResult | None = None
    version_note: str = ""  # which saved version of the policy was used


class ChangeScenario(BaseModel):
    """A claim used to show what the change does to payouts."""

    diagnosis: str = ""
    is_pre_existing: bool | None = None
    is_accident: bool = False
    patient_age: int | None = None
    for_new_member: bool = False  # a person added to the policy on the change date
    condition_since: date | None = None
    bill_amount: float = Field(default=300_000, gt=0)
    items: list[BillItem] = Field(default_factory=list)  # instead of bill_amount, if given
    room_days: int = Field(default=0, ge=0)
    room_rent_per_day: float = Field(default=0, ge=0)  # the room's daily rent; with room_days, tests the room limit
    medicines_and_tests: float = Field(default=0, ge=0)  # part of the bill never cut in proportion
    admission_date: date | None = None  # default: 3 months after the change


class ChangeInput(BaseModel):
    terms: PolicyTerms  # the policy now
    new_terms: PolicyTerms  # the policy as it would be after the change
    on: date
    via: ChangeVia = "renewal"
    scenario: ChangeScenario = Field(default_factory=ChangeScenario)


class TermChange(BaseModel):
    field: str
    label: str
    before: str
    after: str
    effect: Literal["better", "worse", "neutral"]
    explanation: str
    rule_ids: list[str] = Field(default_factory=list)


class LayerStatus(BaseModel):
    label: str
    amount: float
    since: date | None
    initial_until: date | None = None  # cover for illness starts after this
    specific_until: date | None = None
    ped_until: date | None = None


class PayoutPoint(BaseModel):
    admission_date: date
    label: str
    before: float  # insurer pays if you do not make the change
    after: float  # insurer pays after the change
    after_blocked: bool
    note: str = ""


class ChangeResult(BaseModel):
    summary: str
    new_terms: PolicyTerms  # ready to save, with the increase layer and the history entry
    changes: list[TermChange]
    layers: list[LayerStatus]
    timeline: list[PayoutPoint]
    before: ClaimResult
    after: ClaimResult
    notes: list[Note]


# ---------------------------------------------------------------- insurer plans, premiums, endorsements

class AgeBand(BaseModel):
    max_age: int = Field(ge=0)
    premium: float = Field(ge=0)  # yearly premium for one person at the plan's base sum insured, zone A


class SiFactor(BaseModel):
    sum_insured: float = Field(gt=0)
    factor: float = Field(gt=0)  # premium multiplier against the base sum insured


class AddOn(BaseModel):
    key: str  # "room_rent_waiver" or "consumables" change the policy terms; others are informational
    name: str
    loading_percent: float = Field(ge=0)
    what: str = ""


class UnderwritingRule(BaseModel):
    """What the insurer does when a member declares a condition at purchase or when cover is added."""

    keywords: list[str]
    label: str
    action: Literal["accept", "load", "decline"] = "accept"
    loading_percent: float = Field(default=0, ge=0)


class Plan(BaseModel):
    """A product as the insurer defines it: cover rules (the terms template) and how its premium is worked out."""

    id: str
    name: str
    insurer: str = "Demo Health Insurance (fictional)"
    description: str = ""
    terms: PolicyTerms
    base_sum_insured: float = Field(default=500_000, gt=0)
    sums_insured: list[float] = Field(default_factory=lambda: [300_000, 500_000, 1_000_000, 1_500_000, 2_500_000])
    age_bands: list[AgeBand]
    si_factors: list[SiFactor] = Field(default_factory=list)
    zone_factors: dict[Zone, float] = Field(default_factory=lambda: {"A": 1.0, "B": 0.9, "C": 0.8})
    extra_member_percent: float = Field(default=50, ge=0, le=100)  # floater: each member after the eldest
    copay_discounts: dict[str, float] = Field(default_factory=lambda: {"0": 0, "10": 10, "20": 20})  # co-pay % -> discount %
    addons: list[AddOn] = Field(default_factory=list)
    underwriting: list[UnderwritingRule] = Field(default_factory=list)
    max_entry_age: int = 65
    medical_tests_from_age: int = 46
    min_entry_age_days: int = 91
    min_entry_age: int = 0  # years, for new members (e.g. 56 for a senior plan)


class QuoteInput(BaseModel):
    members: list[Member] = Field(min_length=1)
    sum_insured: float = Field(gt=0)
    zone: Zone = "A"
    copay_percent: float = Field(default=0, ge=0, le=100)
    addons: list[str] = Field(default_factory=list)
    on: date  # the start date: ages are counted on it


class PremiumStep(BaseModel):
    name: str
    detail: str
    amount: float  # running premium after this step
    rule_ids: list[str] = Field(default_factory=list)


class MemberQuote(BaseModel):
    name: str
    age: int
    band: str
    premium: float  # this member's share of the premium (before GST)
    loading_percent: float = 0
    decision: Literal["accept", "load", "decline", "refer"] = "accept"
    notes: list[str] = Field(default_factory=list)


class Quote(BaseModel):
    plan_id: str
    plan_name: str
    sum_insured: float
    zone: Zone
    members: list[MemberQuote]
    steps: list[PremiumStep]
    net_premium: float
    gst_percent: float
    gst: float
    total_premium: float
    decision: Literal["accept", "refer", "decline"]
    notes: list[Note]
    terms: PolicyTerms  # the policy this quote would issue


class BuyInput(QuoteInput):
    policy_name: str = "My health policy"


class EndorsementRequest(BaseModel):
    """Changes asked for, the health version of 'I renovated my house': life events and cover changes."""

    on: date
    via: ChangeVia = "renewal"
    sum_insured: float | None = Field(default=None, gt=0)
    add_members: list[Member] = Field(default_factory=list)
    remove_members: list[str] = Field(default_factory=list)
    zone: Zone | None = None
    copay_percent: float | None = Field(default=None, ge=0, le=100)
    addons: list[str] | None = None
    new_conditions: dict[str, list[MemberCondition]] = Field(default_factory=dict)  # member name -> diagnosed since
    claims_last_year: int = Field(default=0, ge=0)
    new_terms: PolicyTerms | None = None  # for other term changes (policies not bought from a plan)
    scenario: ChangeScenario = Field(default_factory=ChangeScenario)


class EndorseInput(BaseModel):
    terms: PolicyTerms
    request: EndorsementRequest


class PremiumChange(BaseModel):
    reason: str
    change: float
    rule_ids: list[str] = Field(default_factory=list)


class UnderwritingDecision(BaseModel):
    member: str
    applies_to: str  # "whole cover" (new member) or "the extra cover only"
    decision: Literal["accept", "load", "decline", "refer"]
    explanation: str
    rule_ids: list[str] = Field(default_factory=list)


class EndorsementResult(BaseModel):
    number: str
    effective: date
    approved: bool  # False when the insurer would decline or refer the change
    summary: str
    new_terms: PolicyTerms
    old_premium: float | None
    new_premium: float | None
    premium_changes: list[PremiumChange]
    premium_due_now: float | None  # pro-rata for a mid-term change, the full new premium at renewal
    underwriting: list[UnderwritingDecision]
    change: ChangeResult  # term-by-term comparison, cover dates and payouts over time
    document: str  # the endorsement as issued, plain text


class BuyResult(BaseModel):
    policy: "SavedPolicy"
    quote: Quote
    document: str


class EndorseSaved(BaseModel):
    policy: "SavedPolicy"
    endorsement: EndorsementResult
    version: int


class PolicyVersion(BaseModel):
    version: int
    effective_from: date
    kind: Literal["issued", "endorsement", "saved"]
    terms: PolicyTerms
    premium: float | None = None
    document: str = ""
    created_at: str


class AdequacyInput(BaseModel):
    terms: PolicyTerms
    on: date
    room_rent_per_day: float = Field(ge=0)  # a single private room at the hospital you would use
    major_treatment_cost: float = Field(gt=0)  # a big hospitalisation in your city today
    medical_inflation_percent: float = Field(default=12, ge=0, le=50)
    years_ahead: int = Field(default=5, ge=1, le=20)


class AdequacyCheck(BaseModel):
    name: str
    status: Literal["ok", "warn", "bad"]
    explanation: str
    rule_ids: list[str] = Field(default_factory=list)


class AdequacyResult(BaseModel):
    verdict: Literal["adequate", "underinsured"]
    headline: str
    checks: list[AdequacyCheck]
    recommended_sum_insured: float
    room_cut_example: ClaimResult | None  # a big claim at today's room rent under the current policy
    notes: list[Note]


class JourneyStep(BaseModel):
    stage: str
    title: str
    text: str
    facts: list[tuple[str, str]] = Field(default_factory=list)
    tone: Tone = "info"
    rule_ids: list[str] = Field(default_factory=list)


class Journey(BaseModel):
    title: str
    steps: list[JourneyStep]


# ---------------------------------------------------------------- API request bodies

class CalculateInput(BaseModel):
    terms: PolicyTerms
    claim: ClaimInput


class WaitingInput(BaseModel):
    terms: PolicyTerms
    admission_date: date
    diagnosis: str = ""
    is_accident: bool = False
    is_pre_existing: bool | None = None


class TextInput(BaseModel):
    text: str = Field(min_length=1)


class ClassifyInput(BaseModel):
    items: list[BillItem]


class ParsedBill(BaseModel):
    items: list[ClassifiedItem]
    total: float
    discount: float = 0  # discount lines found on the bill (not counted as items)
    skipped: list[str]
    warnings: list[str]
    overcharges: list[Issue] = Field(default_factory=list)


class LetterText(BaseModel):
    text: str
    warnings: list[str]


class SavedPolicy(BaseModel):
    id: int
    name: str
    terms: PolicyTerms
    created_at: str
    updated_at: str


class SavePolicyInput(BaseModel):
    name: str = Field(min_length=1)
    terms: PolicyTerms


# ---------------------------------------------------------------- settlement audit

class SettlementDeduction(BaseModel):
    """One deduction as the insurer listed it in the settlement letter."""

    description: str = ""
    billed: float | None = Field(default=None, ge=0)
    amount: float = Field(ge=0)
    reason: str = ""


class ParsedSettlement(BaseModel):
    claimed_amount: float | None = None
    paid_amount: float | None = None
    claim_number: str = ""
    deductions: list[SettlementDeduction]
    skipped: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class SettlementAuditInput(BaseModel):
    terms: PolicyTerms
    claim: ClaimInput  # the bill lines and the stay, as for Bill check
    paid_amount: float = Field(ge=0)
    claimed_amount: float | None = Field(default=None, ge=0)
    deductions: list[SettlementDeduction] = Field(default_factory=list)


class DeductionCheck(BaseModel):
    description: str
    reason: str
    amount: float
    lines: list[str]  # bill lines the deduction was matched to
    code: str
    label: str
    verdict: Verdict
    allowed: float | None = None  # what the policy allows to be cut here, when it can be worked out
    at_stake: float = 0  # what to ask back (after any co-pay)
    explanation: str
    what_to_do: str
    rule_ids: list[str] = Field(default_factory=list)


class SettlementAudit(BaseModel):
    expected: ClaimResult  # what the policy should pay, worked out line by line
    claimed: float
    paid: float
    shortfall: float  # expected payout minus what was paid (0 if paid more)
    listed: float  # total of the deductions the insurer listed
    unexplained: float  # claimed - discount - paid - listed
    likely_wrong: float
    questionable: float
    checks: list[DeductionCheck]
    notes: list[Note]
    summary: str
    analysis: AnalysisResult  # the same findings, ready for the complaint letters


# ---------------------------------------------------------------- disclosure check

HealthFactKind = Literal["condition", "medicine", "test", "hospitalisation", "surgery", "habit"]


class HealthFact(BaseModel):
    """Something about a person's health that a proposal form may ask about."""

    kind: HealthFactKind = "condition"
    name: str = Field(min_length=1)
    since: date | None = None  # diagnosed / started / done on
    ongoing: bool = True  # still has it or still takes it


class DisclosurePerson(BaseModel):
    name: str = Field(min_length=1)
    relation: Relation = "self"
    birth_date: date
    facts: list[HealthFact] = Field(default_factory=list)


class DisclosureInput(BaseModel):
    people: list[DisclosurePerson] = Field(min_length=1)
    start_date: date  # when the new policy, or the ported one, starts
    via: Literal["new", "port"] = "new"
    continuous_since: date | None = None  # porting: when continuous cover first began
    plan_id: str | None = None  # optional: show this plan's underwriting decision


class FactAdvice(BaseModel):
    person: str
    kind: HealthFactKind
    name: str
    since: date | None = None
    declare: Literal["must", "should"]
    pre_existing: bool | None = None  # counts as a pre-existing disease for the waiting period
    condition: str | None = None  # the illness an insurer reads from it (metformin -> diabetes)
    explanation: str
    rule_ids: list[str] = Field(default_factory=list)


class PersonDecision(BaseModel):
    person: str
    age: int
    decision: Literal["accept", "load", "refer", "decline"]
    loading_percent: float = 0
    notes: list[str] = Field(default_factory=list)


class DisclosureResult(BaseModel):
    advice: list[FactAdvice]
    warnings: list[Note]
    decisions: list[PersonDecision]
    plan_name: str | None = None
    lookback_months: int
    lookback_from: date
    ped_covered_from: date | None = None
    moratorium_from: date | None = None
    moratorium_note: str
    checklist: list[str]
    record: str
    record_hash: str


# ---------------------------------------------------------------- cover continuity

ContinuityEvent = Literal["leaving_job", "retiring", "porting"]


class ContinuityInput(BaseModel):
    event: ContinuityEvent = "leaving_job"
    on: date  # today, or the day the plan is made
    cover_ends: date  # last day of the employer cover, or the renewal date of the policy being ported
    cover_since: date | None = None  # when that cover began (group cover, or the first inception of a personal one)
    cover_sum_insured: float = Field(default=0, ge=0)
    people: list[Member] = Field(default_factory=list)
    # Or the family with their health facts: illnesses are then judged by the same rules as the disclosure check.
    family: list[DisclosurePerson] = Field(default_factory=list)
    plan_id: str  # the plan to buy or port to
    sum_insured: float = Field(gt=0)
    zone: Zone = "A"

    @model_validator(mode="after")
    def _someone(self) -> "ContinuityInput":
        if not self.people and not self.family:
            raise ValueError("Add at least one person.")
        return self


class WaitDate(BaseModel):
    label: str
    covered_from: date
    gap: bool = False  # nothing covers it between the old cover ending and this date


class ContinuityOption(BaseModel):
    key: Literal["convert", "buy_now", "buy_after", "port"]
    title: str
    start: date
    premium: float | None = None
    decision: Literal["accept", "refer", "decline"] | None = None
    waits: list[WaitDate]
    uncovered: list[str]  # what has no cover for a while with this option
    tone: Tone
    points: list[str]
    rule_ids: list[str] = Field(default_factory=list)


class ContinuityResult(BaseModel):
    headline: str
    days_left: int
    plan_name: str
    options: list[ContinuityOption]
    best: str
    checklist: list[str]
    notes: list[Note]


BuyResult.model_rebuild()
EndorseSaved.model_rebuild()
