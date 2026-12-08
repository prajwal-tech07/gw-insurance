import { useEffect, useState } from "react";
import { api } from "../api";
import { AddonPicker, FieldGrid, toAnswers, toRaw, type Raw } from "../components/ProductForm";
import { DocumentBox, PricingView } from "../components/PricingView";
import { Badge, Card, Disclaimer, ErrorBox, Field, Notice, RuleRefs, Spinner } from "../components/ui";
import { today } from "../format";
import { useApp } from "../state";
import type { IssuedPolicy, Pricing, Product, ProductLine } from "../types";

export const LINE_ICON: Record<ProductLine, string> = {
  home: "🏠", motor: "🚗", life: "🛡️", accident: "🦺", travel: "✈️", health: "🩺",
};

function ProductDetails({ product }: { product: Product }) {
  const { go, refreshCustomers } = useApp();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function trySample(eventKey: string) {
    setBusy(eventKey); setError(null);
    try {
      const p = await api.samplePolicy(product.id);
      await refreshCustomers();
      go("update", { policyId: p.id, eventKey });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <>
      <Card title={<>{LINE_ICON[product.line]} {product.name}</>} actions={<Badge tone="muted">{product.term}</Badge>}>
        <p><strong>{product.tagline}</strong></p>
        <p>{product.description}</p>
        <p className="small muted">For: {product.for_whom}</p>
        <div className="three-col">
          <div>
            <h4>What it covers</h4>
            <ul>{product.sections.map((s) => <li key={s.name}><strong>{s.name}:</strong> {s.what}</li>)}</ul>
          </div>
          {product.addons.length > 0 && (
            <div>
              <h4>Add-ons</h4>
              <ul>{product.addons.map((a) => <li key={a.key}><strong>{a.name}</strong> ({a.price}): {a.what}</li>)}</ul>
            </div>
          )}
          <div>
            <h4>Not covered</h4>
            <ul>{product.exclusions.map((x) => <li key={x}>{x}</li>)}</ul>
          </div>
        </div>
        <div className="three-col">
          <div>
            <h4>What the customer gains</h4>
            <ul>{product.customer_benefits.map((x) => <li key={x}>{x}</li>)}</ul>
          </div>
          <div>
            <h4>What the insurer gains</h4>
            <ul>{product.insurer_benefits.map((x) => <li key={x}>{x}</li>)}</ul>
          </div>
        </div>
        {product.gst_note && <p className="small muted">Tax: {product.gst_note} <RuleRefs ids={product.rule_ids.filter((r) => r.startsWith("GST"))} /></p>}
        {product.rule_ids.length > 0 && <p className="small">Rules behind it: <RuleRefs ids={product.rule_ids} /></p>}
      </Card>

      <Card title="When your life changes">
        <p className="small muted">
          Each change below is worked out by the engine: what it does to the cover, what must change in the policy, the
          new premium and what is payable now, and an example claim with and without the update.
        </p>
        <ErrorBox error={error} />
        <table>
          <tbody>
            {product.events.map((e) => (
              <tr key={e.key}>
                <td style={{ width: "30%" }}><strong>{e.title}</strong></td>
                <td>{e.what}</td>
                <td className="num">
                  {product.plan_id ? null : (
                    <button type="button" className="secondary" disabled={busy !== null} onClick={() => trySample(e.key)}>
                      {busy === e.key ? "Creating..." : "Try on a sample customer"}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {product.plan_id && (
          <Notice tone="info">
            Health plans are priced, bought and changed by the health plan engine.{" "}
            <button type="button" className="link" onClick={() => go("plans")}>Get a quote on Health plans</button>, then
            change the policy on <button type="button" className="link" onClick={() => go("update")}>Update a policy</button>.
          </Notice>
        )}
      </Card>
      {!product.plan_id && <BuyForm product={product} />}
    </>
  );
}

function BuyForm({ product }: { product: Product }) {
  const { go, refreshCustomers } = useApp();
  const [holder, setHolder] = useState(product.example_holder);
  const [start, setStart] = useState(today());
  const [risk, setRisk] = useState<Raw>(() => toRaw(product.risk_fields, product.example_risk));
  const [cover, setCover] = useState<Raw>(() => toRaw(product.cover_fields, product.example_cover));
  const [addons, setAddons] = useState<string[]>(() => (product.example_cover.addons as string[] | undefined) ?? []);
  const [quote, setQuote] = useState<Pricing | null>(null);
  const [issued, setIssued] = useState<IssuedPolicy | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const touch = () => { setQuote(null); setIssued(null); setError(null); };
  function fill(example: boolean) {
    touch();
    setHolder(example ? product.example_holder : "");
    setRisk(toRaw(product.risk_fields, example ? product.example_risk : {}));
    setCover(toRaw(product.cover_fields, example ? product.example_cover : {}));
    setAddons(example ? (product.example_cover.addons as string[] | undefined) ?? [] : []);
  }
  const body = () => ({
    holder, start, risk: toAnswers(product.risk_fields, risk), cover: { ...toAnswers(product.cover_fields, cover), addons },
  });

  async function run(buy: boolean) {
    setBusy(true); setError(null);
    try {
      if (buy) {
        const r = await api.productBuy(product.id, body());
        setIssued(r); setQuote(r.pricing);
        await refreshCustomers();
      } else {
        setQuote(await api.productQuote(product.id, body()));
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title={`Get a quote and buy ${product.name}`}
      actions={<>
        <button type="button" className="secondary" onClick={() => fill(true)}>Fill with the example</button>
        <button type="button" className="secondary" onClick={() => fill(false)}>Clear</button>
      </>}>
      <div className="grid">
        <Field label="Policyholder"><input value={holder} onChange={(e) => { setHolder(e.target.value); touch(); }} /></Field>
        <Field label="Cover starts" hint={product.line === "travel" ? "The day you buy; the trip dates set the cover" : undefined}>
          <input type="date" min={today()} value={start} onChange={(e) => { setStart(e.target.value); touch(); }} />
        </Field>
      </div>
      <h4>About {product.line === "motor" ? "the vehicle" : product.line === "travel" ? "the trip" : product.line === "home" ? "the home" : "you"}</h4>
      <FieldGrid specs={product.risk_fields} raw={risk} onChange={(r) => { setRisk(r); touch(); }} />
      {product.cover_fields.length > 0 && <h4>Cover</h4>}
      <FieldGrid specs={product.cover_fields} raw={cover} onChange={(c) => { setCover(c); touch(); }} />
      {product.addons.length > 0 && <h4>Add-ons</h4>}
      <AddonPicker addons={product.addons} chosen={addons} onChange={(a) => { setAddons(a); touch(); }} />
      <div className="row">
        <button type="button" disabled={busy} onClick={() => run(false)}>Get a quote</button>
        {quote && !issued && (quote.decision === "accept" || quote.decision === "inspect") && (
          <button type="button" disabled={busy || !holder.trim()} onClick={() => run(true)}>Buy this policy</button>
        )}
        {busy && <Spinner />}
      </div>
      {quote && !holder.trim() && !issued && <p className="small muted">Enter the policyholder's name to buy.</p>}
      <ErrorBox error={error} />
      {quote && !issued && (
        <>
          <h4>Your quote</h4>
          <PricingView pricing={quote} />
          {(quote.decision === "refer" || quote.decision === "decline") && (
            <Notice tone="warn">This proposal cannot be issued online: {quote.decision === "refer"
              ? "an underwriter must look at it first." : "the product cannot cover it."} Change the details above.</Notice>
          )}
        </>
      )}
      {issued && (
        <>
          <Notice tone="good">
            Policy <strong>{issued.policy.number}</strong> issued to {issued.policy.holder}: version 1, premium paid for the
            year. {issued.policy.conditions.length > 0 && <>Conditions: {issued.policy.conditions.join("; ")}</>}
          </Notice>
          <div className="row">
            <button type="button" onClick={() => go("update", { policyId: issued.policy.id })}>Update it when life changes</button>
            <button type="button" className="secondary" onClick={() => go("policies", { policyId: issued.policy.id })}>See it in My policies</button>
          </div>
          <DocumentBox text={issued.document} filename={`${issued.policy.number}-schedule.txt`} open />
        </>
      )}
    </Card>
  );
}

export function Products() {
  const { t, focus } = useApp();
  const [products, setProducts] = useState<Product[] | null>(null);
  const [selected, setSelected] = useState<string | null>(focus.productId ?? null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { api.products().then(setProducts).catch((e) => setError((e as Error).message)); }, []);
  useEffect(() => { if (focus.productId) setSelected(focus.productId); }, [focus.productId]);

  const product = products?.find((p) => p.id === selected) ?? null;
  return (
    <div className="page">
      <h2>{t("title_products")}</h2>
      <Card>
        <p>
          Saathi Insurance, a demonstration insurer, sells ten policies. Each is designed so that both sides gain: the
          customer gets cover that fits and is told what to change when life changes; the insurer gets risks that are
          declared and priced correctly, so claims are paid without disputes. Choose a policy to see it, price it and buy it.
        </p>
      </Card>
      <ErrorBox error={error} />
      {!products && !error && <Spinner label="Loading the policies..." />}
      {products && (
        <div className="feature-grid">
          {products.map((p) => (
            <button type="button" key={p.id} className={`feature ${p.id === selected ? "feature-active" : ""}`}
              aria-pressed={p.id === selected} onClick={() => setSelected(p.id === selected ? null : p.id)}>
              <span className="feature-icon" aria-hidden>{LINE_ICON[p.line]}</span>
              <strong>{p.name}</strong>
              <span>{p.tagline}</span>
              <span className="small">{p.events.length} life changes handled · {p.term}</span>
            </button>
          ))}
        </div>
      )}
      {product && <ProductDetails key={product.id} product={product} />}
      <Disclaimer />
    </div>
  );
}
