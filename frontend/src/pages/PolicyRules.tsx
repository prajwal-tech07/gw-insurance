import { useEffect, useState, type ReactNode } from "react";
import { api } from "../api";
import { ClaimBreakdown } from "../components/ClaimBreakdown";
import { cleanMembers, MembersEditor, newMember } from "../components/MembersEditor";
import { PolicyPicker } from "../components/PolicyPicker";
import { RulesTable } from "../components/RulesTable";
import { TermsEditor } from "../components/TermsEditor";
import { Badge, Card, Disclaimer, ErrorBox, Field, Notice, RuleRefs, Spinner, Stat } from "../components/ui";
import { inr, niceDate, num, numOrNull, today } from "../format";
import { useApp } from "../state";
import type {
  AdequacyResult, ChangeResult, ChangeScenario, ChangeVia, Condition, EligibilityResult, EndorsementRequest,
  EndorsementResult, Member, MemberCondition, Plan, PolicyTerms, PolicyVersion, Rulebook, RulebookItem, SavedPolicy,
  TermChange, Zone,
} from "../types";

type Part = "rulebook" | "eligibility" | "change" | "adequacy" | "versions" | "irdai";

const PARTS: { id: Part; label: string }[] = [
  { id: "rulebook", label: "1. How this policy is defined" },
  { id: "eligibility", label: "2. Can I claim?" },
  { id: "adequacy", label: "3. Is my cover enough?" },
  { id: "change", label: "4. Change the policy" },
  { id: "versions", label: "5. Versions and endorsements" },
  { id: "irdai", label: "6. IRDAI rules used" },
];

/** "YYYY-MM-DD" plus some days, in local time. */
function addDays(iso: string, days: number): string {
  const d = new Date(`${iso}T00:00:00`);
  d.setDate(d.getDate() + days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const yesNoNull = (v: boolean | null) => (v == null ? "" : v ? "yes" : "no");
const toYesNoNull = (s: string): boolean | null => (s === "" ? null : s === "yes");
const signed = (n: number) => (n > 0 ? `+${inr(n)}` : n < 0 ? `-${inr(-n)}` : "no change");

// ---------------------------------------------------------------- 1. rulebook

const itemTone = { ok: "good", warn: "warn" } as const;
const itemText = { ok: "In your favour", warn: "Check" } as const;

export function RulebookView({ book }: { book: Rulebook }) {
  const warns = book.sections.flatMap((s) => s.items).filter((i) => i.status === "warn").length;
  return (
    <>
      <Notice tone={warns ? "warn" : "good"}>{book.summary}</Notice>
      {book.sections.map((s) => (
        <Card key={s.key} title={s.title}>
          <table>
            <thead>
              <tr><th>Term</th><th>In this policy</th><th>What it means for a claim</th></tr>
            </thead>
            <tbody>
              {s.items.map((i: RulebookItem, n) => (
                <tr key={n} className={i.status === "warn" ? "row-review" : undefined}>
                  <td>
                    <strong>{i.title}</strong>
                    {i.status !== "info" && <div className="badges"><Badge tone={itemTone[i.status]}>{itemText[i.status]}</Badge></div>}
                  </td>
                  <td>{i.value}</td>
                  <td>{i.meaning} <RuleRefs ids={i.rule_ids} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      ))}
    </>
  );
}

// ---------------------------------------------------------------- 2. eligibility

const condTone = { pass: "good", fail: "bad", check: "warn" } as const;
const condText = { pass: "Met", fail: "Not met", check: "Check" } as const;
const verdictTone = { eligible: "good", not_eligible: "bad", check: "warn" } as const;

function EligibilityForm({ policy }: { policy: SavedPolicy }) {
  const members = policy.terms.members;
  const [member, setMember] = useState<string>(members[0]?.name ?? "");
  const [admission, setAdmission] = useState(today());
  const [diagnosis, setDiagnosis] = useState("");
  const [preExisting, setPreExisting] = useState<boolean | null>(null);
  const [since, setSince] = useState<string | null>(null);
  const [accident, setAccident] = useState(false);
  const [age, setAge] = useState<number | null>(null);
  const [hours, setHours] = useState<number | null>(48);
  const [dayCare, setDayCare] = useState(false);
  const [used, setUsed] = useState(0);
  const [bill, setBill] = useState<number | null>(200000);
  const [result, setResult] = useState<EligibilityResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { setResult(null); setMember(policy.terms.members[0]?.name ?? ""); }, [policy]);

  async function run() {
    setBusy(true); setError(null);
    try {
      setResult(await api.savedEligibility(policy.id, {
        admission_date: admission, diagnosis, is_accident: accident, is_pre_existing: preExisting, condition_since: since,
        member: member || null, patient_age: age, stay_hours: dayCare ? null : hours, is_day_care: dayCare,
        si_already_used: used, estimated_bill: bill || null,
      }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Card title="Can I claim for this treatment?">
        <p className="muted small">
          A claim is paid only if every condition below is met: the patient is covered, the policy is in force, the waiting
          periods for this illness are over, the stay counts as hospitalisation, the illness is not excluded, and cover is
          left. The version of the policy in force on the admission date is used.
        </p>
        <div className="grid">
          {members.length > 0 && (
            <Field label="Patient" hint="Their join date and declared illnesses are used">
              <select value={member} onChange={(e) => setMember(e.target.value)}>
                {members.map((m) => <option key={m.name} value={m.name}>{m.name} ({m.relation})</option>)}
              </select>
            </Field>
          )}
          <Field label="Admission date"><input type="date" value={admission} onChange={(e) => setAdmission(e.target.value)} /></Field>
          <Field label="Diagnosis / treatment" hint="Checked against waiting periods and exclusions">
            <input value={diagnosis} onChange={(e) => setDiagnosis(e.target.value)} placeholder="e.g. appendicitis, cataract" />
          </Field>
          <Field label="Did the condition exist before the policy started?">
            <select value={yesNoNull(preExisting)} onChange={(e) => setPreExisting(toYesNoNull(e.target.value))}>
              <option value="">Not sure</option>
              <option value="no">No</option>
              <option value="yes">Yes</option>
            </select>
          </Field>
          <Field label="First diagnosed on (optional)" hint="Decides it exactly, also for cover added later">
            <input type="date" value={since ?? ""} onChange={(e) => setSince(e.target.value || null)} />
          </Field>
          {members.length === 0 && (
            <Field label="Patient's age"><input type="number" min={0} value={age ?? ""} onChange={(e) => setAge(numOrNull(e.target.value))} /></Field>
          )}
          {!dayCare && (
            <Field label="Expected stay in hospital (hours)" hint="24 hours or more counts as hospitalisation">
              <input type="number" min={0} value={hours ?? ""} onChange={(e) => setHours(numOrNull(e.target.value))} />
            </Field>
          )}
          <Field label="Cover already used this year (₹)"><input type="number" min={0} value={used} onChange={(e) => setUsed(num(e.target.value))} /></Field>
          <Field label="Estimated bill (₹, optional)" hint="Rough payout; room-rent limits are checked in Before admission">
            <input type="number" min={0} value={bill ?? ""} onChange={(e) => setBill(numOrNull(e.target.value))} />
          </Field>
          <label className="check"><input type="checkbox" checked={accident} onChange={(e) => setAccident(e.target.checked)} /><span>This is due to an accident</span></label>
          <label className="check"><input type="checkbox" checked={dayCare} onChange={(e) => setDayCare(e.target.checked)} /><span>Day-care treatment (no 24-hour stay needed)</span></label>
        </div>
        <div className="row">
          <button type="button" onClick={run} disabled={busy}>Check eligibility</button>
          {busy && <Spinner />}
        </div>
        <ErrorBox error={error} />
      </Card>

      {result && (
        <Card title="Result">
          <Notice tone={verdictTone[result.verdict]}><strong>{result.headline}</strong></Notice>
          {result.version_note && <p className="small muted">{result.version_note}</p>}
          <div className="stats"><Stat label="Cover usable for this claim" value={result.cover_usable} /></div>
          <table>
            <thead><tr><th>Condition</th><th>Status</th><th>Why</th></tr></thead>
            <tbody>
              {result.conditions.map((c: Condition, i) => (
                <tr key={i} className={c.status === "fail" ? "row-cut" : c.status === "check" ? "row-review" : undefined}>
                  <td><strong>{c.name}</strong></td>
                  <td><Badge tone={condTone[c.status]}>{condText[c.status]}</Badge></td>
                  <td>{c.explanation} <RuleRefs ids={c.rule_ids} /></td>
                </tr>
              ))}
            </tbody>
          </table>
          {result.payout && (
            <>
              <h4>How much would be paid</h4>
              <ClaimBreakdown result={result.payout} />
            </>
          )}
        </Card>
      )}
    </>
  );
}

// ---------------------------------------------------------------- 3. adequacy

const ZONE_DEFAULTS: Record<Zone, { rent: number; major: number }> = {
  A: { rent: 7500, major: 600000 }, B: { rent: 5000, major: 450000 }, C: { rent: 3000, major: 300000 },
};
const checkTone = { ok: "good", warn: "warn", bad: "bad" } as const;
const checkText = { ok: "OK", warn: "At risk", bad: "Short" } as const;

function AdequacyForm({ policy, onRaise }: { policy: SavedPolicy; onRaise: (si: number) => void }) {
  const d = ZONE_DEFAULTS[policy.terms.zone ?? "A"];
  const [rent, setRent] = useState(d.rent);
  const [major, setMajor] = useState(d.major);
  const [inflation, setInflation] = useState(12);
  const [years, setYears] = useState(5);
  const [result, setResult] = useState<AdequacyResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => setResult(null), [policy]);

  async function run() {
    setBusy(true); setError(null);
    try {
      setResult(await api.adequacy({ terms: policy.terms, on: today(), room_rent_per_day: rent, major_treatment_cost: major,
        medical_inflation_percent: inflation, years_ahead: years }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Card title="Is my cover still enough? (underinsurance)">
        <p className="muted small">
          A house renovated to be worth more needs a higher sum insured. For health cover the same happens as hospital
          rents and treatment costs rise, and as the family grows. Enter today's costs where you would be treated; the
          defaults are examples for your zone.
        </p>
        <div className="grid">
          <Field label="Single private room per day (₹)"><input type="number" min={0} value={rent} onChange={(e) => setRent(num(e.target.value))} /></Field>
          <Field label="A big hospitalisation today (₹)" hint="e.g. a heart procedure or major surgery"><input type="number" min={1} value={major} onChange={(e) => setMajor(num(e.target.value))} /></Field>
          <Field label="Medical inflation (% a year)"><input type="number" min={0} max={50} value={inflation} onChange={(e) => setInflation(num(e.target.value))} /></Field>
          <Field label="Years ahead"><input type="number" min={1} max={20} value={years} onChange={(e) => setYears(num(e.target.value))} /></Field>
        </div>
        <div className="row">
          <button type="button" onClick={run} disabled={busy || major <= 0}>Check my cover</button>
          {busy && <Spinner />}
        </div>
        <ErrorBox error={error} />
      </Card>
      {result && (
        <Card title="Result">
          <Notice tone={result.verdict === "adequate" ? "good" : "bad"}><strong>{result.headline}</strong></Notice>
          <table>
            <thead><tr><th>Check</th><th>Status</th><th>Why</th></tr></thead>
            <tbody>
              {result.checks.map((c, i) => (
                <tr key={i} className={c.status === "bad" ? "row-cut" : c.status === "warn" ? "row-review" : undefined}>
                  <td><strong>{c.name}</strong></td><td><Badge tone={checkTone[c.status]}>{checkText[c.status]}</Badge></td>
                  <td>{c.explanation} <RuleRefs ids={c.rule_ids} /></td>
                </tr>
              ))}
            </tbody>
          </table>
          {result.verdict === "underinsured" && result.recommended_sum_insured > policy.terms.sum_insured && (
            <div className="row">
              <button type="button" onClick={() => onRaise(result.recommended_sum_insured)}>
                Request {inr(result.recommended_sum_insured)} of cover
              </button>
              <span className="small muted">Opens "Change the policy" with this sum insured.</span>
            </div>
          )}
          {result.room_cut_example && (
            <details open>
              <summary>The big claim under your current policy</summary>
              <ClaimBreakdown result={result.room_cut_example} />
            </details>
          )}
          {result.notes.map((n, i) => <Notice key={i} tone={n.level}>{n.text}</Notice>)}
        </Card>
      )}
    </>
  );
}

// ---------------------------------------------------------------- 4. policy changes (endorsement)

const VIA: { id: ChangeVia; label: string; hint: string }[] = [
  { id: "renewal", label: "At renewal (same insurer)", hint: "The usual time to change the sum insured, add-ons or members." },
  { id: "mid_term", label: "Mid-term (endorsement)", hint: "Adding a newborn or spouse mid-year is common; a higher sum insured usually waits for renewal." },
  { id: "port", label: "Port to another insurer", hint: "Credits for waiting periods served move with you, up to the old sum insured." },
  { id: "migration", label: "Migrate to another plan (same insurer)", hint: "Credits carry over as with porting." },
];

const effectTone = { better: "good", worse: "bad", neutral: "muted" } as const;
const effectText = { better: "Better for you", worse: "Worse for you", neutral: "Change" } as const;
const uwTone = { accept: "good", load: "warn", refer: "warn", decline: "bad" } as const;

const defaultScenario = (): ChangeScenario => ({
  diagnosis: "", is_pre_existing: null, is_accident: false, patient_age: null, for_new_member: false, bill_amount: 300000,
  room_days: 3, room_rent_per_day: 5000, medicines_and_tests: 60000, admission_date: null, condition_since: null,
});

function changeDate(terms: PolicyTerms): string {
  return terms.period_end ? addDays(terms.period_end, 1) : today();
}

const flagAddons = (t: PolicyTerms) =>
  t.plan_id ? t.addons : [...(t.room_rent_waiver ? ["room_rent_waiver"] : []), ...(t.consumables_cover ? ["consumables"] : [])];
const sameSet = (a: string[], b: string[]) => a.length === b.length && a.every((x) => b.includes(x));

interface Declared { member: string; name: string; since: string }

export function EndorseForm({ policy, initialSi, onSaved }: {
  policy: SavedPolicy; initialSi: number | null; onSaved: (p: SavedPolicy, message: string) => void;
}) {
  const { refreshPolicies } = useApp();
  const terms = policy.terms;
  const [plan, setPlan] = useState<Plan | null>(null);
  const [via, setVia] = useState<ChangeVia>("renewal");
  const [on, setOn] = useState(changeDate(terms));
  const [si, setSi] = useState(initialSi ?? terms.sum_insured);
  const [adds, setAdds] = useState<Member[]>([]);
  const [remove, setRemove] = useState<string[]>([]);
  const [declared, setDeclared] = useState<Declared[]>([]);
  const [zone, setZone] = useState<Zone | null>(terms.zone);
  const [copay, setCopay] = useState(terms.copay_percent);
  const [addons, setAddons] = useState<string[]>(flagAddons(terms));
  const [claims, setClaims] = useState(0);
  const [advanced, setAdvanced] = useState<PolicyTerms | null>(null);
  const [scenario, setScenario] = useState<ChangeScenario>(defaultScenario);
  const [result, setResult] = useState<EndorsementResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setVia("renewal"); setOn(changeDate(terms)); setSi(initialSi ?? terms.sum_insured); setAdds([]); setRemove([]);
    setDeclared([]); setZone(terms.zone); setCopay(terms.copay_percent); setAddons(flagAddons(terms)); setClaims(0);
    setAdvanced(null); setScenario(defaultScenario()); setResult(null);
    if (terms.plan_id) api.plans().then((ps) => setPlan(ps.find((p) => p.id === terms.plan_id) ?? null)).catch(() => setPlan(null));
    else setPlan(null);
  }, [terms, initialSi]);

  const touch = () => setResult(null);
  const setSc = <K extends keyof ChangeScenario>(k: K, v: ChangeScenario[K]) => { setScenario({ ...scenario, [k]: v }); touch(); };
  const addonChoices = plan ? plan.addons.map((a) => ({ key: a.key, name: `${a.name} (+${a.loading_percent}%)` }))
    : [{ key: "room_rent_waiver", name: "Room-rent waiver" }, { key: "consumables", name: "Consumables cover" }];

  function request(): EndorsementRequest {
    const conds: Record<string, MemberCondition[]> = {};
    for (const d of declared.filter((x) => x.member && x.name.trim())) {
      (conds[d.member] ??= []).push({ name: d.name.trim(), since: d.since || null });
    }
    return {
      on, via, sum_insured: si !== terms.sum_insured ? si : null, add_members: cleanMembers(adds), remove_members: remove,
      zone: zone !== terms.zone ? zone : null, copay_percent: copay !== terms.copay_percent ? copay : null,
      addons: sameSet(addons, flagAddons(terms)) ? null : addons, new_conditions: conds, claims_last_year: claims,
      new_terms: advanced, scenario,
    };
  }

  function preset(kind: "raise" | "baby" | "illness" | "waiver" | "copay") {
    // Each example starts from the policy as it is now.
    touch();
    setVia("renewal"); setOn(changeDate(terms)); setSi(terms.sum_insured); setAdds([]); setRemove([]); setDeclared([]);
    setZone(terms.zone); setCopay(terms.copay_percent); setAddons(flagAddons(terms)); setClaims(0); setAdvanced(null);
    const first = terms.members[0]?.name ?? "";
    if (kind === "raise") {
      setSi(terms.sum_insured * 2);
      setScenario({ ...defaultScenario(), diagnosis: "diabetes complication", is_pre_existing: true, bill_amount: terms.sum_insured * 1.5 });
    } else if (kind === "baby") {
      const start = terms.period_start && terms.period_start > today() ? terms.period_start : today();
      setVia("mid_term"); setOn(start);
      setAdds([{ ...newMember("daughter"), name: "Baby", birth_date: addDays(today(), -120) }]);
      setScenario({ ...defaultScenario(), diagnosis: "pneumonia", is_pre_existing: false, for_new_member: true, bill_amount: 80000 });
    } else if (kind === "illness") {
      // Diagnosed after the policy began (else it would be an undeclared pre-existing illness).
      const floor = addDays(terms.first_inception_date ?? addDays(today(), -400), 60);
      const since = addDays(today(), -300) > floor ? addDays(today(), -300) : floor;
      setDeclared([{ member: first, name: "Diabetes", since }]);
      setSi(terms.sum_insured * 2);
      setScenario({ ...defaultScenario(), diagnosis: "diabetes complication", condition_since: since, bill_amount: terms.sum_insured * 1.2 });
    } else if (kind === "waiver") {
      setAddons([...new Set([...flagAddons(terms), "room_rent_waiver"])]);
      setScenario({ ...defaultScenario(), diagnosis: "appendicitis", is_pre_existing: false, room_rent_per_day: 8000 });
    } else {
      setCopay(20);
      setScenario({ ...defaultScenario(), diagnosis: "appendicitis", is_pre_existing: false });
    }
  }

  async function run() {
    setBusy(true); setError(null);
    try {
      setResult(await api.endorsePreview(terms, request()));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function issue() {
    setBusy(true); setError(null);
    try {
      const r = await api.endorseSaved(policy.id, request());
      await refreshPolicies();
      onSaved(r.policy, `Endorsement ${r.endorsement.number} issued: "${policy.name}" is now version ${r.version}, in force from `
        + `${niceDate(r.endorsement.effective)}. The old version is kept and still applies to earlier admissions.`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const viaHint = VIA.find((v) => v.id === via)?.hint;
  const copayOptions = plan ? Object.keys(plan.copay_discounts).map(Number) : null;

  return (
    <>
      <Card title="What has changed, and what do you want to change?">
        <p className="muted small">
          The health version of renovating a house: the family changes (a new child, a new illness, older ages, a move) and
          the cover should follow. The insurer reassesses the request: what each change does to the terms, whom it
          underwrites, the new premium, and when each new part of the cover can be used.
        </p>
        <div className="row">
          <span className="small muted">Try an example:</span>
          <button type="button" className="secondary" onClick={() => preset("raise")}>Double the sum insured</button>
          <button type="button" className="secondary" onClick={() => preset("baby")}>Add a newborn</button>
          <button type="button" className="secondary" onClick={() => preset("illness")}>New illness + more cover</button>
          <button type="button" className="secondary" onClick={() => preset("waiver")}>Add room-rent waiver</button>
          <button type="button" className="secondary" onClick={() => preset("copay")}>Accept a 20% co-pay</button>
        </div>
        <div className="grid">
          <Field label="How the change is made" hint={viaHint}>
            <select value={via} onChange={(e) => { setVia(e.target.value as ChangeVia); touch(); }}>
              {VIA.map((v) => <option key={v.id} value={v.id}>{v.label}</option>)}
            </select>
          </Field>
          <Field label="Date of the change" hint={terms.period_end ? `Policy year ends ${niceDate(terms.period_end)}` : undefined}>
            <input type="date" value={on} onChange={(e) => { setOn(e.target.value); touch(); }} />
          </Field>
          <Field label="Sum insured (₹)" hint={`Now ${inr(terms.sum_insured)}`}>
            {plan ? (
              <select value={si} onChange={(e) => { setSi(num(e.target.value)); touch(); }}>
                {[...new Set([terms.sum_insured, si, ...plan.sums_insured])].sort((a, b) => a - b).map((s) => <option key={s} value={s}>{inr(s)}</option>)}
              </select>
            ) : <input type="number" min={1} value={si} onChange={(e) => { setSi(num(e.target.value)); touch(); }} />}
          </Field>
          {plan && (
            <Field label="Where you live" hint={`Now zone ${terms.zone ?? "-"}`}>
              <select value={zone ?? "A"} onChange={(e) => { setZone(e.target.value as Zone); touch(); }}>
                <option value="A">Zone A (metro)</option><option value="B">Zone B</option><option value="C">Zone C</option>
              </select>
            </Field>
          )}
          <Field label="Co-pay (%)" hint={`Now ${terms.copay_percent}%`}>
            {copayOptions ? (
              <select value={copay} onChange={(e) => { setCopay(num(e.target.value)); touch(); }}>
                {copayOptions.map((c) => <option key={c} value={c}>{c}%</option>)}
              </select>
            ) : <input type="number" min={0} max={100} value={copay} onChange={(e) => { setCopay(num(e.target.value)); touch(); }} />}
          </Field>
          <Field label="Claims made last year" hint="Shown to check no loading is applied for them">
            <input type="number" min={0} value={claims} onChange={(e) => { setClaims(num(e.target.value)); touch(); }} />
          </Field>
          {addonChoices.map((a) => (
            <label key={a.key} className="check">
              <input type="checkbox" checked={addons.includes(a.key)}
                onChange={(e) => { setAddons(e.target.checked ? [...addons, a.key] : addons.filter((x) => x !== a.key)); touch(); }} />
              <span>{a.name}</span>
            </label>
          ))}
        </div>

        {terms.members.length > 0 && (
          <>
            <h4>Members</h4>
            <div className="row">
              {terms.members.map((m) => (
                <label key={m.name} className="check">
                  <input type="checkbox" checked={remove.includes(m.name)}
                    onChange={(e) => { setRemove(e.target.checked ? [...remove, m.name] : remove.filter((x) => x !== m.name)); touch(); }} />
                  <span>Remove {m.name}</span>
                </label>
              ))}
            </div>
            <h4>Illness diagnosed since joining</h4>
            {declared.map((d, i) => (
              <div className="row sub-row" key={i}>
                <select aria-label="Member" value={d.member} onChange={(e) => { setDeclared(declared.map((x, j) => (j === i ? { ...x, member: e.target.value } : x))); touch(); }}>
                  {terms.members.map((m) => <option key={m.name} value={m.name}>{m.name}</option>)}
                </select>
                <input aria-label="Illness" value={d.name} placeholder="e.g. diabetes" onChange={(e) => { setDeclared(declared.map((x, j) => (j === i ? { ...x, name: e.target.value } : x))); touch(); }} />
                <input aria-label="Diagnosed on" type="date" value={d.since} onChange={(e) => { setDeclared(declared.map((x, j) => (j === i ? { ...x, since: e.target.value } : x))); touch(); }} />
                <button type="button" className="secondary" onClick={() => { setDeclared(declared.filter((_, j) => j !== i)); touch(); }}>Remove</button>
              </div>
            ))}
            <button type="button" className="secondary" onClick={() => { setDeclared([...declared, { member: terms.members[0].name, name: "", since: addDays(today(), -180) }]); touch(); }}>Declare an illness</button>
          </>
        )}
        <h4>Add people</h4>
        {adds.length > 0 ? <MembersEditor value={adds} onChange={(v) => { setAdds(v); touch(); }} addLabel="Add another person" />
          : <button type="button" className="secondary" onClick={() => { setAdds([newMember("spouse")]); touch(); }}>Add a person to the policy</button>}

        <details>
          <summary>Change any other term (room limit, waiting periods, exclusions, insurer for a port...)</summary>
          <TermsEditor value={advanced ?? terms} onChange={(v) => { setAdvanced(v); touch(); }} />
        </details>
      </Card>

      <Card title="Sample claim to compare">
        <div className="grid">
          <Field label="Diagnosis / treatment">
            <input value={scenario.diagnosis} onChange={(e) => setSc("diagnosis", e.target.value)} placeholder="e.g. knee replacement" />
          </Field>
          <Field label="Did the condition exist before the policy started?">
            <select value={yesNoNull(scenario.is_pre_existing)} onChange={(e) => setSc("is_pre_existing", toYesNoNull(e.target.value))}>
              <option value="">Not sure</option><option value="no">No</option><option value="yes">Yes</option>
            </select>
          </Field>
          <Field label="First diagnosed on (optional)">
            <input type="date" value={scenario.condition_since ?? ""} onChange={(e) => setSc("condition_since", e.target.value || null)} />
          </Field>
          <Field label="Bill amount (₹)"><input type="number" min={1} value={scenario.bill_amount} onChange={(e) => setSc("bill_amount", num(e.target.value))} /></Field>
          <Field label="Days in a room" hint="With the room's rent, tests the room-rent limit">
            <input type="number" min={0} value={scenario.room_days} onChange={(e) => setSc("room_days", num(e.target.value))} />
          </Field>
          <Field label="Room rent per day (₹)" hint="0 = leave room rent out of the sample">
            <input type="number" min={0} value={scenario.room_rent_per_day} onChange={(e) => setSc("room_rent_per_day", num(e.target.value))} />
          </Field>
          <Field label="Of the bill: medicines and tests (₹)" hint="The rest is doctor, nursing and OT charges">
            <input type="number" min={0} value={scenario.medicines_and_tests} onChange={(e) => setSc("medicines_and_tests", num(e.target.value))} />
          </Field>
          <Field label="Admission date (optional)" hint="Default: 3 months after the change">
            <input type="date" value={scenario.admission_date ?? ""} onChange={(e) => setSc("admission_date", e.target.value || null)} />
          </Field>
          <label className="check"><input type="checkbox" checked={scenario.is_accident} onChange={(e) => setSc("is_accident", e.target.checked)} /><span>Due to an accident</span></label>
          <label className="check"><input type="checkbox" checked={scenario.for_new_member} onChange={(e) => setSc("for_new_member", e.target.checked)} /><span>For a member added on the change date</span></label>
        </div>
        <div className="row">
          <button type="button" onClick={run} disabled={busy || si <= 0 || scenario.bill_amount <= 0}>Reassess the policy</button>
          {busy && <Spinner />}
        </div>
        <ErrorBox error={error} />
      </Card>

      {result && (
        <EndorsementView result={result} footer={
          <>
            {result.approved && (
              <div className="row">
                <button type="button" onClick={issue} disabled={busy}>Approve and issue the endorsement</button>
                <span className="small muted">Saves the new version of the policy; the old version is kept for claims before {niceDate(result.effective)}.</span>
              </div>
            )}
            {!result.approved && <Notice tone="warn">The insurer would not approve this as asked. Change the request and reassess.</Notice>}
          </>
        } />
      )}
    </>
  );
}

function EndorsementView({ result, footer }: { result: EndorsementResult; footer: ReactNode }) {
  return (
    <>
      <Card title={`Reassessment ${result.number === "PREVIEW" ? "(preview)" : result.number}`}>
        <Notice tone={result.approved ? "good" : "warn"}>{result.summary}</Notice>
        {result.new_premium != null && (
          <>
            <div className="stats">
              <Stat label="Premium now (a year)" value={result.old_premium ?? 0} />
              <Stat label="New premium (a year)" value={result.new_premium} tone={result.new_premium > (result.old_premium ?? 0) ? "bad" : "good"} />
              {result.premium_due_now != null && <Stat label="Payable for this change" value={result.premium_due_now} />}
            </div>
            <table>
              <thead><tr><th>Why the premium changes</th><th className="num">Change</th></tr></thead>
              <tbody>
                <tr><td>Current premium</td><td className="num">{inr(result.old_premium)}</td></tr>
                {result.premium_changes.map((c, i) => (
                  <tr key={i}><td>{c.reason} <RuleRefs ids={c.rule_ids} /></td><td className="num">{signed(c.change)}</td></tr>
                ))}
                <tr><td><strong>New premium</strong></td><td className="num"><strong>{inr(result.new_premium)}</strong></td></tr>
              </tbody>
            </table>
          </>
        )}
        {result.underwriting.length > 0 && (
          <>
            <h4>Underwriting</h4>
            <table>
              <thead><tr><th>Who</th><th>Applies to</th><th>Decision</th><th>Why</th></tr></thead>
              <tbody>
                {result.underwriting.map((u, i) => (
                  <tr key={i}><td>{u.member}</td><td>{u.applies_to}</td><td><Badge tone={uwTone[u.decision]}>{u.decision}</Badge></td>
                    <td>{u.explanation} <RuleRefs ids={u.rule_ids} /></td></tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </Card>
      <ChangeView result={result.change} />
      <Card title="Endorsement document">
        <pre className="letter">{result.document}</pre>
        {footer}
      </Card>
    </>
  );
}

function ChangeView({ result }: { result: ChangeResult }) {
  const worse = result.changes.filter((c) => c.effect === "worse").length;
  return (
    <>
      <Card title="What changes in the cover">
        <Notice tone={worse ? "warn" : "info"}>{result.summary}</Notice>
        <div className="stats">
          <Stat label="Sample claim: insurer pays now" value={result.before.insurer_pays} />
          <Stat label="Sample claim: insurer pays after" value={result.after.insurer_pays}
            tone={result.after.insurer_pays >= result.before.insurer_pays ? "good" : "bad"} />
        </div>
        {result.changes.length > 0 ? (
          <table>
            <thead><tr><th>Term</th><th>Now</th><th>After</th><th>Effect</th><th>Why it matters</th></tr></thead>
            <tbody>
              {result.changes.map((c: TermChange, i) => (
                <tr key={i}>
                  <td><strong>{c.label}</strong></td>
                  <td>{c.before}</td>
                  <td>{c.after}</td>
                  <td><Badge tone={effectTone[c.effect]}>{effectText[c.effect]}</Badge></td>
                  <td>{c.explanation} <RuleRefs ids={c.rule_ids} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <p className="muted">No term changes. The results below show the effect of the date or the new member.</p>}
        {result.notes.map((n, i) => <Notice key={i} tone={n.level}>{n.text} <RuleRefs ids={n.rule_ids} /></Notice>)}
      </Card>

      {result.layers.length > 0 && (
        <Card title="When each part of the cover can be used">
          <p className="muted small">Accidents are covered by every part at once. Illness waits for the dates below, counted separately for each part.</p>
          <table>
            <thead><tr><th>Part of the cover</th><th className="num">Amount</th><th>Since</th><th>Most illnesses from</th><th>Listed diseases from</th><th>Pre-existing from</th></tr></thead>
            <tbody>
              {result.layers.map((l, i) => (
                <tr key={i}>
                  <td><strong>{l.label}</strong></td>
                  <td className="num">{inr(l.amount)}</td>
                  <td>{niceDate(l.since)}</td>
                  <td>{niceDate(l.initial_until)}</td>
                  <td>{niceDate(l.specific_until)}</td>
                  <td>{niceDate(l.ped_until)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      <Card title="Payout for the sample claim over time">
        <p className="muted small">The same claim, if the admission were on each date. "Without the change" assumes the policy is renewed unchanged.</p>
        <table>
          <thead><tr><th>Admission</th><th>When</th><th className="num">Without the change</th><th className="num">With the change</th><th>Note</th></tr></thead>
          <tbody>
            {result.timeline.map((p, i) => {
              const diff = p.after - p.before;
              return (
                <tr key={i} className={p.after_blocked ? "row-cut" : diff > 0 ? "row-best" : diff < 0 ? "row-review" : undefined}>
                  <td>{niceDate(p.admission_date)}</td>
                  <td>{p.label}</td>
                  <td className="num">{inr(p.before)}</td>
                  <td className="num">{inr(p.after)} {p.after_blocked && <Badge tone="bad">Not covered yet</Badge>}</td>
                  <td>{i > 0 && result.timeline[i - 1].note === p.note ? (p.note ? "As above." : "") : p.note}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <details>
          <summary>Full calculation for the sample claim after the change</summary>
          <ClaimBreakdown result={result.after} />
        </details>
      </Card>
    </>
  );
}

// ---------------------------------------------------------------- 5. versions

const kindText = { issued: "Issued", endorsement: "Endorsement", saved: "As saved" } as const;

export function VersionsList({ policy }: { policy: SavedPolicy }) {
  const [versions, setVersions] = useState<PolicyVersion[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setVersions(null);
    api.versions(policy.id).then(setVersions).catch((e) => setError((e as Error).message));
  }, [policy]);
  return (
    <Card title="Versions of this policy">
      <p className="muted small">
        Every endorsement creates a new version; older ones are kept. A claim is judged on the version in force on the
        admission date, so a change cannot reach back to an earlier admission.
      </p>
      <ErrorBox error={error} />
      {versions && versions.length === 0 && <Notice tone="info">No versions yet. Issue an endorsement, or buy a policy in Health plans.</Notice>}
      {versions && versions.length > 0 && (
        <table>
          <thead><tr><th>Version</th><th>In force from</th><th>Type</th><th className="num">Sum insured</th><th className="num">Premium</th><th>Members</th></tr></thead>
          <tbody>
            {versions.map((v) => (
              <tr key={v.version}>
                <td>{v.version}{v.version === versions[versions.length - 1].version && <> <Badge tone="good">current</Badge></>}</td>
                <td>{niceDate(v.effective_from)}</td>
                <td>{kindText[v.kind]}</td>
                <td className="num">{inr(v.terms.sum_insured)}</td>
                <td className="num">{v.premium != null ? inr(v.premium) : "-"}</td>
                <td>{v.terms.members.map((m) => m.name).join(", ") || "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {versions?.filter((v) => v.document).map((v) => (
        <details key={v.version}>
          <summary>Version {v.version}: {kindText[v.kind]} document</summary>
          <pre className="letter">{v.document}</pre>
        </details>
      ))}
    </Card>
  );
}

// ---------------------------------------------------------------- page

export function PolicyRules() {
  const { t, policies, focus } = useApp();
  const [policy, setPolicy] = useState<SavedPolicy | null>(null);
  const [part, setPart] = useState<Part>("rulebook");
  const [book, setBook] = useState<Rulebook | null>(null);
  const [raiseTo, setRaiseTo] = useState<number | null>(null);
  const [flash, setFlash] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!policy && policies.length) setPolicy(policies.find((p) => p.id === focus.healthId) ?? policies[0]);
  }, [policies, policy, focus.healthId]);

  useEffect(() => {
    setBook(null); setError(null); setRaiseTo(null);
    if (!policy) return;
    let live = true;
    api.rulebook(policy.terms).then((b) => live && setBook(b)).catch((e) => live && setError((e as Error).message));
    return () => { live = false; };
  }, [policy]);

  return (
    <div className="page">
      <h2>{t("title_rules")}</h2>
      <Card>
        <p>
          An insurance policy is a set of rules: what the insurer pays, under what conditions, how much, and how that changes when
          the policy is changed. Each rule here comes from your policy's terms or from a dated IRDAI regulation you can open.
        </p>
        <PolicyPicker value={policy} onChange={setPolicy} />
        {policy && policy.terms.sum_insured <= 0 && <Notice tone="warn">This policy has no sum insured saved.</Notice>}
        <div className="row" role="tablist" aria-label="Policy rules sections">
          {PARTS.map((p) => (
            <button type="button" key={p.id} role="tab" aria-selected={part === p.id}
              className={part === p.id ? "tab active" : "tab"} onClick={() => { setPart(p.id); setFlash(null); }}>{p.label}</button>
          ))}
        </div>
      </Card>

      <ErrorBox error={error} />
      {policy && part === "rulebook" && (book ? <RulebookView book={book} /> : !error && <Spinner label="Reading the policy rules..." />)}
      {policy && part === "eligibility" && <EligibilityForm policy={policy} />}
      {policy && part === "adequacy" && <AdequacyForm policy={policy} onRaise={(si) => { setRaiseTo(si); setPart("change"); }} />}
      {policy && part === "change" && <EndorseForm policy={policy} initialSi={raiseTo}
        onSaved={(p, message) => { setPolicy(p); setPart("versions"); setFlash(message); }} />}
      {flash && part === "versions" && <Notice tone="good">{flash}</Notice>}
      {policy && part === "versions" && <VersionsList policy={policy} />}
      {part === "irdai" && <Card title={t("rulesUsed")}><RulesTable /></Card>}
      <Disclaimer />
    </div>
  );
}
