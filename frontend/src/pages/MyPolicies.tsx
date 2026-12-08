import { useEffect, useState } from "react";
import { api } from "../api";
import { DocumentBox, StepsTable } from "../components/PricingView";
import { Badge, Card, Disclaimer, ErrorBox, NoteList, Notice, Spinner, Stat } from "../components/ui";
import { inr, niceDate, today } from "../format";
import { useApp } from "../state";
import type { Book, CustomerPolicy, CustomerVersion, RenewalResult } from "../types";
import { LINE_ICON } from "./Products";
import { addDays } from "./UpdatePolicy";

const RENEWAL_WINDOW_DAYS = 60;
const kindText = { issued: "Issued", endorsement: "Endorsement", renewal: "Renewal" } as const;
const kindTone = { issued: "info", endorsement: "warn", renewal: "good" } as const;

function Renewal({ policy, onRenewed }: { policy: CustomerPolicy; onRenewed: () => void }) {
  const [claimed, setClaimed] = useState(false);
  const [result, setResult] = useState<RenewalResult | null>(null);
  const [issued, setIssued] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const opens = addDays(policy.period_end, -RENEWAL_WINDOW_DAYS);
  const open = today() >= opens;

  async function run(preview: boolean) {
    setBusy(true); setError(null);
    try {
      setResult(await api.renew(policy.id, claimed, preview));
      setIssued(!preview);
      if (!preview) onRenewed();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (policy.line === "travel") return <p className="small muted">Travel Safe covers one trip: there is no renewal.</p>;
  if (policy.status !== "in_force") return null;
  return (
    <>
      <h4>Renewal</h4>
      <p className="small">
        The policy ends on {niceDate(policy.period_end)}. Renewal opens on {niceDate(opens)}, {RENEWAL_WINDOW_DAYS} days
        before; the preview works out next year's policy at any time and saves nothing.
      </p>
      <label className="check">
        <input type="checkbox" checked={claimed} onChange={(e) => { setClaimed(e.target.checked); setResult(null); }} />
        <span>A claim was made in this period (it affects the no-claim bonus or discount)</span>
      </label>
      <div className="row">
        <button type="button" className="secondary" disabled={busy} onClick={() => run(true)}>Preview the renewal</button>
        <button type="button" disabled={busy || !open} onClick={() => run(false)}
          title={open ? undefined : `Renewal opens on ${niceDate(opens)}`}>Renew for next year</button>
        {busy && <Spinner />}
      </div>
      <ErrorBox error={error} />
      {result && (
        <div className="subgrid wide">
          <Notice tone={issued ? "good" : "info"}>
            {issued ? `Renewed: version ${result.policy.version}, ${niceDate(result.policy.period_start)} to ${niceDate(result.policy.period_end)}.`
              : "Preview only: nothing is saved."}
          </Notice>
          <div className="stats">
            <Stat label="This period" value={result.before.total} />
            <Stat label="Next period" value={result.after.total} tone={result.after.total > result.before.total ? "bad" : "good"} />
          </div>
          <table>
            <thead><tr><th>At renewal</th><th>Now</th><th>Next year</th></tr></thead>
            <tbody>{result.changes.map((c, i) => <tr key={i}><td>{c.label}</td><td>{c.before}</td><td><strong>{c.after}</strong></td></tr>)}</tbody>
          </table>
          <NoteList notes={result.notes} />
          <details><summary>How next year's premium is worked out</summary><StepsTable steps={result.after.steps} /></details>
          <DocumentBox text={result.document} filename={`${result.policy.number}-renewal${issued ? "" : "-preview"}.txt`} />
        </div>
      )}
    </>
  );
}

function PolicyDetails({ policy }: { policy: CustomerPolicy }) {
  const { go, refreshCustomers } = useApp();
  const [versions, setVersions] = useState<CustomerVersion[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setVersions(null);
    api.customerVersions(policy.id).then((v) => live && setVersions(v)).catch((e) => live && setError((e as Error).message));
    return () => { live = false; };
  }, [policy.id, policy.version]);

  return (
    <Card title={<>{LINE_ICON[policy.line]} {policy.product_name} {policy.number}: {policy.holder}</>}
      actions={policy.status === "in_force" && <button type="button" onClick={() => go("update", { policyId: policy.id })}>Update this policy</button>}>
      <div className="stats">
        <Stat label="Premium for the period" value={policy.premium} />
        <div className="stat"><span className="stat-label">Current period</span>
          <span className="stat-value small-value">{niceDate(policy.period_start)} to {niceDate(policy.period_end)}</span></div>
        <div className="stat"><span className="stat-label">With us since</span>
          <span className="stat-value small-value">{niceDate(policy.inception)}</span></div>
        <div className="stat"><span className="stat-label">Claim-free years</span>
          <span className="stat-value small-value">{policy.claim_free_years}</span></div>
      </div>
      {policy.conditions.length > 0 && <Notice tone="info">Open conditions: {policy.conditions.join(" ")}</Notice>}
      <h4>Versions</h4>
      <p className="small muted">
        Every change and renewal is a new version; the old ones are kept. A claim is settled on the version in force on the
        day it happened.
      </p>
      <ErrorBox error={error} />
      {!versions && !error && <Spinner />}
      {versions && (
        <table>
          <thead><tr><th>Version</th><th>Number</th><th>From</th><th>What</th><th className="num">Premium</th><th className="num">Charged</th></tr></thead>
          <tbody>
            {versions.map((v) => (
              <tr key={v.version}>
                <td>{v.version} <Badge tone={kindTone[v.kind]}>{kindText[v.kind]}</Badge>
                  {v.version === versions[versions.length - 1].version && <> <Badge tone="good">current</Badge></>}</td>
                <td className="small">{v.number}</td>
                <td>{niceDate(v.effective_from)}</td>
                <td>{v.title}</td>
                <td className="num">{inr(v.premium)}</td>
                <td className="num">{v.charged < 0 ? `refund ${inr(-v.charged)}` : inr(v.charged)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {versions?.slice().reverse().map((v) => (
        <DocumentBox key={v.version} text={v.document} filename={`${v.number}.txt`} />
      ))}
      <Renewal policy={policy} onRenewed={() => void refreshCustomers()} />
    </Card>
  );
}

function BookView({ book }: { book: Book }) {
  return (
    <Card title="The insurer's view: our book of business">
      <div className="stats">
        <div className="stat"><span className="stat-label">Policies in force</span><span className="stat-value">{book.policies}</span></div>
        <Stat label="Premium in force" value={book.premium} />
        <div className="stat"><span className="stat-label">Changes made (endorsements)</span><span className="stat-value">{book.changes}</span></div>
      </div>
      {book.lines.length > 0 && (
        <table>
          <thead><tr><th>Product</th><th className="num">Policies</th><th className="num">Premium</th></tr></thead>
          <tbody>
            {book.lines.map((l) => (
              <tr key={l.product_id}><td>{LINE_ICON[l.line]} {l.product_name}</td><td className="num">{l.policies}</td><td className="num">{inr(l.premium)}</td></tr>
            ))}
          </tbody>
        </table>
      )}
      {book.recent.length > 0 && (
        <details>
          <summary>Latest issues, changes and renewals ({book.recent.length})</summary>
          <table>
            <thead><tr><th>From</th><th>Policy</th><th>Holder</th><th>What</th><th className="num">Charged</th></tr></thead>
            <tbody>
              {book.recent.map((e, i) => (
                <tr key={i}>
                  <td>{niceDate(e.effective)}</td><td className="small">{e.number}</td><td>{e.holder}</td>
                  <td>{e.title}</td><td className="num">{e.charged < 0 ? `refund ${inr(-e.charged)}` : inr(e.charged)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
    </Card>
  );
}

const SAMPLES: [string, string][] = [
  ["home-shield", "Home: Anita, 5 years"], ["car-secure", "Car: Vikram, 3 years"], ["term-life", "Life: Arjun, 4 years"],
  ["travel-safe", "Travel: Meera"], ["renters-shield", "Renters: Kabir"], ["bike-secure", "Two-wheeler: Priya"],
  ["accident-guard", "Accident: Suresh"],
];

export function MyPolicies() {
  const { t, focus, go, customers, refreshCustomers, policies, refreshPolicies } = useApp();
  const [selected, setSelected] = useState<number | null>(focus.policyId ?? null);
  const [book, setBook] = useState<Book | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { void refreshCustomers(); void refreshPolicies(); }, [refreshCustomers, refreshPolicies]);
  useEffect(() => { api.book().then(setBook).catch(() => setBook(null)); }, [customers, policies]);
  useEffect(() => { if (focus.policyId) setSelected(focus.policyId); }, [focus.policyId]);

  async function act(key: string, fn: () => Promise<unknown>) {
    setBusy(key); setError(null);
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }
  const addSample = (id: string) => act(id, async () => {
    const p = await api.samplePolicy(id);
    await refreshCustomers();
    setSelected(p.id);
  });
  const remove = (p: CustomerPolicy) => {
    if (!window.confirm(`Delete ${p.number} (${p.holder}) and all its versions? This cannot be undone.`)) return;
    void act(`del${p.id}`, async () => {
      await api.deleteCustomerPolicy(p.id);
      if (selected === p.id) setSelected(null);
      await refreshCustomers();
    });
  };
  const removeHealth = (id: number, name: string) => {
    if (!window.confirm(`Delete the health policy "${name}" and its versions? This cannot be undone.`)) return;
    void act(`h${id}`, async () => { await api.deletePolicy(id); await refreshPolicies(); });
  };

  const policy = customers.find((c) => c.id === selected) ?? null;
  return (
    <div className="page">
      <h2>{t("title_policies")}</h2>
      {book && <BookView book={book} />}
      <Card title="Customers' policies">
        <div className="row">
          <span className="small muted">Add a sample customer (issued years ago and renewed every year by the engines):</span>
          {SAMPLES.map(([id, label]) => (
            <button type="button" key={id} className="secondary" disabled={busy !== null} onClick={() => addSample(id)}>
              {busy === id ? "Creating..." : label}
            </button>
          ))}
        </div>
        <ErrorBox error={error} />
        {customers.length === 0 ? (
          <Notice tone="info">
            No policies yet. Add a sample customer above or{" "}
            <button type="button" className="link" onClick={() => go("products")}>buy one of our policies</button>.
          </Notice>
        ) : (
          <table>
            <thead><tr><th>Policy</th><th>Holder</th><th>Period</th><th className="num">Premium</th><th>Version</th><th></th></tr></thead>
            <tbody>
              {customers.map((c) => (
                <tr key={c.id} className={c.id === selected ? "row-best" : undefined}>
                  <td>{LINE_ICON[c.line]} {c.product_name}<br /><span className="small muted">{c.number}</span></td>
                  <td>{c.holder}</td>
                  <td className="small">{niceDate(c.period_start)} to {niceDate(c.period_end)}
                    {c.status === "cancelled" && <> <Badge tone="muted">cancelled</Badge></>}</td>
                  <td className="num">{inr(c.premium)}</td>
                  <td>{c.version}</td>
                  <td className="num">
                    <div className="row" style={{ justifyContent: "flex-end", margin: 0 }}>
                      <button type="button" className="secondary" onClick={() => setSelected(c.id === selected ? null : c.id)}>
                        {c.id === selected ? "Hide" : "Versions"}
                      </button>
                      {c.status === "in_force" && <button type="button" className="secondary" onClick={() => go("update", { policyId: c.id })}>Update</button>}
                      <button type="button" className="secondary danger" disabled={busy !== null} onClick={() => remove(c)}>Delete</button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      {policy && <PolicyDetails key={policy.id} policy={policy} />}

      <Card title="Health policies">
        {policies.length === 0 ? (
          <p className="small muted">
            None yet. <button type="button" className="link" onClick={() => go("plans")}>Buy a health plan</button>: it is
            saved here with its versions.
          </p>
        ) : (
          <table>
            <thead><tr><th>Policy</th><th className="num">Sum insured</th><th>Period</th><th></th></tr></thead>
            <tbody>
              {policies.map((p) => (
                <tr key={p.id}>
                  <td>🩺 {p.name}<br /><span className="small muted">{p.terms.insurer ?? ""}</span></td>
                  <td className="num">{inr(p.terms.sum_insured)}</td>
                  <td className="small">{p.terms.period_start ? `${niceDate(p.terms.period_start)} to ${niceDate(p.terms.period_end)}` : "-"}</td>
                  <td className="num">
                    <div className="row" style={{ justifyContent: "flex-end", margin: 0 }}>
                      <button type="button" className="secondary" onClick={() => go("rules", { healthId: p.id })}>Rules and versions</button>
                      <button type="button" className="secondary" onClick={() => go("update", { healthId: p.id })}>Update</button>
                      <button type="button" className="secondary danger" disabled={busy !== null} onClick={() => removeHealth(p.id, p.name)}>Delete</button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Disclaimer />
    </div>
  );
}
