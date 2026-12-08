import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { FieldGrid, toAnswers, toRaw, type Raw } from "../components/ProductForm";
import { DecisionBadge, DocumentBox, StepsTable, decisionTone } from "../components/PricingView";
import { Badge, Card, Disclaimer, ErrorBox, Field, Notice, RuleRefs, Spinner, Stat } from "../components/ui";
import { inr, niceDate, today } from "../format";
import { useApp } from "../state";
import type {
  Answers, CustomerPolicy, FieldChange, Product, ProductEvent, UpdateAction, UpdateApplied, UpdateAssessment,
  UpdateRequest,
} from "../types";
import { EndorseForm } from "./PolicyRules";
import { LINE_ICON } from "./Products";

/** "YYYY-MM-DD" plus some days, in local time. */
export function addDays(iso: string, days: number): string {
  const d = new Date(`${iso}T00:00:00`);
  d.setDate(d.getDate() + days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** The demo answers for a change, with the dates only this policy can supply. */
function exampleFor(event: ProductEvent, policy: CustomerPolicy): Answers {
  const ex: Answers = { ...event.example };
  if (event.fields.some((f) => f.key === "new_end") && !ex.new_end && typeof policy.risk.trip_end === "string") {
    ex.new_end = addDays(policy.risk.trip_end, 7);
  }
  return ex;
}

/** The day a change takes effect by default: today, kept inside the current policy year. */
function defaultOn(policy: CustomerPolicy): string {
  const t = today();
  if (policy.line !== "travel" && t < policy.period_start) return policy.period_start;
  return t > policy.period_end ? policy.period_end : t;
}

const signed = (n: number) => (n > 0 ? `+${inr(n)}` : n < 0 ? `-${inr(-n)}` : inr(0));

function ChangesTable({ title, rows }: { title: string; rows: FieldChange[] }) {
  if (!rows.length) return null;
  return (
    <>
      <h4>{title}</h4>
      <table>
        <thead><tr><th>What</th><th>Before</th><th>After</th></tr></thead>
        <tbody>
          {rows.map((c, i) => <tr key={i}><td>{c.label}</td><td>{c.before}</td><td><strong>{c.after}</strong></td></tr>)}
        </tbody>
      </table>
    </>
  );
}

const actionHead = {
  required: "Required: the policy must change",
  recommended: "Recommended: extra cover worth adding",
  removed: "No longer needed",
  info: "Good to know",
} as const;

function Actions({ actions, onToggle, busy }: { actions: UpdateAction[]; onToggle: (a: UpdateAction) => void; busy: boolean }) {
  const kinds = (["required", "recommended", "removed", "info"] as const).filter((k) => actions.some((a) => a.kind === k));
  return (
    <>
      {kinds.map((k) => (
        <div key={k}>
          <h4>{actionHead[k]}</h4>
          <ul className="plain">
            {actions.filter((a) => a.kind === k).map((a, i) => (
              <li key={i}>
                {a.addon && (k === "recommended" || k === "removed") ? (
                  <label className="check">
                    <input type="checkbox" checked={a.chosen} disabled={busy} onChange={() => onToggle(a)} />
                    <span><strong>{a.title}</strong>: {a.why}{" "}
                      <span className="small muted">{a.chosen ? "(included)" : k === "removed" ? "(dropped)" : "(not included)"}</span>
                    </span>
                  </label>
                ) : (
                  <span><strong>{a.title}</strong>: {a.why}</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </>
  );
}

function AssessmentView({ a, onToggle, busy }: { a: UpdateAssessment; onToggle: (x: UpdateAction) => void; busy: boolean }) {
  const claim = a.claim_example;
  return (
    <>
      <Card title={<>3. What "{a.event_title}" does to policy {a.number}</>}>
        <div className="row"><DecisionBadge decision={a.decision} /> <span>{a.decision_reason}</span></div>
        <h4>How it affects the cover</h4>
        {a.impacts.map((x, i) => (
          <Notice key={i} tone={x.level}><strong>{x.title}.</strong> {x.text} <RuleRefs ids={x.rule_ids} /></Notice>
        ))}
        <Actions actions={a.actions} onToggle={onToggle} busy={busy} />
        {a.conditions.length > 0 && (
          <Notice tone="info"><strong>Conditions added to the policy:</strong> {a.conditions.join(" ")}</Notice>
        )}
      </Card>

      <Card title="The premium">
        <div className="stats">
          <Stat label="Premium for the period now" value={a.before.total} />
          <Stat label={a.new_status === "cancelled" ? "Premium after (cancelled)" : "Premium for the period after"}
            value={a.new_status === "cancelled" ? 0 : a.after.total} />
          <div className={`stat ${a.annual_change > 0 ? "stat-bad" : a.annual_change < 0 ? "stat-good" : ""}`}>
            <span className="stat-label">Change for a full period</span><span className="stat-value">{signed(a.annual_change)}</span>
          </div>
          <div className={`stat ${a.payable_now > 0 ? "stat-bad" : "stat-good"}`}>
            <span className="stat-label">{a.payable_now >= 0 ? "To pay now" : "Refunded now"}</span>
            <span className="stat-value">{inr(Math.abs(a.payable_now))}</span>
          </div>
        </div>
        <p>{a.payable_note}</p>
        <ChangesTable title="Details: before and after" rows={a.risk_changes} />
        <ChangesTable title="Cover: before and after" rows={a.cover_changes} />
        <details>
          <summary>How the new premium is worked out</summary>
          <StepsTable steps={a.after.steps} />
        </details>
        <details>
          <summary>How the premium was worked out before the change</summary>
          <StepsTable steps={a.before.steps} />
        </details>
      </Card>

      {claim && (
        <Card title={<>Why it matters: {claim.title}</>}>
          <div className="stats">
            <Stat label="The loss" value={claim.loss} />
            <Stat label="Paid without the update" value={claim.without_update} tone={claim.without_update < claim.with_update ? "bad" : undefined} />
            <Stat label="Paid with the update" value={claim.with_update} tone="good" />
          </div>
          <p>{claim.explanation}</p>
        </Card>
      )}

      <Card title="Who gains">
        <div className="three-col">
          <div><h4>The customer</h4><ul>{a.customer_gains.map((x) => <li key={x}>{x}</li>)}</ul></div>
          <div><h4>The insurer</h4><ul>{a.insurer_gains.map((x) => <li key={x}>{x}</li>)}</ul></div>
          {a.documents.length > 0 && <div><h4>Documents needed</h4><ul>{a.documents.map((x) => <li key={x}>{x}</li>)}</ul></div>}
        </div>
      </Card>
    </>
  );
}

function CustomerUpdate({ policy, product, initialEvent }: { policy: CustomerPolicy; product: Product; initialEvent?: string }) {
  const { go, refreshCustomers } = useApp();
  const [eventKey, setEventKey] = useState<string>(
    product.events.some((e) => e.key === initialEvent) ? initialEvent! : product.events[0]?.key ?? "");
  const event = product.events.find((e) => e.key === eventKey) ?? null;
  const [raw, setRaw] = useState<Raw>(() => (event ? toRaw(event.fields, exampleFor(event, policy)) : {}));
  const [on, setOn] = useState(defaultOn(policy));
  const [addons, setAddons] = useState<string[] | null>(null);
  const [assessment, setAssessment] = useState<UpdateAssessment | null>(null);
  const [applied, setApplied] = useState<UpdateApplied | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function reset() { setAssessment(null); setApplied(null); setError(null); setAddons(null); }
  function choose(e: ProductEvent) {
    setEventKey(e.key); setRaw(toRaw(e.fields, exampleFor(e, policy))); reset();
  }
  const request = (chosen: string[] | null): UpdateRequest => ({
    event: eventKey, on, inputs: event ? toAnswers(event.fields, raw) : {}, addons: chosen,
  });

  async function assess(chosen: string[] | null) {
    setBusy(true); setError(null); setApplied(null);
    try {
      setAssessment(await api.assessUpdate(policy.id, request(chosen)));
      setAddons(chosen);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function toggle(a: UpdateAction) {
    if (!assessment || !a.addon) return;
    const now = (assessment.new_cover.addons as string[] | undefined) ?? [];
    void assess(a.chosen ? now.filter((k) => k !== a.addon) : [...now, a.addon]);
  }

  async function approve() {
    setBusy(true); setError(null);
    try {
      const r = await api.applyUpdate(policy.id, request(addons));
      setApplied(r);
      await refreshCustomers();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const minOn = policy.line === "travel" ? undefined : policy.period_start;
  return (
    <>
      <Card title="2. What has changed in your life?">
        <div className="change-list" role="radiogroup" aria-label="Changes">
          {product.events.map((e) => (
            <button type="button" key={e.key} role="radio" aria-checked={e.key === eventKey}
              className={`feature ${e.key === eventKey ? "feature-active" : ""}`} onClick={() => choose(e)}>
              <strong>{e.title}</strong>
              <span>{e.what}</span>
            </button>
          ))}
        </div>
        {event && (
          <>
            <h4>{event.title}: the details</h4>
            {event.fields.length === 0 && <p className="small muted">Nothing more to fill in.</p>}
            <FieldGrid specs={event.fields} raw={raw} onChange={(r) => { setRaw(r); reset(); }} />
            <div className="grid">
              <Field label="The change takes effect on" hint={`Within the current period: ${niceDate(policy.period_start)} to ${niceDate(policy.period_end)}`}>
                <input type="date" value={on} min={minOn} max={policy.period_end} onChange={(e) => { setOn(e.target.value); reset(); }} />
              </Field>
            </div>
            <div className="row">
              <button type="button" disabled={busy} onClick={() => assess(null)}>Work out the impact</button>
              <button type="button" className="secondary" disabled={busy}
                onClick={() => { setRaw(toRaw(event.fields, exampleFor(event, policy))); reset(); }}>Use the example answers</button>
              {busy && <Spinner />}
            </div>
          </>
        )}
        <ErrorBox error={error} />
      </Card>

      {assessment && !applied && (
        <>
          <AssessmentView a={assessment} onToggle={toggle} busy={busy} />
          <Card title="4. Approve the change">
            {assessment.decision === "refer" || assessment.decision === "decline" ? (
              <Notice tone={decisionTone[assessment.decision]}>
                {assessment.decision === "refer"
                  ? "This change cannot be approved online: an underwriter must decide first. The policy stays as it is."
                  : "This change cannot be made on this policy. The policy stays as it is."}
              </Notice>
            ) : (
              <>
                <p>
                  Approving issues an endorsement: the policy becomes version {policy.version + 1} from {niceDate(assessment.effective)}.
                  Version {policy.version} is kept, and still applies to anything that happened before that date.
                </p>
                <div className="row">
                  <button type="button" disabled={busy} onClick={approve}>
                    {assessment.payable_now > 0 ? `Pay ${inr(assessment.payable_now)} and approve` : "Approve the change"}
                  </button>
                  {busy && <Spinner />}
                </div>
              </>
            )}
          </Card>
        </>
      )}

      {applied && (
        <Card title={`Endorsement ${applied.endorsement_number} issued`}>
          <Notice tone="good">
            {applied.policy.holder}'s {applied.policy.product_name} {applied.policy.number} is now version {applied.policy.version},
            from {niceDate(applied.assessment.effective)}. Premium for the period: {inr(applied.policy.premium)}
            {applied.policy.status === "cancelled" ? " (cancelled)." : "."}
          </Notice>
          <div className="row">
            <button type="button" onClick={() => go("policies", { policyId: applied.policy.id })}>See all versions</button>
            <button type="button" className="secondary" onClick={() => { reset(); }}>Make another change</button>
          </div>
          <DocumentBox text={applied.document} filename={`${applied.endorsement_number}.txt`} open />
        </Card>
      )}
    </>
  );
}

function PolicySummary({ policy }: { policy: CustomerPolicy }) {
  return (
    <Card title={<>1. {LINE_ICON[policy.line]} {policy.product_name} {policy.number}</>}
      actions={<><Badge tone={policy.status === "in_force" ? "good" : "muted"}>{policy.status === "in_force" ? "In force" : "Cancelled"}</Badge>
        <Badge tone="muted">version {policy.version}</Badge></>}>
      <div className="stats">
        <div className="stat"><span className="stat-label">Policyholder</span><span className="stat-value small-value">{policy.holder}</span></div>
        <div className="stat"><span className="stat-label">Current period</span>
          <span className="stat-value small-value">{niceDate(policy.period_start)} to {niceDate(policy.period_end)}</span></div>
        <Stat label="Premium for the period" value={policy.premium} />
        <div className="stat"><span className="stat-label">With us since</span>
          <span className="stat-value small-value">{niceDate(policy.inception)}</span></div>
      </div>
      {policy.conditions.length > 0 && <Notice tone="info">Open conditions: {policy.conditions.join(" ")}</Notice>}
    </Card>
  );
}

const SAMPLE_ORDER = ["home-shield", "car-secure", "term-life", "travel-safe", "renters-shield", "bike-secure", "accident-guard"];

export function UpdatePolicy() {
  const { t, focus, go, customers, policies, refreshCustomers } = useApp();
  const [products, setProducts] = useState<Product[]>([]);
  const [choice, setChoice] = useState<string>(
    focus.policyId ? `c${focus.policyId}` : focus.healthId ? `h${focus.healthId}` : "");
  const [busy, setBusy] = useState<string | null>(null);
  const [flash, setFlash] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { api.products().then(setProducts).catch((e) => setError((e as Error).message)); }, []);
  useEffect(() => { void refreshCustomers(); }, [refreshCustomers]);
  useEffect(() => {
    if (focus.policyId) setChoice(`c${focus.policyId}`);
    else if (focus.healthId) setChoice(`h${focus.healthId}`);
  }, [focus.policyId, focus.healthId]);
  useEffect(() => {
    if (!choice && customers.length) setChoice(`c${customers.find((c) => c.status === "in_force")?.id ?? customers[0].id}`);
  }, [choice, customers]);

  const customer = choice.startsWith("c") ? customers.find((c) => c.id === Number(choice.slice(1))) ?? null : null;
  const health = choice.startsWith("h") ? policies.find((p) => p.id === Number(choice.slice(1))) ?? null : null;
  const product = useMemo(() => products.find((p) => p.id === customer?.product_id) ?? null, [products, customer]);

  async function sample(productId: string) {
    setBusy(productId); setError(null);
    try {
      const p = await api.samplePolicy(productId);
      await refreshCustomers();
      setChoice(`c${p.id}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  const names = Object.fromEntries(products.map((p) => [p.id, p.name]));
  return (
    <div className="page">
      <h2>{t("title_update")}</h2>
      <Card>
        <p>
          Life changes: a renovated house, a new car or a CNG kit, a marriage, a child, a home loan, a new job, a longer trip.
          Tell the insurer what changed and the engine works out, step by step: how it affects the cover, what must change in
          the policy, the new premium and what is payable now (only for the days left), and the extra cover worth adding or
          no longer needed. Approve it and an endorsement is issued as a new version of the policy.
        </p>
        <div className="picker">
          <Field label="Policy to update">
            <select value={choice} onChange={(e) => { setChoice(e.target.value); setFlash(null); }}>
              <option value="">Choose a policy</option>
              {customers.length > 0 && (
                <optgroup label="Home, motor, life, accident and travel">
                  {customers.map((c) => (
                    <option key={c.id} value={`c${c.id}`}>
                      {c.number}: {c.holder}, {c.product_name}{c.status === "cancelled" ? " (cancelled)" : ""}
                    </option>
                  ))}
                </optgroup>
              )}
              {policies.length > 0 && (
                <optgroup label="Health">
                  {policies.map((p) => <option key={p.id} value={`h${p.id}`}>{p.name}</option>)}
                </optgroup>
              )}
            </select>
          </Field>
        </div>
        <div className="row">
          <span className="small muted">Or start with a sample customer who has years of history:</span>
          {SAMPLE_ORDER.map((id) => (
            <button type="button" key={id} className="secondary" disabled={busy !== null} onClick={() => sample(id)}>
              {busy === id ? "Creating..." : names[id] ?? id}
            </button>
          ))}
        </div>
        <ErrorBox error={error} />
      </Card>

      {customer && <PolicySummary policy={customer} />}
      {customer && customer.status === "cancelled" && <Notice tone="info">This policy is cancelled: it cannot be changed.</Notice>}
      {customer && customer.status === "in_force" && !product && <Spinner label="Loading the product..." />}
      {customer && customer.status === "in_force" && product && (
        <CustomerUpdate key={customer.id} policy={customer} product={product}
          initialEvent={focus.policyId === customer.id ? focus.eventKey : undefined} />
      )}

      {health && (
        <>
          {flash && (
            <Notice tone="good">
              {flash}{" "}
              <button type="button" className="link" onClick={() => go("rules", { healthId: health.id })}>See its versions</button>
            </Notice>
          )}
          <EndorseForm policy={health} initialSi={null} onSaved={(_, message) => setFlash(message)} />
        </>
      )}
      {!customer && !health && !customers.length && !policies.length && (
        <Notice tone="info">
          No policies yet. Start with a sample customer above, or{" "}
          <button type="button" className="link" onClick={() => go("products")}>buy one of our policies</button>.
        </Notice>
      )}
      <Disclaimer />
    </div>
  );
}
