import { useState } from "react";
import { api } from "../api";
import { ClaimBreakdown } from "../components/ClaimBreakdown";
import { ClaimDetails, defaultDetails, type ClaimDetailsValue } from "../components/ClaimDetails";
import { ItemsEditor } from "../components/ItemsEditor";
import { PolicyPicker } from "../components/PolicyPicker";
import { Badge, Card, ConsentUpload, Disclaimer, ErrorBox, Field, NoteList, Notice, RuleRefs, Spinner, Stat } from "../components/ui";
import { inr, num, numOrNull } from "../format";
import { useApp } from "../state";
import type { BillItem, ParsedSettlement, PolicyTerms, SavedPolicy, SettlementAudit as Audit, SettlementDeduction, Verdict } from "../types";

const verdictTone: Record<Verdict, "good" | "warn" | "bad" | "muted"> = {
  likely_wrong: "bad", questionable: "warn", valid: "good", not_sure: "muted",
};
const verdictText: Record<Verdict, string> = {
  likely_wrong: "Likely wrong", questionable: "Insurer must justify", valid: "Matches your policy", not_sure: "Check separately",
};

const blankDeduction = (): SettlementDeduction => ({ description: "", billed: null, amount: 0, reason: "" });

/** The insurer's deductions, one row each, editable. */
function DeductionsEditor({ rows, onChange }: { rows: SettlementDeduction[]; onChange: (r: SettlementDeduction[]) => void }) {
  const set = (i: number, patch: Partial<SettlementDeduction>) => onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <>
      <table>
        <thead><tr><th>Item or deduction</th><th className="num">Billed (₹)</th><th className="num">Deducted (₹)</th><th>Insurer's reason</th><th /></tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <td><input aria-label="Deduction item" value={r.description} onChange={(e) => set(i, { description: e.target.value })} /></td>
              <td><input aria-label="Billed (₹)" type="number" min={0} value={r.billed ?? ""} onChange={(e) => set(i, { billed: numOrNull(e.target.value) })} /></td>
              <td><input aria-label="Deducted (₹)" type="number" min={0} value={r.amount} onChange={(e) => set(i, { amount: num(e.target.value) })} /></td>
              <td><input aria-label="Reason" value={r.reason} onChange={(e) => set(i, { reason: e.target.value })} /></td>
              <td><button type="button" className="secondary" onClick={() => onChange(rows.filter((_, j) => j !== i))}>Remove</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <button type="button" className="secondary" onClick={() => onChange([...rows, blankDeduction()])}>Add a deduction</button>
    </>
  );
}

function AuditView({ audit, onComplain }: { audit: Audit; onComplain: () => void }) {
  const toAsk = audit.likely_wrong + audit.questionable;
  const order: Verdict[] = ["likely_wrong", "questionable", "not_sure", "valid"];
  const checks = [...audit.checks].sort((a, b) => order.indexOf(a.verdict) - order.indexOf(b.verdict));
  return (
    <>
      <Card title="The result" actions={toAsk > 0 && <button type="button" onClick={onComplain}>Write the complaint letter</button>}>
        <p><strong>{audit.summary}</strong></p>
        <div className="stats">
          <Stat label="Your policy should pay" value={audit.expected.insurer_pays} />
          <Stat label="The insurer paid" value={audit.paid} />
          <Stat label="Likely wrongly cut" value={audit.likely_wrong} tone={audit.likely_wrong > 0 ? "bad" : undefined} />
          <Stat label="Insurer must justify" value={audit.questionable} />
        </div>
        <NoteList notes={audit.notes} />
        {toAsk > 0 ? (
          <Notice tone="good">
            Ask the insurer for {inr(toAsk)}: the deductions that look wrong, and those it has not justified. Write to its grievance
            officer first (it must reply within 14 days); then IRDAI's Bima Bharosa and the Insurance Ombudsman (free).{" "}
            <RuleRefs ids={["GRV-14", "OMB-14"]} />
          </Notice>
        ) : (
          <Notice tone="good">Every deduction you entered matches your policy and IRDAI's rules.</Notice>
        )}
      </Card>
      <Card title={`Each deduction (${audit.checks.length})`}>
        <table>
          <thead><tr><th>Deduction</th><th className="num">Cut</th><th>Verdict</th><th>Why</th><th className="num">Ask back</th></tr></thead>
          <tbody>
            {checks.map((c, i) => (
              <tr key={i} className={c.verdict === "likely_wrong" ? "row-review" : ""}>
                <td>
                  <strong>{c.description}</strong>
                  {c.reason && <div className="small muted">Insurer: "{c.reason}"</div>}
                  {c.lines.length > 0 && c.lines.join(", ") !== c.description && <div className="small">Bill lines: {c.lines.join(", ")}</div>}
                </td>
                <td className="num">{inr(c.amount)}{c.allowed != null && <div className="small muted">policy allows {inr(c.allowed)}</div>}</td>
                <td><Badge tone={verdictTone[c.verdict]}>{verdictText[c.verdict]}</Badge><div className="small muted">{c.label}</div></td>
                <td>{c.explanation}<div className="small"><strong>What to do:</strong> {c.what_to_do}</div><RuleRefs ids={c.rule_ids} /></td>
                <td className="num">{c.at_stake ? inr(c.at_stake) : "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <Card>
        <details>
          <summary>How "your policy should pay" was worked out, line by line</summary>
          <ClaimBreakdown result={audit.expected} />
        </details>
      </Card>
    </>
  );
}

export function SettlementAudit() {
  const { t, setTab, setAnalysis } = useApp();
  const [items, setItems] = useState<BillItem[]>([]);
  const [discount, setDiscount] = useState(0);
  const [policy, setPolicy] = useState<SavedPolicy | null>(null);
  const [sampleTerms, setSampleTerms] = useState<PolicyTerms | null>(null);
  const [details, setDetails] = useState<ClaimDetailsValue>(defaultDetails);
  const [siUsed, setSiUsed] = useState(0);
  const [letter, setLetter] = useState("");
  const [parsed, setParsed] = useState<ParsedSettlement | null>(null);
  const [deductions, setDeductions] = useState<SettlementDeduction[]>([]);
  const [claimed, setClaimed] = useState<number | null>(null);
  const [paid, setPaid] = useState<number | null>(null);
  const [audit, setAudit] = useState<Audit | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const terms = policy?.terms ?? sampleTerms;

  async function wrap(fn: () => Promise<void>) {
    setBusy(true); setError(null);
    try { await fn(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  function applySettlement(p: ParsedSettlement) {
    setParsed(p);
    setDeductions(p.deductions);
    if (p.claimed_amount != null) setClaimed(p.claimed_amount);
    if (p.paid_amount != null) setPaid(p.paid_amount);
    setAudit(null);
  }

  async function readLetter(text: string) {
    setLetter(text);
    applySettlement(await api.parseSettlement(text));
  }

  async function loadSample() {
    const [bill, sample, settlement] = await Promise.all([
      api.sampleText("bill").then((s) => api.parseBillText(s.text)), api.samplePolicyTerms(), api.sampleText("settlement"),
    ]);
    setItems(bill.items.map((i) => ({ description: i.description, amount: i.amount })));
    setDiscount(bill.discount ?? 0);
    setPolicy(null);
    setSampleTerms(sample);
    setDetails({ ...defaultDetails(), admission_date: "2026-09-11", patient_age: 45, diagnosis: "appendicitis", room_days: 3 });
    await readLetter(settlement.text);
  }

  async function run() {
    if (!terms) throw new Error("Choose the policy the claim was made under.");
    const lines = items.filter((i) => i.description.trim() && i.amount > 0);
    if (!lines.length) throw new Error("Add the hospital bill lines first, so each deduction can be checked.");
    if (paid == null) throw new Error("Enter the amount the insurer paid.");
    setAudit(await api.auditSettlement({
      terms, paid_amount: paid, claimed_amount: claimed,
      deductions: deductions.filter((d) => d.amount > 0),
      claim: { ...details, items: lines, hospital_discount: discount, si_already_used: siUsed, deductible_already_met: 0,
        eligible_category_rent_per_day: null },
    }));
  }

  function complain() {
    if (!audit) return;
    setAnalysis({
      result: audit.analysis, claimedAmount: audit.claimed, settledAmount: audit.paid, admissionDate: details.admission_date || null,
      policy: policy ?? (sampleTerms ? { id: 0, name: sampleTerms.policy_name, terms: sampleTerms, created_at: "", updated_at: "" } : null),
      disputedAmount: Math.round(audit.likely_wrong + audit.questionable), source: "audit",
    });
    setTab("complaints");
  }

  return (
    <div className="page">
      <h2>{t("title_audit")}</h2>
      <Notice tone="info">
        Many claims are paid only in part, and settlement letters rarely show the working. Enter the hospital bill, your policy and
        the insurer's deductions: each deduction is checked against your policy's limits and IRDAI's rules, and you get the amount
        to ask back, with a letter.
      </Notice>
      <div className="row">
        <button type="button" className="secondary" disabled={busy} onClick={() => wrap(loadSample)}>Try the full sample (bill, policy and settlement letter)</button>
        {busy && <Spinner />}
      </div>

      <Card title="1. The hospital bill">
        <ConsentUpload accept=".pdf,.csv,.txt,.png,.jpg,.jpeg" label="Upload the final bill" busy={busy}
          onFile={(f) => wrap(async () => {
            const b = await api.parseBillFile(f);
            setItems(b.items.map((i) => ({ description: i.description, amount: i.amount })));
            setDiscount(b.discount ?? 0); setAudit(null);
          })} />
        <ItemsEditor items={items} onChange={(v) => { setItems(v); setAudit(null); }} />
        <Field label={t("hospitalDiscount")} hint={t("hospitalDiscountHint")}>
          <input type="number" min={0} value={discount} onChange={(e) => { setDiscount(num(e.target.value)); setAudit(null); }} />
        </Field>
      </Card>

      <Card title="2. The policy and the stay">
        {sampleTerms && !policy && <Notice tone="info">Using the sample policy: {sampleTerms.policy_name}. Choose a saved policy below to use yours.</Notice>}
        <PolicyPicker value={policy} onChange={(p) => { setPolicy(p); if (p) setSampleTerms(null); setAudit(null); }} label="Policy the claim was made under" />
        <ClaimDetails value={details} onChange={(v) => { setDetails(v); setAudit(null); }} />
        <Field label={t("coverUsed")} hint={t("coverUsedHint")}>
          <input type="number" min={0} value={siUsed} onChange={(e) => { setSiUsed(num(e.target.value)); setAudit(null); }} />
        </Field>
      </Card>

      <Card title="3. What the insurer paid and deducted">
        <ConsentUpload accept=".pdf,.txt,.png,.jpg,.jpeg" label="Upload the settlement letter" busy={busy}
          onFile={(f) => wrap(async () => readLetter((await api.readLetter(f)).text))} />
        <Field label="Or paste the settlement letter or deduction sheet">
          <textarea rows={6} value={letter} onChange={(e) => setLetter(e.target.value)} placeholder="Claimed amount, approved amount and the deduction details" />
        </Field>
        <div className="row">
          <button type="button" className="secondary" disabled={busy || letter.trim().length < 10} onClick={() => wrap(() => readLetter(letter))}>Read the deductions</button>
        </div>
        {parsed?.warnings.map((w, i) => <Notice key={i} tone="warn">{w}</Notice>)}
        <div className="grid">
          <Field label="Amount claimed (₹)"><input type="number" min={0} value={claimed ?? ""} onChange={(e) => { setClaimed(numOrNull(e.target.value)); setAudit(null); }} /></Field>
          <Field label="Amount the insurer paid (₹)"><input type="number" min={0} value={paid ?? ""} onChange={(e) => { setPaid(numOrNull(e.target.value)); setAudit(null); }} /></Field>
        </div>
        <h4>Deductions (you can edit)</h4>
        <DeductionsEditor rows={deductions} onChange={(r) => { setDeductions(r); setAudit(null); }} />
      </Card>

      <div className="row">
        <button type="button" disabled={busy} onClick={() => wrap(run)}>Audit the settlement</button>
      </div>
      <ErrorBox error={error} />
      {audit && <AuditView audit={audit} onComplain={complain} />}
      <Disclaimer />
    </div>
  );
}
