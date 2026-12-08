import { useEffect, useState } from "react";
import { api } from "../api";
import { Card, Disclaimer, Notice } from "../components/ui";
import { useApp, type Tab } from "../state";
import type { Alert } from "../types";

const FEATURES: { tab: Tab; icon: string; title: string; text: string }[] = [
  { tab: "products", icon: "🏛️", title: "Our policies", text: "Ten policies: home, renters, car, two-wheeler, term life, personal accident, travel and three health plans. What each covers, what the customer and the insurer gain, a step-by-step quote, and buying it." },
  { tab: "update", icon: "🔄", title: "Update a policy", text: "Renovated the house, fitted a CNG kit, married, had a child, changed jobs, extended a trip? See how it affects the cover, what must change, the new premium and what you pay now, then approve the endorsement." },
  { tab: "policies", icon: "📄", title: "My policies", text: "Every policy with all its versions and documents: issued, endorsed, renewed. Preview next year's renewal with the no-claim bonus or inflation guard, and see the insurer's book." },
  { tab: "journey", icon: "🧭", title: "Policy stories", text: "A home insured five years ago, then renovated: how the cover fell behind, what the renovation changes, and what the update is worth in a claim. Also a family's health policy from purchase to endorsement." },
  { tab: "plans", icon: "🩺", title: "Health plans", text: "The three health plans as the insurer defines them: cover rules, prices by age and zone, and underwriting. Get a quote step by step and buy." },
  { tab: "rules", icon: "📜", title: "Health policy rules", text: "A health policy as a rulebook: whether a claim meets every condition, whether the cover is still enough, and endorsements with every version kept." },
  { tab: "protect", icon: "🛡️", title: "Protect your cover", text: "What to declare when buying or porting health cover, so a claim is never refused for non-disclosure, and how to stay covered when you change jobs or retire." },
];

export function Home() {
  const { go, t, customers, policies } = useApp();
  const [alerts, setAlerts] = useState<Alert[]>([]);
  useEffect(() => { api.alerts().then(setAlerts).catch(() => setAlerts([])); }, [customers, policies]);

  return (
    <div className="page">
      <section className="hero">
        <h2>{t("appTagline")}</h2>
        <p>
          Saathi Insurance is a demonstration insurer with ten policies. A policy is bought for the life you have on that
          day. When life changes (a renovation, a new car, a marriage, a child, a new job), the cover must change too, or a
          claim is cut when it matters most. For every change, the app works out what it does to the cover, what must change
          in the policy, whether the premium goes up or down, and which benefits to add or drop.
        </p>
        <div className="row">
          <button type="button" onClick={() => go("journey")}>See the example: a house renovated after five years</button>
          <button type="button" className="secondary" onClick={() => go("update")}>Update a policy</button>
          <button type="button" className="secondary" onClick={() => go("products")}>Browse our policies</button>
        </div>
      </section>

      {alerts.length > 0 && (
        <Card title="Needs attention">
          {alerts.slice(0, 8).map((a, i) => (
            <Notice key={i} tone={a.level}>
              <strong>{a.title}:</strong> {a.text}{" "}
              <button type="button" className="link" onClick={() => go(a.tab)}>Open</button>
            </Notice>
          ))}
          {alerts.length > 8 && <p className="small muted">And {alerts.length - 8} more.</p>}
        </Card>
      )}

      <div className="feature-grid">
        {FEATURES.map((f) => (
          <button type="button" key={f.tab} className="feature" onClick={() => go(f.tab)}>
            <span className="feature-icon" aria-hidden>{f.icon}</span>
            <strong>{f.title}</strong>
            <span>{f.text}</span>
          </button>
        ))}
      </div>

      <Card title="How it works">
        <ul className="plain">
          <li><strong>The code calculates, step by step.</strong> Every premium is shown as a list of steps with the running
            amount, and every change shows the premium before and after, so nothing is a black box.</li>
          <li><strong>Only what the change brings is underwritten.</strong> A renovation that raises the sum insured by more
            than half needs a survey; more life cover than the income supports goes to an underwriter; hire or taxi use of a
            private car is declined. Everything else is approved at once.</li>
          <li><strong>You pay only for the days left.</strong> A change in the middle of the year is charged or refunded pro
            rata, and the endorsement is a new version: the old one is kept for anything that happened before.</li>
          <li><strong>Rules with dates and sources.</strong> GST on life premiums ended on 22 September 2025; motor
            third-party rates follow the government's notification in force from 1 June 2022. Each rule can be opened to its source.</li>
        </ul>
      </Card>
      <Disclaimer />
    </div>
  );
}
