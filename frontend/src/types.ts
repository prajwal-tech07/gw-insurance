// Mirrors backend/app/models.py. Dates are "YYYY-MM-DD" strings.

export interface Citation { page: number | null; quote: string | null }

export type LimitKind = "none" | "percent_of_si" | "fixed" | "category";
export interface RoomLimit { kind: LimitKind; percent: number | null; amount: number | null; category: string | null }

export interface SubLimit { name: string; keywords: string[]; amount: number | null; percent_of_si: number | null }

export interface WaitingPeriods {
  initial_days: number;
  pre_existing_months: number | null;
  specific_disease_months: number | null;
  specific_diseases: string[];
  maternity_months: number | null;
}

export type PolicyKind = "individual" | "family_floater" | "group" | "top_up" | "super_top_up";

export interface PolicyTerms {
  policy_name: string;
  insurer: string | null;
  policy_kind: PolicyKind;
  sum_insured: number;
  cumulative_bonus_amount: number;
  room_rent: RoomLimit;
  icu_limit: RoomLimit;
  copay_percent: number;
  copay_min_age: number | null;
  deductible: number;
  deductible_before_copay: boolean;
  sub_limits: SubLimit[];
  waiting: WaitingPeriods;
  exclusions: string[];
  consumables_cover: boolean;
  room_rent_waiver: boolean;
  first_inception_date: string | null;
  period_start: string | null;
  period_end: string | null;
  pre_hospitalisation_days: number | null;
  post_hospitalisation_days: number | null;
  no_claim_bonus_at_risk: number;
  premium_mode: PremiumMode;
  benefits: PolicyBenefit[];
  /** sum_insured is the current total; these are the parts added later (waiting periods restart on each). */
  si_increases: SiIncrease[];
  history: PolicyChangeRecord[];
  /** Set when bought from a plan in this app. */
  plan_id: string | null;
  zone: Zone | null;
  members: Member[];
  addons: string[];
  annual_premium: number | null;
}

export type Zone = "A" | "B" | "C";
export type Relation = "self" | "spouse" | "son" | "daughter" | "father" | "mother" | "other";
export interface MemberCondition { name: string; since: string | null }
export interface Member { name: string; relation: Relation; birth_date: string; since: string | null; conditions: MemberCondition[] }

export interface SiIncrease { amount: number; since: string; note: string }
export type ChangeVia = "renewal" | "port" | "migration" | "mid_term";
export interface PolicyChangeRecord { on: string; via: ChangeVia; summary: string[] }

export interface ExtractedField {
  key: string;
  label: string;
  value: string | null;
  confidence: number;
  citation: Citation | null;
  source: "rules" | "ai" | "ai+rules" | "not_found";
  needs_review: boolean;
  note: string | null;
}

export interface ExtractionResult { terms: PolicyTerms; fields: ExtractedField[]; pages: number; method: string; warnings: string[] }

export interface SavedPolicy { id: number; name: string; terms: PolicyTerms; created_at: string; updated_at: string }

export type BillCategory =
  | "room_rent" | "icu" | "nursing" | "professional_fees" | "ot_charges" | "pharmacy"
  | "consumables" | "implants" | "diagnostics" | "ambulance" | "other";
export type IrdaiList = "I" | "II" | "III" | "IV";

/** irdai_list: null/undefined = detect automatically; "none" = the user says it is not on any IRDAI list. */
export interface BillItem { description: string; amount: number; category?: BillCategory | null; irdai_list?: IrdaiList | "none" | null }

export interface ClassifiedItem extends BillItem {
  category: BillCategory;
  matched_item: string | null;
  confidence: number;
  method: "rules" | "model" | "user";
  needs_review: boolean;
  payable_separately: boolean;
  reason: string;
}

export interface ParsedBill {
  items: ClassifiedItem[]; total: number; discount: number; skipped: string[]; warnings: string[]; overcharges: Issue[];
}

export interface ClaimInput {
  admission_date: string;
  patient_age: number | null;
  diagnosis: string;
  is_accident: boolean;
  is_pre_existing: boolean | null;
  room_days: number;
  icu_days: number;
  hospital_differential_billing: boolean;
  eligible_category_rent_per_day: number | null;
  items: BillItem[];
  hospital_discount: number;
  si_already_used: number;
  deductible_already_met: number;
}

export interface ItemResult {
  description: string; category: BillCategory; irdai_list: IrdaiList | null;
  billed: number; discount: number; payable: number; deducted: number; reasons: string[];
}
export interface Step { name: string; detail: string; deducted: number; running_total: number; rule_ids: string[] }
export interface Issue { level: "block" | "warn" | "info"; code: string; message: string; rule_ids: string[] }
export interface WaitingStatus {
  name: string; period: string; covered_from: string | null;
  status: "ok" | "blocked" | "unknown" | "not_applicable"; explanation: string; rule_ids: string[];
}

export interface ClaimResult {
  total_billed: number; hospital_discount: number; insurer_pays: number; you_pay: number; payable_if_covered: number;
  blocked: boolean;
  proportion_applied: number | null; eligible_room_rent_per_day: number | null; actual_room_rent_per_day: number | null;
  items: ItemResult[]; steps: Step[]; issues: Issue[]; waiting: WaitingStatus[];
}

export interface RoomOption { name: string; rent_per_day: number }
export interface EstimateInput {
  terms: PolicyTerms; admission_date: string; patient_age: number | null; diagnosis: string; is_accident: boolean;
  is_pre_existing: boolean | null; room_days: number; icu_days: number; icu_rent_per_day: number;
  hospital_differential_billing: boolean; room_options: RoomOption[]; items: BillItem[];
  eligible_category_rent_per_day: number | null;
}
export interface EstimateResult {
  options: { option: RoomOption; result: ClaimResult }[];
  recommended: string; recommendation: string; eligible_room_rent_per_day: number | null;
  waiting: WaitingStatus[]; warnings: string[]; questions: string[]; items_you_pay: ItemResult[];
}

export interface PolicyForClaim {
  label: string; terms: PolicyTerms; si_already_used: number; deductible_already_met: number;
  eligible_category_rent_per_day: number | null;
}
export interface PolicyPayout { label: string; pays: number; bonus_lost: number }
export interface OrderResult { order: string[]; payouts: PolicyPayout[]; total_paid: number; out_of_pocket: number; bonus_lost: number }
export interface OptimizeResult { total_billed: number; best: OrderResult; all_orders: OrderResult[]; explanation: string[]; rule_ids: string[] }

export type Verdict = "valid" | "questionable" | "likely_wrong" | "not_sure";
export interface Finding {
  reason_code: string; reason_label: string; evidence: string; verdict: Verdict;
  explanation: string; what_to_do: string; rule_ids: string[];
}

export interface Case {
  id: string; title: string; forum: string; forum_level: "district" | "state" | "national"; place: string | null;
  decision_date: string | null; date_note: string | null; case_number: string | null; insurer: string; policy_type: string;
  reason_codes: string[]; reason_text: string; outcome: "policyholder" | "insurer" | "partly";
  claim_amount: number | null; awarded_amount: number | null; summary: string; reasoning: string;
  source_name: string; source_url: string; detail_level: "article" | "news_summary";
}
export interface PrecedentSearchResult {
  matches: { case: Case; score: number }[]; total_cases: number; similar_cases: number;
  outcome_counts: Record<string, number>; policyholder_win_rate: number | null; confidence_note: string; bias_note: string;
}

export interface AnalysisResult {
  findings: Finding[]; amounts_found: number[]; clause_cited: boolean;
  case_strength: "strong" | "moderate" | "weak" | "unclear"; summary: string; precedents: PrecedentSearchResult;
}

export interface DraftInput {
  complainant_name: string; address: string; phone: string; email: string; insurer: string; policy_number: string;
  claim_number: string; patient_name: string; hospital: string; admission_date: string | null; claimed_amount: number;
  paid_amount: number; rejection_date: string | null; grievance_filed_on: string | null; grievance_reference: string;
  findings: Finding[]; extra_facts: string; polish_with_ai: boolean; disputed_amount: number | null;
}
export interface DraftResult {
  insurer_letter: string; bima_bharosa_text: string; ombudsman_text: string; amount_disputed: number;
  polished_by_ai: boolean; notes: string[];
}

export type ComplaintStage = "insurer" | "bima_bharosa" | "ombudsman" | "resolved" | "closed";
export interface ComplaintData {
  title: string; insurer: string; policy_number: string; claim_number: string; amount_disputed: number;
  grievance_filed_on: string; insurer_reply_on: string | null; insurer_outcome: "none" | "rejected" | "partial" | "resolved";
  bima_bharosa_filed_on: string | null; ombudsman_filed_on: string | null; stage: ComplaintStage; notes: string;
}
export interface Deadline { label: string; due: string; days_left: number; status: "upcoming" | "due_soon" | "passed" | "done"; rule_ids: string[] }
export interface Complaint extends ComplaintData { id: number; next_action: string; deadlines: Deadline[] }

export interface Rule {
  id: string; group: string; title: string; plain: string; effective_from: string | null; effective_to: string | null;
  status: string; date_note: string | null; source: { name: string; reference: string; url: string; also: string | null };
}

export interface Health { status: string; ai_enabled: boolean; ai_model: string; ocr_available: boolean }

export interface Checklist { before: string[]; discharge: string[]; after: string[]; note: string }

// ---------------------------------------------------------------- hidden benefits and renewal guard

export type PremiumMode = "yearly" | "half_yearly" | "quarterly" | "monthly" | "single";
export type BenefitStatus = "covered" | "optional" | "not_covered";
export interface PolicyBenefit {
  key: string; status: BenefitStatus; limit: string | null; citation: Citation | null; note: string | null; last_used: string | null;
}
export interface BenefitInfo { key: string; name: string; what: string; how_to_use: string; resets_yearly: boolean }

export type Tone = "bad" | "warn" | "info" | "good";
export interface Note { level: Tone; text: string; rule_ids: string[] }

export interface RenewalStatus {
  status: "unknown" | "active" | "due_soon" | "grace" | "lapsed";
  renew_by: string | null; grace_until: string | null; days_left: number | null; headline: string;
  at_stake: string[]; notes: Note[]; unused_benefits: string[]; premium_check: Note | null;
}

// ---------------------------------------------------------------- home alerts and post-hospitalisation bills

export interface Alert { level: Tone; title: string; text: string; tab: "policies" | "complaints" | "bill" }

export interface PostHospBill { on: string; description: string; amount: number }
export interface PostHospData { title: string; discharge_date: string; post_days: number; bills: PostHospBill[] }
export interface PostHospTracker extends PostHospData {
  id: number; window_ends: string; days_left: number; status: "open" | "closing" | "closed";
  claimable: number; outside: string[]; next_step: string;
}

// ---------------------------------------------------------------- policy rules, eligibility, changes

export interface RulebookItem { title: string; value: string; meaning: string; status: "ok" | "warn" | "info"; rule_ids: string[] }
export interface RulebookSection { key: string; title: string; items: RulebookItem[] }
export interface Rulebook { policy_name: string; summary: string; sections: RulebookSection[] }

export interface EligibilityFacts {
  admission_date: string; diagnosis: string; is_accident: boolean; is_pre_existing: boolean | null;
  condition_since: string | null; member: string | null;
  patient_age: number | null; stay_hours: number | null; is_day_care: boolean; si_already_used: number;
  estimated_bill: number | null;
}
export interface EligibilityInput extends EligibilityFacts { terms: PolicyTerms }
export interface Condition { name: string; status: "pass" | "fail" | "check"; explanation: string; rule_ids: string[] }
export interface EligibilityResult {
  verdict: "eligible" | "not_eligible" | "check"; headline: string; conditions: Condition[]; cover_usable: number;
  payout: ClaimResult | null;
  version_note: string;
}

export interface ChangeScenario {
  diagnosis: string; is_pre_existing: boolean | null; is_accident: boolean; patient_age: number | null;
  for_new_member: boolean; condition_since: string | null; bill_amount: number; room_days: number; room_rent_per_day: number;
  medicines_and_tests: number; admission_date: string | null;
}
export interface ChangeInput { terms: PolicyTerms; new_terms: PolicyTerms; on: string; via: ChangeVia; scenario: ChangeScenario }
export interface TermChange {
  field: string; label: string; before: string; after: string; effect: "better" | "worse" | "neutral";
  explanation: string; rule_ids: string[];
}
export interface LayerStatus {
  label: string; amount: number; since: string | null; initial_until: string | null; specific_until: string | null;
  ped_until: string | null;
}
export interface PayoutPoint { admission_date: string; label: string; before: number; after: number; after_blocked: boolean; note: string }
export interface ChangeResult {
  summary: string; new_terms: PolicyTerms; changes: TermChange[]; layers: LayerStatus[]; timeline: PayoutPoint[];
  before: ClaimResult; after: ClaimResult; notes: Note[];
}

// ---------------------------------------------------------------- insurer plans, premiums, endorsements

export interface AgeBand { max_age: number; premium: number }
export interface SiFactor { sum_insured: number; factor: number }
export interface AddOn { key: string; name: string; loading_percent: number; what: string }
export interface UnderwritingRule { keywords: string[]; label: string; action: "accept" | "load" | "decline"; loading_percent: number }
export interface Plan {
  id: string; name: string; insurer: string; description: string; terms: PolicyTerms; base_sum_insured: number;
  sums_insured: number[]; age_bands: AgeBand[]; si_factors: SiFactor[]; zone_factors: Record<Zone, number>;
  extra_member_percent: number; copay_discounts: Record<string, number>; addons: AddOn[]; underwriting: UnderwritingRule[];
  max_entry_age: number; medical_tests_from_age: number; min_entry_age_days: number; min_entry_age: number;
}
export interface QuoteInput { members: Member[]; sum_insured: number; zone: Zone; copay_percent: number; addons: string[]; on: string }
export interface PremiumStep { name: string; detail: string; amount: number; rule_ids: string[] }
export type UwDecision = "accept" | "load" | "decline" | "refer";
export interface MemberQuote { name: string; age: number; band: string; premium: number; loading_percent: number; decision: UwDecision; notes: string[] }
export interface Quote {
  plan_id: string; plan_name: string; sum_insured: number; zone: Zone; members: MemberQuote[]; steps: PremiumStep[];
  net_premium: number; gst_percent: number; gst: number; total_premium: number; decision: "accept" | "refer" | "decline";
  notes: Note[]; terms: PolicyTerms;
}
export interface BuyInput extends QuoteInput { policy_name: string }
export interface BuyResult { policy: SavedPolicy; quote: Quote; document: string }

export interface EndorsementRequest {
  on: string; via: ChangeVia; sum_insured: number | null; add_members: Member[]; remove_members: string[];
  zone: Zone | null; copay_percent: number | null; addons: string[] | null;
  new_conditions: Record<string, MemberCondition[]>; claims_last_year: number; new_terms: PolicyTerms | null;
  scenario: ChangeScenario;
}
export interface PremiumChange { reason: string; change: number; rule_ids: string[] }
export interface UnderwritingDecision { member: string; applies_to: string; decision: UwDecision; explanation: string; rule_ids: string[] }
export interface EndorsementResult {
  number: string; effective: string; approved: boolean; summary: string; new_terms: PolicyTerms;
  old_premium: number | null; new_premium: number | null; premium_changes: PremiumChange[]; premium_due_now: number | null;
  underwriting: UnderwritingDecision[]; change: ChangeResult; document: string;
}
export interface EndorseSaved { policy: SavedPolicy; endorsement: EndorsementResult; version: number }
export interface PolicyVersion {
  version: number; effective_from: string; kind: "issued" | "endorsement" | "saved"; terms: PolicyTerms;
  premium: number | null; document: string; created_at: string;
}

export interface AdequacyInput {
  terms: PolicyTerms; on: string; room_rent_per_day: number; major_treatment_cost: number;
  medical_inflation_percent: number; years_ahead: number;
}
export interface AdequacyCheck { name: string; status: "ok" | "warn" | "bad"; explanation: string; rule_ids: string[] }
export interface AdequacyResult {
  verdict: "adequate" | "underinsured"; headline: string; checks: AdequacyCheck[]; recommended_sum_insured: number;
  room_cut_example: ClaimResult | null; notes: Note[];
}

export interface JourneyStep { stage: string; title: string; text: string; facts: [string, string][]; tone: Tone; rule_ids: string[] }
export interface Journey { title: string; steps: JourneyStep[] }

// ---------------------------------------------------------------- settlement audit

export interface SettlementDeduction { description: string; billed: number | null; amount: number; reason: string }
export interface ParsedSettlement {
  claimed_amount: number | null; paid_amount: number | null; claim_number: string; deductions: SettlementDeduction[];
  skipped: string[]; warnings: string[];
}
export interface SettlementAuditInput {
  terms: PolicyTerms; claim: ClaimInput; paid_amount: number; claimed_amount: number | null; deductions: SettlementDeduction[];
}
export interface DeductionCheck {
  description: string; reason: string; amount: number; lines: string[]; code: string; label: string; verdict: Verdict;
  allowed: number | null; at_stake: number; explanation: string; what_to_do: string; rule_ids: string[];
}
export interface SettlementAudit {
  expected: ClaimResult; claimed: number; paid: number; shortfall: number; listed: number; unexplained: number;
  likely_wrong: number; questionable: number; checks: DeductionCheck[]; notes: Note[]; summary: string; analysis: AnalysisResult;
}

// ---------------------------------------------------------------- disclosure check

export type HealthFactKind = "condition" | "medicine" | "test" | "hospitalisation" | "surgery" | "habit";
export interface HealthFact { kind: HealthFactKind; name: string; since: string | null; ongoing: boolean }
export interface DisclosurePerson { name: string; relation: Relation; birth_date: string; facts: HealthFact[] }
export interface DisclosureInput {
  people: DisclosurePerson[]; start_date: string; via: "new" | "port"; continuous_since: string | null; plan_id: string | null;
}
export interface FactAdvice {
  person: string; kind: HealthFactKind; name: string; since: string | null; declare: "must" | "should";
  pre_existing: boolean | null; condition: string | null; explanation: string; rule_ids: string[];
}
export interface PersonDecision {
  person: string; age: number; decision: "accept" | "load" | "refer" | "decline"; loading_percent: number; notes: string[];
}
export interface DisclosureResult {
  advice: FactAdvice[]; warnings: Note[]; decisions: PersonDecision[]; plan_name: string | null; lookback_months: number;
  lookback_from: string; ped_covered_from: string | null; moratorium_from: string | null; moratorium_note: string;
  checklist: string[]; record: string; record_hash: string;
}

// ---------------------------------------------------------------- cover continuity

export type ContinuityEvent = "leaving_job" | "retiring" | "porting";
export interface ContinuityInput {
  event: ContinuityEvent; on: string; cover_ends: string; cover_since: string | null; cover_sum_insured: number;
  /** Members with their illnesses, or `family` with health facts (judged by the disclosure rules). */
  people?: Member[]; family?: DisclosurePerson[]; plan_id: string; sum_insured: number; zone: Zone;
}
export interface WaitDate { label: string; covered_from: string; gap: boolean }
export interface ContinuityOption {
  key: "convert" | "buy_now" | "buy_after" | "port"; title: string; start: string; premium: number | null;
  decision: "accept" | "refer" | "decline" | null; waits: WaitDate[]; uncovered: string[]; tone: Tone; points: string[];
  rule_ids: string[];
}
export interface ContinuityResult {
  headline: string; days_left: number; plan_name: string; options: ContinuityOption[]; best: string; checklist: string[];
  notes: Note[];
}
