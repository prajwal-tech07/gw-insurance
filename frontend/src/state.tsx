import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "./api";
import { translate, type Lang } from "./i18n";
import type { CustomerPolicy, Health, Rule, SavedPolicy } from "./types";

export type Tab = "home" | "products" | "policies" | "update" | "journey" | "plans" | "rules" | "protect";

/** What a page was opened for: a product to show, or a policy to change. */
export interface Focus {
  productId?: string;
  /** A customer's policy (home, motor, life, accident, travel). */
  policyId?: number;
  /** A health policy. */
  healthId?: number;
  /** The change to start with on Update a policy. */
  eventKey?: string;
}

interface AppState {
  tab: Tab;
  focus: Focus;
  /** Open a page, optionally on a given product or policy. */
  go: (tab: Tab, focus?: Focus) => void;
  setTab: (t: Tab) => void;
  lang: Lang;
  setLang: (l: Lang) => void;
  t: (key: string) => string;
  health: Health | null;
  rules: Record<string, Rule>;
  /** Health policies. */
  policies: SavedPolicy[];
  refreshPolicies: () => Promise<void>;
  /** Customers' policies for the other products. */
  customers: CustomerPolicy[];
  refreshCustomers: () => Promise<void>;
}

const Ctx = createContext<AppState | null>(null);

function storedLang(): Lang {
  try {
    return localStorage.getItem("claimsaathi.lang") === "hi" ? "hi" : "en";
  } catch {
    return "en";
  }
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [tab, setTabState] = useState<Tab>("home");
  const [focus, setFocus] = useState<Focus>({});
  const [lang, setLangState] = useState<Lang>(storedLang);
  const [health, setHealth] = useState<Health | null>(null);
  const [rules, setRules] = useState<Record<string, Rule>>({});
  const [policies, setPolicies] = useState<SavedPolicy[]>([]);
  const [customers, setCustomers] = useState<CustomerPolicy[]>([]);

  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    try {
      localStorage.setItem("claimsaathi.lang", l);
    } catch {
      /* storage unavailable */
    }
  }, []);

  const go = useCallback((t: Tab, f: Focus = {}) => {
    setFocus(f);
    setTabState(t);
    window.scrollTo({ top: 0 });
  }, []);
  const setTab = useCallback((t: Tab) => go(t), [go]);

  const refreshPolicies = useCallback(async () => {
    try {
      setPolicies(await api.listPolicies());
    } catch {
      setPolicies([]);
    }
  }, []);

  const refreshCustomers = useCallback(async () => {
    try {
      setCustomers(await api.customerPolicies());
    } catch {
      setCustomers([]);
    }
  }, []);

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth(null));
    api.rules().then((list) => setRules(Object.fromEntries(list.map((r) => [r.id, r])))).catch(() => setRules({}));
    void refreshPolicies();
    void refreshCustomers();
  }, [refreshPolicies, refreshCustomers]);

  const value = useMemo<AppState>(() => ({
    tab, focus, go, setTab, lang, setLang, t: (key: string) => translate(lang, key), health, rules, policies,
    refreshPolicies, customers, refreshCustomers,
  }), [tab, focus, go, setTab, lang, setLang, health, rules, policies, refreshPolicies, customers, refreshCustomers]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp(): AppState {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useApp must be used inside AppProvider");
  return ctx;
}
