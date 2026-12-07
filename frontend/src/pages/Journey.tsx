import { useEffect, useState } from "react";
import { api } from "../api";
import { Badge, Card, Disclaimer, ErrorBox, Field, Notice, RuleRefs, Spinner } from "../components/ui";
import { useApp, type Tab } from "../state";
import type { Journey as JourneyData, Plan } from "../types";

/** Where each stage can be tried for real in the app. */
const TRY: Record<string, { tab: Tab; label: string }> = {
  "1. Policy creation": { tab: "plans", label: "Define or edit a plan" },
  "2. Policy purchase": { tab: "plans", label: "Get a quote and buy" },
  "3. Claim submission": { tab: "rules", label: "Check a claim" },
  "5. What if they do not update?": { tab: "rules", label: "Check your cover" },
  "6. Policy reassessment": { tab: "rules", label: "Request a change" },
  "7. Policy endorsement": { tab: "rules", label: "See versions" },
};

const toneBadge = { good: "good", bad: "bad", warn: "warn", info: "info" } as const;

export function Journey() {
  const { t, setTab } = useApp();
  const [plans, setPlans] = useState<Plan[]>([]);
  const [planId, setPlanId] = useState("essential-care");
  const [journey, setJourney] = useState<JourneyData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { api.plans().then(setPlans).catch((e) => setError((e as Error).message)); }, []);
  useEffect(() => {
    setJourney(null); setError(null);
    let live = true;
    api.journey(planId).then((j) => live && setJourney(j)).catch((e) => live && setError((e as Error).message));
    return () => { live = false; };
  }, [planId]);

  return (
    <div className="page">
      <h2>{t("title_journey")}</h2>
      <Card>
        <p>
          Insurance policies are not static. This walks one family through the life of a health policy: the insurer defines
          the plan, the family buys it, claims, their life changes, the policy is reassessed and endorsed, and later claims are
          settled on the updated terms. In health insurance the "property" that changes is the family itself: new illnesses,
          a new child, older ages and higher hospital costs.
        </p>
        <p className="small muted">
          Every number below is worked out live by the same rules engine the rest of the app uses, so editing the plan in
          Insurance plans changes the story.
        </p>
        <Field label="Plan used in the story">
          <select value={planId} onChange={(e) => setPlanId(e.target.value)}>
            {plans.filter((p) => p.min_entry_age < 30).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </Field>
      </Card>
      <ErrorBox error={error} />
      {!journey && !error && <Spinner label="Working through the story..." />}
      {journey && journey.steps.map((s, i) => (
        <Card key={i} title={<><Badge tone={toneBadge[s.tone]}>{s.stage}</Badge> {s.title}</>}
          actions={TRY[s.stage] && <button type="button" className="secondary" onClick={() => setTab(TRY[s.stage].tab)}>{TRY[s.stage].label}</button>}>
          <p>{s.text}</p>
          {s.facts.length > 0 && (
            <table>
              <tbody>
                {s.facts.map(([k, v], j) => (
                  <tr key={j}><th scope="row" style={{ width: "32%" }}>{k}</th><td>{v}</td></tr>
                ))}
              </tbody>
            </table>
          )}
          {s.rule_ids.length > 0 && <p className="small">Rules: <RuleRefs ids={s.rule_ids} /></p>}
        </Card>
      ))}
      {journey && (
        <Notice tone="info">
          Compare with property insurance: a house insured for less than its value has every claim cut by the "average
          clause". A health policy instead cuts through the room-rent limit and runs out of sum insured, as step 5 shows.
        </Notice>
      )}
      <Disclaimer />
    </div>
  );
}
