import type {
  AdequacyInput, AdequacyResult, Alert, Book, BuyInput, BuyResult, ChangeInput, ChangeResult, ContinuityInput,
  ContinuityResult, CustomerPolicy, CustomerVersion, DisclosureInput, DisclosureResult, EligibilityFacts, EligibilityInput,
  EligibilityResult, EndorseSaved, EndorsementRequest, EndorsementResult, Health, IssuedPolicy, Journey, Plan, PolicyTerms,
  PolicyVersion, Pricing, Product, ProductQuoteInput, Quote, QuoteInput, RenewalResult, Rule, Rulebook, SavedPolicy, Story,
  UpdateApplied, UpdateAssessment, UpdateRequest,
} from "./types";

export class ApiError extends Error {
  constructor(message: string, readonly status = 0) {
    super(message);
  }
}

function message(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => (typeof d === "object" && d && "msg" in d ? `${(d as { loc?: unknown[] }).loc?.slice(1).join(".") ?? ""} ${(d as { msg: string }).msg}` : String(d)))
      .join("; ");
  }
  return "Something went wrong.";
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, init);
  } catch {
    throw new ApiError("Cannot reach the ClaimSaathi server. Is the backend running?");
  }
  if (!res.ok) {
    let detail: unknown = res.statusText;
    try {
      detail = (await res.json()).detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(message(detail), res.status);
  }
  return res.json() as Promise<T>;
}

/** Hand the browser a file to save. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const get = <T>(path: string) => request<T>(path);
const send = <T>(method: string, path: string, body: unknown) =>
  request<T>(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const api = {
  health: () => get<Health>("/api/health"),
  rules: () => get<Rule[]>("/api/rules"),
  alerts: () => get<Alert[]>("/api/alerts"),

  // the insurer's products, customers' policies and their updates
  products: () => get<Product[]>("/api/products"),
  product: (id: string) => get<Product>(`/api/products/${id}`),
  productQuote: (id: string, body: ProductQuoteInput) => send<Pricing>("POST", `/api/products/${id}/quote`, body),
  productBuy: (id: string, body: ProductQuoteInput) => send<IssuedPolicy>("POST", `/api/products/${id}/buy`, body),
  customerPolicies: () => get<CustomerPolicy[]>("/api/customer-policies"),
  customerPolicy: (id: number) => get<CustomerPolicy>(`/api/customer-policies/${id}`),
  samplePolicy: (productId: string) => send<CustomerPolicy>("POST", "/api/customer-policies/sample", { product_id: productId }),
  deleteCustomerPolicy: (id: number) => send<{ deleted: number }>("DELETE", `/api/customer-policies/${id}`, {}),
  customerVersions: (id: number) => get<CustomerVersion[]>(`/api/customer-policies/${id}/versions`),
  assessUpdate: (id: number, body: UpdateRequest) => send<UpdateAssessment>("POST", `/api/customer-policies/${id}/assess`, body),
  applyUpdate: (id: number, body: UpdateRequest) => send<UpdateApplied>("POST", `/api/customer-policies/${id}/apply`, body),
  renew: (id: number, claimed: boolean, preview: boolean) =>
    send<RenewalResult>("POST", `/api/customer-policies/${id}/renew`, { claimed, preview }),
  book: () => get<Book>("/api/book"),
  renovationStory: () => get<Story>("/api/stories/home-renovation"),

  // health policies
  listPolicies: () => get<SavedPolicy[]>("/api/policies"),
  deletePolicy: (id: number) => send<{ deleted: number }>("DELETE", `/api/policies/${id}`, {}),
  rulebook: (terms: PolicyTerms) => send<Rulebook>("POST", "/api/policy/rulebook", terms),
  eligibility: (body: EligibilityInput) => send<EligibilityResult>("POST", "/api/policy/eligibility", body),
  policyChange: (body: ChangeInput) => send<ChangeResult>("POST", "/api/policy/change", body),
  adequacy: (body: AdequacyInput) => send<AdequacyResult>("POST", "/api/policy/adequacy", body),
  endorsePreview: (terms: PolicyTerms, request: EndorsementRequest) =>
    send<EndorsementResult>("POST", "/api/policy/endorse", { terms, request }),
  endorseSaved: (id: number, request: EndorsementRequest) => send<EndorseSaved>("POST", `/api/policies/${id}/endorse`, request),
  versions: (id: number) => get<PolicyVersion[]>(`/api/policies/${id}/versions`),
  savedEligibility: (id: number, facts: EligibilityFacts) =>
    send<EligibilityResult>("POST", `/api/policies/${id}/eligibility`, facts),

  // health plans (the insurer defines them; customers buy them)
  plans: () => get<Plan[]>("/api/plans"),
  createPlan: (plan: Plan) => send<Plan>("POST", "/api/plans", plan),
  updatePlan: (plan: Plan) => send<Plan>("PUT", `/api/plans/${plan.id}`, plan),
  deletePlan: (id: string) => send<{ deleted: string }>("DELETE", `/api/plans/${id}`, {}),
  resetPlans: () => send<Plan[]>("POST", "/api/plans/reset", {}),
  quote: (planId: string, body: QuoteInput) => send<Quote>("POST", `/api/plans/${planId}/quote`, body),
  buy: (planId: string, body: BuyInput) => send<BuyResult>("POST", `/api/plans/${planId}/buy`, body),
  journey: (planId: string) => get<Journey>(`/api/plans/${planId}/journey`),

  // protect your cover
  disclosure: (body: DisclosureInput) => send<DisclosureResult>("POST", "/api/disclosure", body),
  continuity: (body: ContinuityInput) => send<ContinuityResult>("POST", "/api/continuity", body),
};
