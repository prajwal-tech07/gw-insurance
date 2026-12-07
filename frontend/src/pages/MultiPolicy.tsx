import { useState } from "react";
import { api } from "../api";
import { ClaimDetails, defaultDetails } from "../components/ClaimDetails";
import { ItemsEditor } from "../components/ItemsEditor";
import { Badge, Card, Disclaimer, ErrorBox, Field, Notice, RuleRefs, Spinner } from "../components/ui";
import { inr, num, numOrNull } from "../format";
import { useApp } from "../state";
import type { BillItem, OptimizeResult, PolicyTerms } from "../types";

const isCategory = (terms: PolicyTerms) => terms.room_rent.kind === "category" && !terms.room_rent_waiver;

interface Pick { selected: boolean; siUsed: number; deductibleMet: number; categoryRent: number | null }

export function MultiPolicy() {
  const { policies, setTab, t } = useApp();
  const [picks, setPicks] = useState<Record<number, Pick>>({});
  const [details, setDetails] = useState(() => ({ ...defaultDetails(), room_days: 0 }));
  const [items, setItems] = useState<BillItem[]>([{ description: "Surgery charges", amount: 350000 }]);
  const [discount, setDiscount] = useState(0);
  const [result, setResult] = useState<OptimizeResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const pick = (id: number): Pick => picks[id] ?? { selected: false, siUsed: 0, deductibleMet: 0, categoryRent: null };
  const setPick = (id: number, patch: Partial<Pick>) => setPicks({ ...picks, [id]: { ...pick(id), ...patch } });
  const chosen = policies.filter((p) => pick(p.id).selected);

  async function run() {
    setBusy(true); setError(null);
    try {
      if (chosen.length < 2) throw new Error("Choose at least two policies.");
      if (chosen.length > 5) throw new Error("Choose at most five policies.");
      setResult(await api.optimize(
        chosen.map((p) => ({
          label: p.name, terms: p.terms, si_already_used: pick(p.id).siUsed,
          deductible_already_met: p.terms.policy_kind === "super_top_up" ? pick(p.id).deductibleMet : 0,
          eligible_category_rent_per_day: isCategory(p.terms) ? pick(p.id).categoryRent : null,
        })),
        { ...details, eligible_category_rent_per_day: null, si_already_used: 0, deductible_already_met: 0, hospital_discount: discount, items },
      ));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page">
      <h2>{t("title_multi")}</h2>
      <Card title={t("choosePolicies")}>
        {policies.length < 2 && (
          <Notice tone="warn">Save at least two policies first (e.g. company policy and personal policy).{" "}
            <button type="button" className="link" onClick={() => setTab("policies")}>Go to My policies</button></Notice>
        )}
        <table>
          <thead><tr><th /><th>Policy</th><th>Type</th><th className="num">Cover</th><th className="num">Used this year (₹)</th><th className="num">Deductible already met (₹)</th><th className="num">Category room rent/day (₹)</th><th className="num">Bonus at risk</th></tr></thead>
          <tbody>
            {policies.map((p) => (
              <tr key={p.id}>
                <td><input type="checkbox" aria-label={`Use ${p.name}`} checked={pick(p.id).selected} onChange={(e) => setPick(p.id, { selected: e.target.checked })} /></td>
                <td>{p.name}</td>
                <td>{p.terms.policy_kind.replace(/_/g, " ")}</td>
                <td className="num">{inr(p.terms.sum_insured + p.terms.cumulative_bonus_amount)}</td>
                <td className="num"><input type="number" min={0} aria-label="Cover used this year" value={pick(p.id).siUsed} onChange={(e) => setPick(p.id, { siUsed: num(e.target.value) })} /></td>
                <td className="num">
                  {p.terms.policy_kind === "super_top_up"
                    ? <input type="number" min={0} aria-label="Deductible already met" value={pick(p.id).deductibleMet} onChange={(e) => setPick(p.id, { deductibleMet: num(e.target.value) })} />
                    : <span className="muted">-</span>}
                </td>
                <td className="num">
                  {isCategory(p.terms)
                    ? <input type="number" min={0} aria-label="Daily rent of the room category this policy allows" title={p.terms.room_rent.category ?? undefined}
                        value={pick(p.id).categoryRent ?? ""} onChange={(e) => setPick(p.id, { categoryRent: numOrNull(e.target.value) })} />
                    : <span className="muted">-</span>}
                </td>
                <td className="num">{inr(p.terms.no_claim_bonus_at_risk)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="muted small">Set the "no-claim bonus you would lose" for each policy in My policies. For a policy whose room limit
          is a category (e.g. "single private room"), enter the hospital's daily rent for that room.</p>
      </Card>

      <Card title={t("theHospitalBill")}>
        <ClaimDetails value={details} onChange={setDetails} />
        <ItemsEditor items={items} onChange={setItems} />
        <Field label={t("hospitalDiscount")} hint={t("hospitalDiscountHint")}>
          <input type="number" min={0} value={discount} onChange={(e) => setDiscount(num(e.target.value))} />
        </Field>
      </Card>

      <div className="row"><button type="button" onClick={run} disabled={busy}>{t("findBestOrder")}</button>{busy && <Spinner />}</div>
      <ErrorBox error={error} />

      {result && (
        <>
          <Card title={t("bestOrder")}>
            <ol>{result.best.payouts.map((p) => <li key={p.label}><strong>{p.label}</strong> pays {inr(p.pays)}{p.bonus_lost > 0 && <> (bonus lost {inr(p.bonus_lost)})</>}</li>)}</ol>
            {result.explanation.map((e, i) => <p key={i}>{e}</p>)}
            <RuleRefs ids={result.rule_ids} />
          </Card>
          <Card title={t("everyOrder")}>
            <table>
              <thead><tr><th>Order</th><th className="num">Insurers pay</th><th className="num">You pay</th><th className="num">Bonus lost</th></tr></thead>
              <tbody>
                {result.all_orders.map((o, i) => (
                  <tr key={o.order.join(">")} className={i === 0 ? "row-best" : ""}>
                    <td>{o.order.join(" → ")} {i === 0 && <Badge tone="good">Best</Badge>}</td>
                    <td className="num">{inr(o.total_paid)}</td>
                    <td className="num">{inr(o.out_of_pocket)}</td>
                    <td className="num">{inr(o.bonus_lost)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </>
      )}
      <Disclaimer />
    </div>
  );
}
