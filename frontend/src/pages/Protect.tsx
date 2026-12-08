import { useEffect, useState } from "react";
import { api } from "../api";
import { Badge, Card, CopyButton, Disclaimer, DownloadButton, ErrorBox, Field, NoteList, Notice, RuleRefs, Spinner } from "../components/ui";
import { inr, niceDate, num, today } from "../format";
import { useApp } from "../state";
import type {
  ContinuityEvent, ContinuityResult, DisclosurePerson, DisclosureResult, HealthFact, HealthFactKind, Plan, Relation, Zone,
} from "../types";

const RELATIONS: Relation[] = ["self", "spouse", "son", "daughter", "father", "mother", "other"];
const KINDS: Record<HealthFactKind, string> = {
  condition: "Illness", medicine: "Regular medicine", test: "Abnormal test result", hospitalisation: "Hospital stay",
  surgery: "Operation", habit: "Tobacco or alcohol",
};
const EVENTS: Record<ContinuityEvent, string> = {
  leaving_job: "Leaving or changing a job (employer cover ends)",
  retiring: "Retiring (employer cover ends)",
  porting: "Porting my personal policy to another insurer",
};
const decisionTone = { accept: "good", load: "warn", refer: "warn", decline: "bad" } as const;
const decisionText = { accept: "Accepted", load: "Accepted with a higher premium", refer: "Needs the insurer's review", decline: "Declined" } as const;

function addDays(iso: string, days: number): string {
  const d = new Date(`${iso}T00:00:00`);
  d.setDate(d.getDate() + days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const newFact = (): HealthFact => ({ kind: "condition", name: "", since: null, ongoing: true });
const newPerson = (relation: Relation = "self"): DisclosurePerson => ({ name: "", relation, birth_date: "1985-01-01", facts: [] });

const SAMPLE_FAMILY: DisclosurePerson[] = [
  { name: "Ravi", relation: "self", birth_date: "1975-05-10", facts: [
    { kind: "medicine", name: "Metformin 500", since: "2023-06-01", ongoing: true },
    { kind: "condition", name: "hypertension", since: "2017-01-01", ongoing: true },
    { kind: "surgery", name: "appendix removal", since: "2015-03-01", ongoing: false },
    { kind: "habit", name: "smoking, 5 a day", since: null, ongoing: true },
  ] },
  { name: "Meera", relation: "spouse", birth_date: "1978-08-01", facts: [
    { kind: "condition", name: "jaundice", since: "2018-02-01", ongoing: false },
  ] },
];

/** People and everything about their health a proposal form may ask. */
function FamilyEditor({ value, onChange }: { value: DisclosurePerson[]; onChange: (v: DisclosurePerson[]) => void }) {
  const setPerson = (i: number, patch: Partial<DisclosurePerson>) => onChange(value.map((p, j) => (j === i ? { ...p, ...patch } : p)));
  const setFact = (i: number, k: number, patch: Partial<HealthFact>) =>
    setPerson(i, { facts: value[i].facts.map((f, j) => (j === k ? { ...f, ...patch } : f)) });
  return (
    <div className="members">
      {value.map((p, i) => (
        <div key={i} className="finding">
          <div className="grid">
            <Field label="Name"><input aria-label="Person name" value={p.name} onChange={(e) => setPerson(i, { name: e.target.value })} /></Field>
            <Field label="Relation">
              <select value={p.relation} onChange={(e) => setPerson(i, { relation: e.target.value as Relation })}>
                {RELATIONS.map((r) => <option key={r} value={r}>{r}</option>)}
              </select>
            </Field>
            <Field label="Date of birth"><input type="date" value={p.birth_date} onChange={(e) => setPerson(i, { birth_date: e.target.value })} /></Field>
            {value.length > 1 && <button type="button" className="secondary" onClick={() => onChange(value.filter((_, j) => j !== i))}>Remove person</button>}
          </div>
          {p.facts.length > 0 && (
            <table>
              <thead><tr><th>Kind</th><th>What</th><th>Since (first found / started)</th><th>Still going on?</th><th /></tr></thead>
              <tbody>
                {p.facts.map((f, k) => (
                  <tr key={k}>
                    <td>
                      <select aria-label="Kind" value={f.kind} onChange={(e) => setFact(i, k, { kind: e.target.value as HealthFactKind })}>
                        {Object.entries(KINDS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                      </select>
                    </td>
                    <td><input aria-label="Health detail" value={f.name} placeholder="e.g. diabetes, metformin, HbA1c 7.2" onChange={(e) => setFact(i, k, { name: e.target.value })} /></td>
                    <td><input aria-label="Since" type="date" value={f.since ?? ""} onChange={(e) => setFact(i, k, { since: e.target.value || null })} /></td>
                    <td><input aria-label="Still going on" type="checkbox" checked={f.ongoing} onChange={(e) => setFact(i, k, { ongoing: e.target.checked })} /></td>
                    <td><button type="button" className="secondary" onClick={() => setPerson(i, { facts: p.facts.filter((_, j) => j !== k) })}>Remove</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <button type="button" className="secondary" onClick={() => setPerson(i, { facts: [...p.facts, newFact()] })}>
            Add an illness, medicine, test, stay or habit{p.name ? ` for ${p.name}` : ""}
          </button>
        </div>
      ))}
      <button type="button" className="secondary" onClick={() => onChange([...value, newPerson(value.length ? "spouse" : "self")])}>Add a person</button>
    </div>
  );
}

function cleanFamily(people: DisclosurePerson[]): DisclosurePerson[] {
  return people.filter((p) => p.name.trim()).map((p) => ({
    ...p, name: p.name.trim(), facts: p.facts.filter((f) => f.name.trim()).map((f) => ({ ...f, name: f.name.trim() })),
  }));
}

function DisclosureView({ r }: { r: DisclosureResult }) {
  return (
    <>
      <NoteList notes={r.warnings} />
      {r.decisions.length > 0 && (
        <>
          <h4>How {r.plan_name} would treat each person</h4>
          <table>
            <tbody>
              {r.decisions.map((d) => (
                <tr key={d.person}>
                  <th scope="row">{d.person} (age {d.age})</th>
                  <td><Badge tone={decisionTone[d.decision]}>{decisionText[d.decision]}</Badge>{d.loading_percent > 0 && ` +${d.loading_percent}% premium`}</td>
                  <td className="small">{d.notes.join(" ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      <h4>What to declare</h4>
      <table>
        <thead><tr><th>Person</th><th>Detail</th><th>Declare?</th><th>Why</th></tr></thead>
        <tbody>
          {r.advice.map((a, i) => (
            <tr key={i}>
              <td>{a.person}</td>
              <td>{KINDS[a.kind]}: <strong>{a.name}</strong>{a.since && <div className="small muted">since {niceDate(a.since)}</div>}
                {a.condition && <div className="small">read as: {a.condition}</div>}</td>
              <td>
                <Badge tone={a.declare === "must" ? "bad" : "info"}>{a.declare === "must" ? "Must declare" : "Declare if asked"}</Badge>
                {a.pre_existing && <div className="small">pre-existing</div>}
              </td>
              <td>{a.explanation} <RuleRefs ids={a.rule_ids} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      <h4>Dates that matter</h4>
      <ul className="plain">
        <li>Look-back period: illnesses found or treated since <strong>{niceDate(r.lookback_from)}</strong> ({r.lookback_months} months) are pre-existing.</li>
        {r.ped_covered_from && <li>Declared pre-existing illnesses are covered from <strong>{niceDate(r.ped_covered_from)}</strong> under {r.plan_name}.</li>}
        {r.moratorium_from && <li><strong>{niceDate(r.moratorium_from)}</strong>: {r.moratorium_note} <RuleRefs ids={r.moratorium_rule_ids} /></li>}
      </ul>
      <h4>Before you sign</h4>
      <ol>{r.checklist.map((c, i) => <li key={i}>{c}</li>)}</ol>
      <h4>Your declaration record</h4>
      <p className="small muted">Keep this with your policy papers. The fingerprint changes if anything in the record changes, so you can show it was not edited later.</p>
      <pre className="letter">{r.record}</pre>
      <div className="row"><CopyButton text={r.record} /><DownloadButton text={r.record} filename="health-declaration-record.txt" /></div>
    </>
  );
}

function ContinuityView({ r }: { r: ContinuityResult }) {
  return (
    <>
      <Notice tone={r.days_left < 0 ? "bad" : r.days_left < 30 ? "warn" : "info"}><strong>{r.headline}</strong></Notice>
      <NoteList notes={r.notes} />
      {r.options.map((o) => (
        <div key={o.key} className="finding">
          <h4>
            {o.key === r.best && <><Badge tone="good">Best for continuity</Badge>{" "}</>}
            {o.title}
          </h4>
          <p className="small">
            Starts {niceDate(o.start)}
            {o.premium != null && <> · premium {inr(o.premium)} a year</>}
            {o.decision && <> · <Badge tone={o.decision === "accept" ? "good" : o.decision === "decline" ? "bad" : "warn"}>{o.decision === "refer" ? "insurer reviews" : o.decision}</Badge></>}
          </p>
          <ul>{o.points.map((p, i) => <li key={i}>{p}</li>)}</ul>
          <table>
            <thead><tr><th>Covered for</th><th>From</th></tr></thead>
            <tbody>
              {o.waits.map((w, i) => (
                <tr key={i} className={w.gap ? "row-review" : ""}>
                  <td>{w.label}</td>
                  <td>{niceDate(w.covered_from)} {w.gap && <Badge tone="bad">gap</Badge>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {o.uncovered.map((u, i) => <Notice key={i} tone="bad">{u}</Notice>)}
          <RuleRefs ids={o.rule_ids} />
        </div>
      ))}
      <h4>Do this now</h4>
      <ol>{r.checklist.map((c, i) => <li key={i}>{c}</li>)}</ol>
    </>
  );
}

export function Protect() {
  const { t } = useApp();
  const [plans, setPlans] = useState<Plan[]>([]);
  const [family, setFamily] = useState<DisclosurePerson[]>([newPerson()]);
  // Disclosure
  const [start, setStart] = useState(today());
  const [via, setVia] = useState<"new" | "port">("new");
  const [continuousSince, setContinuousSince] = useState("");
  const [planId, setPlanId] = useState("");
  const [disclosure, setDisclosure] = useState<DisclosureResult | null>(null);
  // Continuity
  const [event, setEvent] = useState<ContinuityEvent>("leaving_job");
  const [coverEnds, setCoverEnds] = useState(addDays(today(), 90));
  const [coverSince, setCoverSince] = useState("");
  const [coverSi, setCoverSi] = useState(500000);
  const [newPlanId, setNewPlanId] = useState("essential-care");
  const [si, setSi] = useState(500000);
  const [zone, setZone] = useState<Zone>("A");
  const [continuity, setContinuity] = useState<ContinuityResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ at: "plans" | "disclosure" | "continuity"; text: string } | null>(null);

  useEffect(() => { api.plans().then(setPlans).catch((e) => setError({ at: "plans", text: (e as Error).message })); }, []);

  async function wrap(at: "disclosure" | "continuity", fn: () => Promise<void>) {
    setBusy(true); setError(null);
    try { await fn(); } catch (e) { setError({ at, text: (e as Error).message }); } finally { setBusy(false); }
  }
  const errorFor = (at: string) => <ErrorBox error={error?.at === at ? error.text : null} />;

  function people(): DisclosurePerson[] {
    const list = cleanFamily(family);
    if (!list.length) throw new Error("Add at least one person with a name.");
    return list;
  }

  function sample() {
    setFamily(SAMPLE_FAMILY);
    setPlanId("essential-care"); setNewPlanId("essential-care");
    setEvent("leaving_job"); setCoverEnds(addDays(today(), 114)); setCoverSince("2019-07-01"); setCoverSi(500000); setSi(500000);
    setDisclosure(null); setContinuity(null);
  }

  const planOptions = plans.map((p) => <option key={p.id} value={p.id}>{p.name}</option>);
  const sums = plans.find((p) => p.id === newPlanId)?.sums_insured ?? [300000, 500000, 1000000];

  return (
    <div className="page">
      <h2>{t("title_protect")}</h2>
      <Notice tone="info">
        Two things cost families their cover: an illness left off the proposal form (a claim can then be rejected for
        non-disclosure), and a gap when employer cover ends (a fresh policy makes every illness wait again). Enter the family
        once and check both.
      </Notice>
      <div className="row">
        <button type="button" className="secondary" onClick={sample}>Try an example family</button>
        {busy && <Spinner />}
      </div>

      <Card title="1. Your family and their health">
        <p className="small muted">List every illness, regular medicine, abnormal test, hospital stay, operation and tobacco or alcohol use, with dates.
          Nothing here is stored.</p>
        <FamilyEditor value={family} onChange={(v) => { setFamily(v); setDisclosure(null); setContinuity(null); }} />
      </Card>

      <Card title="2. Buying or porting a policy: what must you declare?">
        <div className="grid">
          <Field label="Policy starts on"><input type="date" value={start} onChange={(e) => { setStart(e.target.value); setDisclosure(null); }} /></Field>
          <Field label="This is">
            <select value={via} onChange={(e) => { setVia(e.target.value as "new" | "port"); setDisclosure(null); }}>
              <option value="new">A new policy</option>
              <option value="port">Porting an existing policy</option>
            </select>
          </Field>
          {via === "port" && (
            <Field label="Continuous cover since"><input type="date" value={continuousSince} onChange={(e) => { setContinuousSince(e.target.value); setDisclosure(null); }} /></Field>
          )}
          <Field label="Plan (optional: shows its decision)">
            <select value={planId} onChange={(e) => { setPlanId(e.target.value); setDisclosure(null); }}>
              <option value="">No plan chosen yet</option>
              {planOptions}
            </select>
          </Field>
        </div>
        <button type="button" disabled={busy} onClick={() => wrap("disclosure", async () => setDisclosure(await api.disclosure({
          people: people(), start_date: start, via, continuous_since: via === "port" && continuousSince ? continuousSince : null,
          plan_id: planId || null,
        })))}>Check what to declare</button>
        {errorFor("disclosure")}
        {disclosure && <DisclosureView r={disclosure} />}
      </Card>

      <Card title="3. Leaving a job, retiring or porting: stay covered without a gap">
        <div className="grid">
          <Field label="What is happening">
            <select value={event} onChange={(e) => { setEvent(e.target.value as ContinuityEvent); setContinuity(null); }}>
              {Object.entries(EVENTS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
          <Field label={event === "porting" ? "Current policy's renewal date" : "Last day of the employer cover"}>
            <input type="date" value={coverEnds} onChange={(e) => { setCoverEnds(e.target.value); setContinuity(null); }} />
          </Field>
          <Field label={event === "porting" ? "Continuous cover since" : "Employer cover began on"} hint="Used for waiting-period credit">
            <input type="date" value={coverSince} onChange={(e) => { setCoverSince(e.target.value); setContinuity(null); }} />
          </Field>
          <Field label={event === "porting" ? "Current sum insured (₹)" : "Employer cover sum insured (₹)"}>
            <input type="number" min={0} value={coverSi} onChange={(e) => { setCoverSi(num(e.target.value)); setContinuity(null); }} />
          </Field>
          <Field label={event === "porting" ? "Plan to port to" : "Personal plan to compare"}>
            <select value={newPlanId} onChange={(e) => { setNewPlanId(e.target.value); setContinuity(null); }}>{planOptions}</select>
          </Field>
          <Field label="Sum insured wanted">
            <select value={si} onChange={(e) => { setSi(Number(e.target.value)); setContinuity(null); }}>
              {sums.map((s) => <option key={s} value={s}>{inr(s)}</option>)}
            </select>
          </Field>
          <Field label="Where you live">
            <select value={zone} onChange={(e) => { setZone(e.target.value as Zone); setContinuity(null); }}>
              <option value="A">Zone A (metro)</option><option value="B">Zone B (large city)</option><option value="C">Zone C (elsewhere)</option>
            </select>
          </Field>
        </div>
        <p className="small muted">Illnesses come from part 1 and are judged as in part 2 (a medicine counts as its illness; one that ended before the look-back does not count). An illness found during the earlier cover is not pre-existing when credit carries over.</p>
        <button type="button" disabled={busy || !plans.length} onClick={() => wrap("continuity", async () => setContinuity(await api.continuity({
          event, on: today(), cover_ends: coverEnds, cover_since: coverSince || null, cover_sum_insured: coverSi,
          family: people(), plan_id: newPlanId, sum_insured: si, zone,
        })))}>Compare the options</button>
        {errorFor("continuity")}
        {continuity && <ContinuityView r={continuity} />}
      </Card>
      {errorFor("plans")}
      <Disclaimer />
    </div>
  );
}
