import { inr, niceDate } from "../format";
import type { Decision, PremiumStep, Pricing, SumLine } from "../types";
import { Badge, DownloadButton, NoteList, Notice, RuleRefs } from "./ui";

export const decisionTone = { accept: "good", inspect: "info", refer: "warn", decline: "bad" } as const;
export const decisionText: Record<Decision, string> = {
  accept: "Approved", inspect: "Approved, subject to a check", refer: "Needs an underwriter", decline: "Declined",
};

export function DecisionBadge({ decision }: { decision: Decision }) {
  return <Badge tone={decisionTone[decision]}>{decisionText[decision]}</Badge>;
}

/** An amount in its own unit: rupees, US dollars or days. */
export function amount(s: SumLine): string {
  if (s.unit === "usd") return `USD ${Math.round(s.amount).toLocaleString("en-US")}`;
  if (s.unit === "days") return `${Math.round(s.amount)} day${Math.round(s.amount) === 1 ? "" : "s"}`;
  return inr(s.amount);
}

export function SumsTable({ sums }: { sums: SumLine[] }) {
  if (!sums.length) return null;
  return (
    <table>
      <thead><tr><th>Cover</th><th className="num">Amount</th><th>Note</th></tr></thead>
      <tbody>
        {sums.map((s, i) => (
          <tr key={i}><td>{s.label}</td><td className="num">{amount(s)}</td><td className="small muted">{s.note}</td></tr>
        ))}
      </tbody>
    </table>
  );
}

/** Every step of the premium, with the running amount: the code calculates, nothing is hidden. */
export function StepsTable({ steps }: { steps: PremiumStep[] }) {
  return (
    <table>
      <thead><tr><th>Step</th><th>How</th><th className="num">Premium so far</th></tr></thead>
      <tbody>
        {steps.map((s, i) => (
          <tr key={i}>
            <td>{s.name}</td>
            <td className="small">{s.detail} <RuleRefs ids={s.rule_ids} /></td>
            <td className="num">{inr(s.amount)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** The premium, the cover it buys and the underwriting decision. */
export function PricingView({ pricing, showSteps = true }: { pricing: Pricing; showSteps?: boolean }) {
  return (
    <>
      <div className="row">
        <DecisionBadge decision={pricing.decision} />
        <span className="small muted">Cover {niceDate(pricing.period_start)} to {niceDate(pricing.period_end)}</span>
      </div>
      {pricing.reasons.map((r, i) => (
        <Notice key={i} tone={decisionTone[r.level] === "good" ? "info" : decisionTone[r.level]}>{r.text}</Notice>
      ))}
      <div className="stats">
        <div className="stat"><span className="stat-label">Premium before GST</span><span className="stat-value">{inr(pricing.net)}</span></div>
        <div className="stat"><span className="stat-label">GST ({pricing.gst_percent}%)</span><span className="stat-value">{inr(pricing.gst)}</span></div>
        <div className="stat stat-good"><span className="stat-label">Total for the period</span><span className="stat-value">{inr(pricing.total)}</span></div>
      </div>
      <SumsTable sums={pricing.sums} />
      {showSteps && (
        <details>
          <summary>How the premium is worked out ({pricing.steps.length} steps)</summary>
          <StepsTable steps={pricing.steps} />
        </details>
      )}
      <NoteList notes={pricing.notes} />
    </>
  );
}

/** A policy document (schedule, endorsement, renewal), shown as text with a download. */
export function DocumentBox({ text, filename, open = false }: { text: string; filename: string; open?: boolean }) {
  return (
    <details open={open}>
      <summary>Document: {filename.replace(/\.txt$/, "")}</summary>
      <pre className="letter">{text}</pre>
      <div className="row"><DownloadButton text={text} filename={filename} label="Download" /></div>
    </details>
  );
}
