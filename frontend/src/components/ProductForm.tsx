import { inr } from "../format";
import type { AddOnSpec, Answers, FieldSpec } from "../types";
import { Field } from "./ui";

/** What the person typed, field by field: kept as text so "6." or "1,00,000" can be typed freely. */
export type Raw = Record<string, string | boolean>;

const isNumericSelect = (spec: FieldSpec) => spec.options.length > 0 && spec.options.every((o) => /^\d+$/.test(o.value));
const clean = (s: string) => s.replace(/[,\s₹]/g, "");

/** Saved answers (numbers, booleans, dates) as form text. */
export function toRaw(specs: FieldSpec[], answers: Answers): Raw {
  const raw: Raw = {};
  for (const s of specs) {
    const v = answers[s.key] ?? s.default;
    raw[s.key] = s.kind === "bool" ? Boolean(v) : v == null ? "" : String(v);
  }
  return raw;
}

/** Form text as answers for the API. Empty fields are left out, so the engine uses its default or recommendation. */
export function toAnswers(specs: FieldSpec[], raw: Raw): Answers {
  const out: Answers = {};
  for (const s of specs) {
    const v = raw[s.key];
    if (s.kind === "bool") {
      out[s.key] = Boolean(v);
      continue;
    }
    const text = typeof v === "string" ? v.trim() : "";
    if (text === "") continue;
    if (s.kind === "money" || s.kind === "number") {
      const n = Number(clean(text));
      out[s.key] = Number.isFinite(n) ? n : text; // the server explains a bad number
    } else if (s.kind === "select" && isNumericSelect(s)) {
      out[s.key] = Number(text);
    } else {
      out[s.key] = text;
    }
  }
  return out;
}

/** One question, drawn from the engine's description of it. */
export function FieldInput({ spec, value, onChange }: { spec: FieldSpec; value: string | boolean | undefined; onChange: (v: string | boolean) => void }) {
  if (spec.kind === "bool") {
    return (
      <div className="field">
        <label className="check">
          <input type="checkbox" checked={Boolean(value)} onChange={(e) => onChange(e.target.checked)} />
          <span>{spec.label}</span>
        </label>
        {spec.hint && <span className="field-hint">{spec.hint}</span>}
      </div>
    );
  }
  const text = typeof value === "string" ? value : "";
  let hint = spec.hint;
  if (spec.kind === "money" && text.trim() !== "" && Number.isFinite(Number(clean(text)))) {
    hint = `${inr(Number(clean(text)))}${spec.hint ? ` · ${spec.hint}` : ""}`;
  }
  const label = spec.optional ? `${spec.label} (optional)` : spec.label;
  if (spec.kind === "select") {
    return (
      <Field label={label} hint={hint || undefined}>
        <select value={text} onChange={(e) => onChange(e.target.value)}>
          {(spec.optional || text === "") && <option value="">{spec.optional ? "No change / not given" : "Choose"}</option>}
          {spec.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
      </Field>
    );
  }
  if (spec.kind === "date") {
    return (
      <Field label={label} hint={hint || undefined}>
        <input type="date" value={text} onChange={(e) => onChange(e.target.value)} />
      </Field>
    );
  }
  const numeric = spec.kind === "money" || spec.kind === "number";
  return (
    <Field label={label} hint={hint || undefined}>
      <input value={text} inputMode={numeric ? "decimal" : undefined} onChange={(e) => onChange(e.target.value)} />
    </Field>
  );
}

/** A grid of questions. */
export function FieldGrid({ specs, raw, onChange }: { specs: FieldSpec[]; raw: Raw; onChange: (raw: Raw) => void }) {
  if (!specs.length) return null;
  return (
    <div className="grid">
      {specs.map((s) => (
        <FieldInput key={s.key} spec={s} value={raw[s.key]} onChange={(v) => onChange({ ...raw, [s.key]: v })} />
      ))}
    </div>
  );
}

/** Optional covers, ticked or not. */
export function AddonPicker({ addons, chosen, onChange }: { addons: AddOnSpec[]; chosen: string[]; onChange: (keys: string[]) => void }) {
  if (!addons.length) return null;
  return (
    <div className="addon-list">
      {addons.map((a) => (
        <label key={a.key} className="check addon">
          <input type="checkbox" checked={chosen.includes(a.key)}
            onChange={(e) => onChange(e.target.checked ? [...chosen, a.key] : chosen.filter((k) => k !== a.key))} />
          <span><strong>{a.name}</strong> <span className="muted small">({a.price})</span><br /><span className="small">{a.what}</span></span>
        </label>
      ))}
    </div>
  );
}
