import { useEffect, useState } from "react";
import { api } from "../api";
import { amount } from "../components/PricingView";
import { Badge, Card, Disclaimer, ErrorBox, Field, NoteList, Notice, RuleRefs, Spinner } from "../components/ui";
import { niceDate } from "../format";
import { useApp, type Tab } from "../state";
import type { Journey as JourneyData, Plan, Story } from "../types";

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

/** Five years of a home policy, then a renovation: the brief's example, worked out by the engines. */
function RenovationStory() {
  const { go, refreshCustomers } = useApp();
  const [story, setStory] = useState<Story | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { api.renovationStory().then(setStory).catch((e) => setError((e as Error).message)); }, []);

  async function tryIt() {
    setBusy(true); setError(null);
    try {
      const p = await api.samplePolicy("home-shield");
      await refreshCustomers();
      go("update", { policyId: p.id, eventKey: "renovation" });
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <>
      <ErrorBox error={error} />
      {!story && !error && <Spinner label="Working through five years of the policy..." />}
      {story && (
        <>
          <Card title={story.title}>
            <p>{story.intro}</p>
            <button type="button" disabled={busy} onClick={tryIt}>{busy ? "Creating..." : "Try it yourself: change Anita's policy"}</button>
          </Card>
          {story.steps.map((s, i) => (
            <Card key={i} title={<><Badge tone={toneBadge[s.tone]}>{niceDate(s.when)}</Badge> {s.title}</>}>
              <p>{s.text}</p>
              {s.facts.length > 0 && (
                <table>
                  <tbody>
                    {s.facts.map((f, j) => (
                      <tr key={j}><th scope="row" style={{ width: "40%" }}>{f.label}</th><td className="num">{amount(f)}</td>
                        <td className="small muted">{f.note}</td></tr>
                    ))}
                  </tbody>
                </table>
              )}
              <NoteList notes={s.notes} />
            </Card>
          ))}
          <Card title="What the story shows">
            <ul>{story.lessons.map((l) => <li key={l}>{l}</li>)}</ul>
          </Card>
        </>
      )}
    </>
  );
}

function HealthJourney() {
  const { setTab } = useApp();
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
    <>
      <Card>
        <p>
          Insurance policies are not static. This walks one family through the life of a health policy: the insurer defines
          the plan, the family buys it, claims, their life changes, the policy is reassessed and endorsed, and later claims are
          settled on the updated terms. In health insurance the "property" that changes is the family itself: new illnesses,
          a new child, older ages and higher hospital costs.
        </p>
        <p className="small muted">
          Every number below is worked out live by the same rules engine the rest of the app uses, so editing the plan in
          Health plans changes the story.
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
    </>
  );
}

const STORIES = [
  { id: "home", label: "🏠 A home, five years on: the renovation" },
  { id: "health", label: "🩺 A family's health policy" },
] as const;

export function Journey() {
  const { t } = useApp();
  const [story, setStory] = useState<"home" | "health">("home");
  return (
    <div className="page">
      <h2>{t("title_journey")}</h2>
      <div className="row" role="tablist" aria-label="Stories">
        {STORIES.map((s) => (
          <button type="button" key={s.id} role="tab" aria-selected={story === s.id}
            className={story === s.id ? "tab active" : "tab"} onClick={() => setStory(s.id)}>{s.label}</button>
        ))}
      </div>
      {story === "home" ? <RenovationStory /> : <HealthJourney />}
      <Disclaimer />
    </div>
  );
}
