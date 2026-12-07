import { useEffect, useState } from "react";
import { api } from "../api";
import { inr, niceDate, pct } from "../format";
import { useApp } from "../state";
import type { Case, PrecedentSearchResult } from "../types";
import { Badge, ErrorBox, Field, Notice, Spinner } from "./ui";

const outcomeTone = { policyholder: "good", insurer: "bad", partly: "warn" } as const;
const outcomeText = { policyholder: "Policyholder won", insurer: "Insurer won", partly: "Partly allowed" } as const;

export function CaseCard({ c, score }: { c: Case; score?: number }) {
  return (
    <article className="case">
      <header>
        <Badge tone={outcomeTone[c.outcome]}>{outcomeText[c.outcome]}</Badge>{" "}
        <strong>{c.title}</strong>
        {score != null && <span className="muted small"> · match {Math.round(score * 100)}%</span>}
      </header>
      <p className="small muted">
        {c.forum}{c.case_number ? `, ${c.case_number}` : ""} · {c.decision_date ? niceDate(c.decision_date) : c.date_note} · {c.insurer}
      </p>
      <p><strong>Insurer's reason:</strong> {c.reason_text}</p>
      <p>{c.summary}</p>
      <p><strong>Why:</strong> {c.reasoning}</p>
      <p className="small">
        {c.claim_amount != null && <>Claim {inr(c.claim_amount)} · </>}
        {c.awarded_amount != null && <>Awarded {inr(c.awarded_amount)} (excluding interest) · </>}
        Source: <a href={c.source_url} target="_blank" rel="noreferrer">{c.source_name}</a>
        {c.detail_level === "news_summary" && <> · <Badge tone="warn">from a short news summary: verify against the order</Badge></>}
      </p>
    </article>
  );
}

export function PrecedentSummary({ result }: { result: PrecedentSearchResult }) {
  const c = result.outcome_counts;
  return (
    <div>
      <p>
        <strong>{result.similar_cases}</strong> similar case(s) out of {result.total_cases} in the database:{" "}
        {c.policyholder ?? 0} won by the policyholder, {c.partly ?? 0} partly, {c.insurer ?? 0} won by the insurer.
        {result.policyholder_win_rate != null && <> Weighted by similarity: <strong>{pct(result.policyholder_win_rate)}</strong> in the policyholder's favour.</>}
      </p>
      <Notice tone="warn">{result.confidence_note} {result.bias_note}</Notice>
      {result.matches.map((m) => <CaseCard key={m.case.id} c={m.case} score={m.score} />)}
    </div>
  );
}

const REASONS: Record<string, string> = {
  "": "Any reason",
  pre_existing_non_disclosure: "Pre-existing disease / non-disclosure",
  waiting_period: "Waiting period",
  not_requiring_hospitalisation: "Hospitalisation not needed / under 24 hours",
  documents: "Documents not submitted",
  exclusion: "Policy exclusion",
  policy_cancellation: "Policy cancelled",
};

/** Search or browse every consumer court ruling in the database. */
export function CaseBrowser() {
  const { t } = useApp();
  const [all, setAll] = useState<Case[] | null>(null);
  const [query, setQuery] = useState("");
  const [reason, setReason] = useState("");
  const [result, setResult] = useState<PrecedentSearchResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { api.allCases().then(setAll).catch((e) => setError((e as Error).message)); }, []);

  async function find() {
    setError(null);
    try {
      setResult(query.trim() || reason ? await api.searchCases(query || REASONS[reason], reason) : null);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const filtered = all && (reason ? all.filter((c) => c.reason_codes.includes(reason)) : all);
  return (
    <>
      <p className="small muted">
        Real rulings from consumer commissions, taken from the facts in news reports (each links to its source). Ombudsman
        decisions are not public, so these come from consumer courts. Add more with
        <code> python -m app.precedents.import_cases my_cases.csv</code>.
      </p>
      <div className="grid">
        <Field label="Describe the rejection"><input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="e.g. rejected because diabetes was not disclosed" /></Field>
        <Field label="Reason">
          <select value={reason} onChange={(e) => setReason(e.target.value)}>
            {Object.entries(REASONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </Field>
      </div>
      <button type="button" onClick={find}>{t("search")}</button>
      <ErrorBox error={error} />
      {result ? <><h4>{t("matches")}</h4><PrecedentSummary result={result} /></> : filtered ? (
        <><h4>All cases ({filtered.length})</h4>{filtered.map((c) => <CaseCard key={c.id} c={c} />)}</>
      ) : !error && <Spinner label="Loading the rulings..." />}
    </>
  );
}
