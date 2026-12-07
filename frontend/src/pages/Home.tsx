import { useEffect, useState } from "react";
import { api } from "../api";
import { useApp, type Tab } from "../state";
import { Card, Disclaimer, Notice } from "../components/ui";
import type { Alert } from "../types";

const FEATURES: { tab: Tab; icon: string; title: string; text: string }[] = [
  { tab: "journey", icon: "🧭", title: "1. Policy journey (demo)", text: "One family's health policy from purchase to claim, life changes, reassessment and endorsement, worked out live by the rules engine." },
  { tab: "plans", icon: "🏛️", title: "2. Insurance plans", text: "As the insurer: define plans, cover rules, prices and underwriting. As a customer: get a premium quote step by step and buy." },
  { tab: "policies", icon: "📄", title: "3. Decode your policy", text: "Upload the policy PDF. Every term is shown with the page and the exact sentence it came from, plus benefits you may not be using and renewal reminders." },
  { tab: "rules", icon: "📜", title: "4. Policy rules, claims and changes", text: "Your policy as a rulebook; whether a claim meets every condition; whether your cover is still enough; and endorsements with the new premium and versions kept." },
  { tab: "protect", icon: "🛡️", title: "5. Protect your cover", text: "What you must declare when buying or porting (so a claim is never rejected for non-disclosure), and how to stay covered when you change jobs or retire." },
  { tab: "estimate", icon: "🏥", title: "6. Before admission", text: "Enter the hospital's estimate and room options. See what the insurer pays and which room avoids the proportionate cut." },
  { tab: "bill", icon: "🧾", title: "7. Check the final bill", text: "Each bill line is checked against IRDAI's Lists I-IV and your limits, step by step, with the rule behind every cut." },
  { tab: "audit", icon: "🔍", title: "8. Settlement audit", text: "Partly paid? Check every deduction in the insurer's settlement against your bill, your policy and IRDAI's rules, and see how much to ask back." },
  { tab: "multi", icon: "🔀", title: "9. Several policies", text: "Company policy, personal policy and super top-up: find the claim order that leaves you paying least and keeps your bonus." },
  { tab: "rejection", icon: "⚖️", title: "10. Claim rejected?", text: "Paste the insurer's letter. Each reason is checked against dated IRDAI rules and similar consumer court rulings." },
  { tab: "complaints", icon: "📨", title: "11. Complain and track", text: "Get the insurer letter, Bima Bharosa text and Ombudsman complaint, then track every deadline." },
];

export function Home() {
  const { setTab, t, health, policies } = useApp();
  const [alerts, setAlerts] = useState<Alert[]>([]);
  useEffect(() => { api.alerts().then(setAlerts).catch(() => setAlerts([])); }, [policies]);

  return (
    <div className="page">
      <section className="hero">
        <h2>{t("appTagline")}</h2>
        <p>
          Most claims are approved, but many are paid only in part, and claims are rejected for illnesses left off the
          proposal form. ClaimSaathi explains how your policy is defined and changes, shows the cuts before they happen,
          checks every deduction after, and helps you get back what was wrongly cut.
        </p>
        <div className="row">
          <button type="button" onClick={() => setTab("policies")}>Start with your policy</button>
          <button type="button" className="secondary" onClick={() => setTab("audit")}>My claim was paid only in part</button>
          <button type="button" className="secondary" onClick={() => setTab("rejection")}>My claim was rejected</button>
        </div>
      </section>

      {alerts.length > 0 && (
        <Card title="Needs your attention">
          {alerts.slice(0, 8).map((a, i) => (
            <Notice key={i} tone={a.level}>
              <strong>{a.title}:</strong> {a.text}{" "}
              <button type="button" className="link" onClick={() => setTab(a.tab)}>Open</button>
            </Notice>
          ))}
          {alerts.length > 8 && <p className="small muted">And {alerts.length - 8} more.</p>}
        </Card>
      )}

      <div className="feature-grid">
        {FEATURES.map((f) => (
          <button type="button" key={f.tab} className="feature" onClick={() => setTab(f.tab)}>
            <span className="feature-icon" aria-hidden>{f.icon}</span>
            <strong>{f.title}</strong>
            <span>{f.text}</span>
          </button>
        ))}
      </div>

      <Card title="How it works">
        <ul className="plain">
          <li><strong>The AI reads, the code calculates.</strong> Payouts are worked out by fixed rules you can see, never guessed by a model.</li>
          <li><strong>Rules with dates.</strong> Each IRDAI rule has its start and end date, so the version in force on your claim date is used.</li>
          <li><strong>Your documents are not stored.</strong> Files are read in memory; only the policy terms, complaints and trackers you save are kept on this computer.</li>
          <li>
            Reader: {health ? (health.ai_enabled ? `rules + AI cross-check (${health.ai_model})` : "rule-based (free, offline). Add an API key to turn on the AI cross-check.") : "connecting..."}
            {health && !health.ocr_available && " Photo/scanned-page reading is off (Tesseract not installed)."}
          </li>
        </ul>
      </Card>
      <Disclaimer />
    </div>
  );
}
