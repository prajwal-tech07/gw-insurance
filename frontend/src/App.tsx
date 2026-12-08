import { Home } from "./pages/Home";
import { Journey } from "./pages/Journey";
import { MyPolicies } from "./pages/MyPolicies";
import { Plans } from "./pages/Plans";
import { PolicyRules } from "./pages/PolicyRules";
import { Products } from "./pages/Products";
import { Protect } from "./pages/Protect";
import { UpdatePolicy } from "./pages/UpdatePolicy";
import { AppProvider, useApp, type Tab } from "./state";

const TABS: Tab[] = ["home", "products", "policies", "update", "journey", "plans", "rules", "protect"];

const PAGES: Record<Tab, () => JSX.Element> = {
  home: Home, products: Products, policies: MyPolicies, update: UpdatePolicy, journey: Journey, plans: Plans,
  rules: PolicyRules, protect: Protect,
};

function Shell() {
  const { tab, setTab, lang, setLang, t, health } = useApp();
  const Page = PAGES[tab];
  return (
    <>
      <header className="topbar">
        <div className="brand">
          <span className="logo" aria-hidden>₹</span>
          <div>
            <h1>ClaimSaathi</h1>
            <span className="tag">{t("brandTag")}</span>
          </div>
        </div>
        <div className="row">
          {health === null && <span className="badge badge-bad">server offline</span>}
          <button type="button" className="secondary" onClick={() => setLang(lang === "en" ? "hi" : "en")} aria-label="Switch language">
            {lang === "en" ? "हिंदी" : "English"}
          </button>
        </div>
      </header>
      <nav className="tabs" aria-label="Sections">
        {TABS.map((id) => (
          <button type="button" key={id} className={id === tab ? "tab active" : "tab"} aria-current={id === tab ? "page" : undefined}
            onClick={() => setTab(id)}>
            {t(`nav_${id}`)}
          </button>
        ))}
      </nav>
      <main>
        <Page key={tab} />
      </main>
      <footer className="footer">{t("footer")}</footer>
    </>
  );
}

export default function App() {
  return (
    <AppProvider>
      <Shell />
    </AppProvider>
  );
}
