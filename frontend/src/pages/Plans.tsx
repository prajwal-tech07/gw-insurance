import { useEffect, useState } from "react";
import { api } from "../api";
import { cleanMembers, MembersEditor, newMember } from "../components/MembersEditor";
import { TermsEditor } from "../components/TermsEditor";
import { Badge, Card, Disclaimer, ErrorBox, Field, Notice, RuleRefs, Spinner } from "../components/ui";
import { inr, num, today } from "../format";
import { useApp } from "../state";
import type { BuyResult, Member, Plan, Quote, Rulebook, UnderwritingRule, Zone } from "../types";
import { RulebookView } from "./PolicyRules";


const ZONES: { id: Zone; label: string }[] = [
  { id: "A", label: "Zone A: metro cities (Delhi NCR, Mumbai, Bengaluru, Chennai, Kolkata, Hyderabad...)" },
  { id: "B", label: "Zone B: other large cities" },
  { id: "C", label: "Zone C: rest of India" },
];

const decisionTone = { accept: "good", load: "warn", refer: "warn", decline: "bad" } as const;
const decisionText = { accept: "Accepted", load: "Accepted with loading", refer: "Insurer review", decline: "Declined" } as const;

// ---------------------------------------------------------------- insurer side

function PlanEditor({ plan, onSaved, onDeleted }: { plan: Plan; onSaved: (p: Plan) => void; onDeleted: () => void }) {
  const [draft, setDraft] = useState<Plan>(plan);
  const [book, setBook] = useState<Rulebook | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  useEffect(() => { setDraft(plan); setBook(null); }, [plan]);
  useEffect(() => setSaved(null), [plan.id]);

  const set = <K extends keyof Plan>(k: K, v: Plan[K]) => { setDraft({ ...draft, [k]: v }); setSaved(null); };
  const setUw = (i: number, patch: Partial<UnderwritingRule>) => set("underwriting", draft.underwriting.map((u, j) => (j === i ? { ...u, ...patch } : u)));

  async function run(fn: () => Promise<void>) {
    setBusy(true); setError(null);
    try { await fn(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  return (
    <Card title={`Plan: ${draft.name}`} actions={<Badge tone="muted">{draft.id}</Badge>}>
      <div className="grid">
        <Field label="Plan name"><input value={draft.name} onChange={(e) => set("name", e.target.value)} /></Field>
        <Field label="Sums insured offered (₹, comma separated)">
          <input value={draft.sums_insured.join(", ")}
            onChange={(e) => set("sums_insured", e.target.value.split(",").map((x) => num(x)).filter((x) => x > 0))} />
        </Field>
        <Field label="Entry age (years)" hint="Youngest and oldest age a new member can join">
          <span className="row">
            <input aria-label="Minimum entry age" type="number" min={0} value={draft.min_entry_age} onChange={(e) => set("min_entry_age", num(e.target.value))} />
            <input aria-label="Maximum entry age" type="number" min={0} value={draft.max_entry_age} onChange={(e) => set("max_entry_age", num(e.target.value))} />
          </span>
        </Field>
        <Field label="Medical tests from age"><input type="number" min={0} value={draft.medical_tests_from_age} onChange={(e) => set("medical_tests_from_age", num(e.target.value))} /></Field>
        <Field label="Each extra family member pays (% of their rate)"><input type="number" min={0} max={100} value={draft.extra_member_percent} onChange={(e) => set("extra_member_percent", num(e.target.value))} /></Field>
        {(["A", "B", "C"] as Zone[]).map((z) => (
          <Field key={z} label={`Zone ${z} factor`}>
            <input type="number" step="0.05" min={0} value={draft.zone_factors[z]} onChange={(e) => set("zone_factors", { ...draft.zone_factors, [z]: num(e.target.value) })} />
          </Field>
        ))}
      </div>
      <Field label="Description"><textarea rows={2} value={draft.description} onChange={(e) => set("description", e.target.value)} /></Field>

      <h4>Premium by age (₹ a year for {inr(draft.base_sum_insured)} of cover, zone A)</h4>
      <div className="row">
        {draft.age_bands.map((b, i) => (
          <label key={i} className="field small">
            <span className="field-label">up to {b.max_age >= 120 ? "any age" : b.max_age}</span>
            <input aria-label={`Premium up to age ${b.max_age}`} type="number" min={0} value={b.premium} style={{ width: 100 }}
              onChange={(e) => set("age_bands", draft.age_bands.map((x, j) => (j === i ? { ...x, premium: num(e.target.value) } : x)))} />
          </label>
        ))}
      </div>

      {draft.addons.length > 0 && (
        <>
          <h4>Add-ons</h4>
          <table>
            <thead><tr><th>Add-on</th><th>What it does</th><th className="num">Premium +%</th></tr></thead>
            <tbody>
              {draft.addons.map((a, i) => (
                <tr key={a.key}>
                  <td>{a.name}</td><td className="small">{a.what}</td>
                  <td className="num"><input aria-label={`${a.name} loading`} type="number" min={0} value={a.loading_percent}
                    onChange={(e) => set("addons", draft.addons.map((x, j) => (j === i ? { ...x, loading_percent: num(e.target.value) } : x)))} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      <h4>Underwriting: what happens when someone declares an illness</h4>
      <table>
        <thead><tr><th>Illness</th><th>Words that match it</th><th>Decision</th><th className="num">Loading %</th><th /></tr></thead>
        <tbody>
          {draft.underwriting.map((u, i) => (
            <tr key={i}>
              <td><input aria-label="Illness label" value={u.label} onChange={(e) => setUw(i, { label: e.target.value })} /></td>
              <td><input aria-label="Keywords" value={u.keywords.join(", ")} onChange={(e) => setUw(i, { keywords: e.target.value.split(",").map((k) => k.trim().toLowerCase()).filter(Boolean) })} /></td>
              <td>
                <select aria-label="Decision" value={u.action} onChange={(e) => setUw(i, { action: e.target.value as UnderwritingRule["action"] })}>
                  <option value="accept">Accept (pre-existing waiting applies)</option>
                  <option value="load">Accept with a premium loading</option>
                  <option value="decline">Decline</option>
                </select>
              </td>
              <td className="num"><input aria-label="Loading percent" type="number" min={0} value={u.loading_percent} disabled={u.action !== "load"} onChange={(e) => setUw(i, { loading_percent: num(e.target.value) })} /></td>
              <td><button type="button" className="secondary" onClick={() => set("underwriting", draft.underwriting.filter((_, j) => j !== i))}>Remove</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <button type="button" className="secondary" onClick={() => set("underwriting", [...draft.underwriting, { label: "", keywords: [], action: "accept", loading_percent: 0 }])}>Add an illness rule</button>

      <details>
        <summary>Cover rules: room rent, co-pay, waiting periods, exclusions, sub-limits</summary>
        <TermsEditor value={draft.terms} onChange={(v) => set("terms", v)} />
      </details>

      <div className="row">
        <button type="button" disabled={busy} onClick={() => run(async () => { const p = await api.updatePlan(draft); setSaved("Plan saved. New quotes use these rules."); onSaved(p); })}>Save plan</button>
        <button type="button" className="secondary" disabled={busy}
          onClick={() => run(async () => setBook(await api.rulebook({ ...draft.terms, sum_insured: draft.base_sum_insured })))}>View as a rulebook</button>
        <button type="button" className="secondary" disabled={busy}
          onClick={() => run(async () => { if (window.confirm(`Delete the plan ${draft.name}?`)) { await api.deletePlan(draft.id); onDeleted(); } })}>Delete plan</button>
        {busy && <Spinner />}
      </div>
      <ErrorBox error={error} />
      {saved && <Notice tone="good">{saved}</Notice>}
      {book && <RulebookView book={book} />}
    </Card>
  );
}

function InsurerDesk({ plans, reload }: { plans: Plan[]; reload: (select?: string) => Promise<void> }) {
  const [selected, setSelected] = useState<string>(plans[0]?.id ?? "");
  const [error, setError] = useState<string | null>(null);
  const plan = plans.find((p) => p.id === selected) ?? plans[0];

  async function copyPlan() {
    if (!plan) return;
    const id = `${plan.id}-copy-${Date.now().toString(36).slice(-4)}`;
    try {
      await api.createPlan({ ...plan, id, name: `${plan.name} (copy)` });
      await reload(id); setSelected(id);
    } catch (e) { setError((e as Error).message); }
  }

  return (
    <>
      <Card title="Plans this insurer sells">
        <p className="muted small">
          The insurer decides the cover (what is paid, limits, waiting periods, exclusions), the price (by age, sum
          insured, city and family size) and whom it accepts. Change a rule and every quote, purchase and claim uses it.
        </p>
        <div className="feature-grid">
          {plans.map((p) => (
            <button type="button" key={p.id} className="feature" aria-pressed={p.id === plan?.id} onClick={() => setSelected(p.id)}
              style={p.id === plan?.id ? { borderColor: "var(--primary)" } : undefined}>
              <strong>{p.name}</strong>
              <span>{p.description}</span>
              <span>From {inr(Math.min(...p.age_bands.map((b) => b.premium)))} a year · entry age {p.min_entry_age}-{p.max_entry_age}</span>
            </button>
          ))}
        </div>
        <div className="row">
          <button type="button" className="secondary" onClick={copyPlan}>Create a new plan from this one</button>
          <button type="button" className="secondary" onClick={async () => { try { await api.resetPlans(); await reload(); } catch (e) { setError((e as Error).message); } }}>Restore the example plans</button>
        </div>
        <ErrorBox error={error} />
      </Card>
      {plan && <PlanEditor plan={plan} onSaved={() => reload(plan.id)} onDeleted={() => reload()} />}
    </>
  );
}

// ---------------------------------------------------------------- customer side

function BuyDesk({ plans }: { plans: Plan[] }) {
  const { refreshPolicies, setTab } = useApp();
  const [planId, setPlanId] = useState(plans[0]?.id ?? "");
  const plan = plans.find((p) => p.id === planId) ?? plans[0];
  const [members, setMembers] = useState<Member[]>([{ ...newMember("self"), name: "Priya", birth_date: "1991-06-15" }]);
  const [si, setSi] = useState(500000);
  const [zone, setZone] = useState<Zone>("A");
  const [copay, setCopay] = useState(0);
  const [addons, setAddons] = useState<string[]>([]);
  const [start, setStart] = useState(today());
  const [name, setName] = useState("My health policy");
  const [q, setQ] = useState<Quote | null>(null);
  const [bought, setBought] = useState<BuyResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!plan) return;
    setQ(null); setBought(null); setAddons([]);
    setSi(plan.sums_insured.includes(si) ? si : plan.sums_insured[0]);
    const options = Object.keys(plan.copay_discounts).map(Number);
    setCopay(options.includes(copay) ? copay : Math.min(...options));
    setName(plan.name);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [planId]);

  const body = () => ({ members: cleanMembers(members), sum_insured: si, zone, copay_percent: copay, addons, on: start });

  async function run(fn: () => Promise<void>) {
    setBusy(true); setError(null);
    try { await fn(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  if (!plan) return null;
  return (
    <>
      <Card title="1. Who and what to insure">
        <Field label="Plan">
          <select value={planId} onChange={(e) => setPlanId(e.target.value)}>
            {plans.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </Field>
        <p className="muted small">{plan.description}</p>
        <MembersEditor value={members} onChange={(v) => { setMembers(v); setQ(null); }} addLabel="Add a family member" />
        <div className="grid">
          <Field label="Sum insured">
            <select value={si} onChange={(e) => { setSi(num(e.target.value)); setQ(null); }}>
              {plan.sums_insured.map((s) => <option key={s} value={s}>{inr(s)}</option>)}
            </select>
          </Field>
          <Field label="Where you live">
            <select value={zone} onChange={(e) => { setZone(e.target.value as Zone); setQ(null); }}>
              {ZONES.map((z) => <option key={z.id} value={z.id}>{z.label}</option>)}
            </select>
          </Field>
          <Field label="Co-pay">
            <select value={copay} onChange={(e) => { setCopay(num(e.target.value)); setQ(null); }}>
              {Object.entries(plan.copay_discounts).map(([k, d]) => <option key={k} value={k}>{k}%{d ? ` (premium -${d}%)` : ""}</option>)}
            </select>
          </Field>
          <Field label="Cover starts on"><input type="date" value={start} onChange={(e) => { setStart(e.target.value); setQ(null); }} /></Field>
          {plan.addons.map((a) => (
            <label key={a.key} className="check">
              <input type="checkbox" checked={addons.includes(a.key)}
                onChange={(e) => { setAddons(e.target.checked ? [...addons, a.key] : addons.filter((x) => x !== a.key)); setQ(null); }} />
              <span>{a.name} (+{a.loading_percent}%): {a.what}</span>
            </label>
          ))}
        </div>
        <div className="row">
          <button type="button" disabled={busy} onClick={() => run(async () => { setBought(null); setQ(await api.quote(plan.id, body())); })}>Get a quote</button>
          {busy && <Spinner />}
        </div>
        <ErrorBox error={error} />
      </Card>

      {q && (
        <Card title="2. Your quote">
          <div className="stats">
            <div className="stat stat-good"><span className="stat-label">Premium a year</span><span className="stat-value">{inr(q.total_premium)}</span></div>
            <div className="stat"><span className="stat-label">Cover</span><span className="stat-value">{inr(q.sum_insured)}</span></div>
          </div>
          <table>
            <thead><tr><th>Step</th><th>How it is worked out</th><th className="num">Premium</th></tr></thead>
            <tbody>
              {q.steps.map((s, i) => (
                <tr key={i}><td><strong>{s.name}</strong></td><td>{s.detail} <RuleRefs ids={s.rule_ids} /></td><td className="num">{inr(s.amount)}</td></tr>
              ))}
            </tbody>
          </table>
          <h4>Underwriting</h4>
          <table>
            <thead><tr><th>Member</th><th>Age band</th><th>Decision</th><th className="num">Share of premium</th><th>Notes</th></tr></thead>
            <tbody>
              {q.members.map((m) => (
                <tr key={m.name}>
                  <td>{m.name} ({m.age})</td><td>{m.band}</td>
                  <td><Badge tone={decisionTone[m.decision]}>{decisionText[m.decision]}{m.loading_percent ? ` +${m.loading_percent}%` : ""}</Badge></td>
                  <td className="num">{inr(m.premium)}</td><td className="small">{m.notes.join(" ") || "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {q.notes.map((n, i) => <Notice key={i} tone={n.level}>{n.text}</Notice>)}
          {q.decision === "accept" ? (
            <div className="row">
              <Field label="Save the policy as"><input value={name} onChange={(e) => setName(e.target.value)} /></Field>
              <button type="button" disabled={busy}
                onClick={() => run(async () => { const r = await api.buy(plan.id, { ...body(), policy_name: name }); setBought(r); await refreshPolicies(); })}>
                Buy this policy
              </button>
            </div>
          ) : <Notice tone="bad">The insurer cannot issue this policy as quoted. Change the members or the plan.</Notice>}
        </Card>
      )}

      {bought && (
        <Card title="3. Policy issued" actions={<button type="button" className="secondary" onClick={() => setTab("rules")}>See its rules, claim and change it</button>}>
          <Notice tone="good">"{bought.policy.name}" is saved in My policies as version 1. You have 30 days to review it (free look).</Notice>
          <pre className="letter">{bought.document}</pre>
        </Card>
      )}
    </>
  );
}

// ---------------------------------------------------------------- page

export function Plans() {
  const { t } = useApp();
  const [plans, setPlans] = useState<Plan[] | null>(null);
  const [side, setSide] = useState<"insurer" | "customer">("customer");
  const [error, setError] = useState<string | null>(null);

  async function reload() {
    try { setPlans(await api.plans()); } catch (e) { setError((e as Error).message); }
  }
  useEffect(() => { reload(); }, []);

  return (
    <div className="page">
      <h2>{t("title_plans")}</h2>
      <Card>
        <div className="row" role="tablist" aria-label="Who is using this page">
          <button type="button" role="tab" aria-selected={side === "customer"} className={side === "customer" ? "tab active" : "tab"} onClick={() => setSide("customer")}>Customer: get a quote and buy</button>
          <button type="button" role="tab" aria-selected={side === "insurer"} className={side === "insurer" ? "tab active" : "tab"} onClick={() => setSide("insurer")}>Insurer: define plans and prices</button>
        </div>
        <p className="small muted">The insurer and its rates are fictional examples for this demonstration; real insurers file their own with IRDAI.</p>
      </Card>
      <ErrorBox error={error} />
      {!plans && !error && <Spinner />}
      {plans && side === "insurer" && <InsurerDesk plans={plans} reload={reload} />}
      {plans && side === "customer" && <BuyDesk plans={plans} />}
      <Disclaimer />
    </div>
  );
}
