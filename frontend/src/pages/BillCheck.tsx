import { useState } from "react";
import { api } from "../api";
import { ClaimBreakdown } from "../components/ClaimBreakdown";
import { ClaimDetails, defaultDetails } from "../components/ClaimDetails";
import { ItemsEditor } from "../components/ItemsEditor";
import { PostHospital } from "../components/PostHospital";
import { PolicyPicker } from "../components/PolicyPicker";
import { Badge, Card, ConsentUpload, Disclaimer, ErrorBox, Field, Notice, Spinner } from "../components/ui";
import { categoryLabel, inr, num, numOrNull } from "../format";
import { useApp } from "../state";
import type { BillItem, ClaimResult, ParsedBill, SavedPolicy } from "../types";

function ClassifiedTable({ parsed }: { parsed: ParsedBill }) {
  return (
    <table>
      <thead><tr><th>Line</th><th className="num">Amount</th><th>Detected as</th><th>IRDAI list</th></tr></thead>
      <tbody>
        {parsed.items.map((i, n) => (
          <tr key={n} className={i.needs_review ? "row-review" : ""}>
            <td>{i.description}</td>
            <td className="num">{inr(i.amount)}</td>
            <td>
              {categoryLabel[i.category]} <span className="muted small">({i.method === "rules" ? "rules" : `model ${Math.round(i.confidence * 100)}%`})</span>
              {i.needs_review && <> <Badge tone="warn">check</Badge></>}
            </td>
            <td>{i.irdai_list ? <><Badge tone="warn">List {i.irdai_list}</Badge> <span className="small">{i.matched_item}</span></> : <span className="muted">-</span>}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function BillCheck() {
  const { t } = useApp();
  const [policy, setPolicy] = useState<SavedPolicy | null>(null);
  const [details, setDetails] = useState(defaultDetails);
  const [items, setItems] = useState<BillItem[]>([]);
  const [parsed, setParsed] = useState<ParsedBill | null>(null);
  const [discount, setDiscount] = useState(0);
  const [categoryRent, setCategoryRent] = useState<number | null>(null);
  const [siUsed, setSiUsed] = useState(0);
  const [deductibleMet, setDeductibleMet] = useState(0);
  const [result, setResult] = useState<ClaimResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function applyParsed(p: ParsedBill) {
    setParsed(p);
    setItems(p.items.map((i) => ({ description: i.description, amount: i.amount })));
    setDiscount(p.discount ?? 0);
    setResult(null);
  }

  const terms = policy?.terms;
  const needsCategoryRent = terms?.room_rent.kind === "category" && !terms.room_rent_waiver;

  async function wrap(fn: () => Promise<void>) {
    setBusy(true); setError(null);
    try { await fn(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  const subsumed = result?.items.filter((i) => i.irdai_list && i.irdai_list !== "I") ?? [];

  return (
    <div className="page">
      <h2>{t("title_bill")}</h2>
      <Card title="1. The bill">
        <ConsentUpload accept=".pdf,.csv,.txt,.png,.jpg,.jpeg" label="Upload bill" busy={busy}
          onFile={(f) => wrap(async () => applyParsed(await api.parseBillFile(f)))} />
        <div className="row">
          <button type="button" className="secondary" disabled={busy}
            onClick={() => wrap(async () => applyParsed(await api.parseBillText((await api.sampleText("bill")).text)))}>
            {t("loadSample")}
          </button>
        </div>
        {busy && <Spinner />}
        {parsed?.warnings.map((w, i) => <Notice key={i} tone="warn">{w}</Notice>)}
        {parsed?.overcharges.map((o, i) => <Notice key={`o${i}`} tone="bad"><strong>Possible overcharge:</strong> {o.message}</Notice>)}
        {parsed && parsed.skipped.length > 0 && (
          <details><summary>{parsed.skipped.length} line(s) skipped (totals, headers, addresses, phone numbers)</summary>
            <ul className="small">{parsed.skipped.map((s, i) => <li key={i}>{s}</li>)}</ul>
          </details>
        )}
        {parsed && parsed.items.length > 0 && <ClassifiedTable parsed={parsed} />}
        <h4>{t("billLines")}</h4>
        <ItemsEditor items={items} onChange={(v) => { setItems(v); setResult(null); }} />
        <p className="muted small">{t("irdaiListHint")}</p>
      </Card>

      <Card title="2. Policy and stay">
        <PolicyPicker value={policy} onChange={setPolicy} />
        <ClaimDetails value={details} onChange={setDetails} />
        <div className="grid">
          <Field label={t("hospitalDiscount")} hint={t("hospitalDiscountHint")}>
            <input type="number" min={0} value={discount} onChange={(e) => { setDiscount(num(e.target.value)); setResult(null); }} />
          </Field>
          {needsCategoryRent && (
            <Field label={t("categoryRent")} hint={`${t("categoryRentHint")}${terms?.room_rent.category ? ` (${terms.room_rent.category})` : ""}`}>
              <input type="number" min={0} value={categoryRent ?? ""} onChange={(e) => { setCategoryRent(numOrNull(e.target.value)); setResult(null); }} />
            </Field>
          )}
          <Field label={t("coverUsed")} hint={t("coverUsedHint")}>
            <input type="number" min={0} value={siUsed} onChange={(e) => { setSiUsed(num(e.target.value)); setResult(null); }} />
          </Field>
          {terms?.policy_kind === "super_top_up" && (
            <Field label={t("deductibleMet")} hint={t("deductibleMetHint")}>
              <input type="number" min={0} value={deductibleMet} onChange={(e) => { setDeductibleMet(num(e.target.value)); setResult(null); }} />
            </Field>
          )}
        </div>
      </Card>

      <div className="row">
        <button type="button" disabled={busy || !items.length} onClick={() => wrap(async () => {
          if (!policy) throw new Error("Choose a policy first.");
          setResult(await api.calculate(policy.terms, {
            ...details, items: items.filter((i) => i.description.trim() && i.amount > 0),
            hospital_discount: discount,
            eligible_category_rent_per_day: needsCategoryRent ? categoryRent : null,
            si_already_used: siUsed,
            deductible_already_met: terms?.policy_kind === "super_top_up" ? deductibleMet : 0,
          }));
        })}>{t("calculate")}</button>
      </div>
      <ErrorBox error={error} />

      {result && (
        <Card title="Result">
          {subsumed.length > 0 && (
            <Notice tone="warn">
              The hospital billed {inr(subsumed.reduce((s, i) => s + i.billed, 0))} for items that IRDAI says belong inside
              room, procedure or treatment charges ({subsumed.map((i) => i.description).join(", ")}). Ask the hospital to remove them.
            </Notice>
          )}
          <ClaimBreakdown result={result} />
        </Card>
      )}
      <PostHospital />
      <Disclaimer />
    </div>
  );
}
