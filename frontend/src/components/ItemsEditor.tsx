import { useState } from "react";
import { api } from "../api";
import { categoryLabel, inr, num } from "../format";
import { useApp } from "../state";
import type { BillCategory, BillItem, IrdaiList } from "../types";
import { ErrorBox } from "./ui";

const CATEGORIES = Object.keys(categoryLabel) as BillCategory[];
const LISTS: IrdaiList[] = ["I", "II", "III", "IV"];

/**
 * Editable list of bill / estimate lines. Category "auto" lets the classifier decide.
 * IRDAI list: auto-detect, "not on a list" (the user overrides a wrong match), or a list the user picks.
 */
export function ItemsEditor({ items, onChange }: { items: BillItem[]; onChange: (items: BillItem[]) => void }) {
  const { t } = useApp();
  const [paste, setPaste] = useState("");
  const [error, setError] = useState<string | null>(null);
  const update = (i: number, patch: Partial<BillItem>) => onChange(items.map((it, j) => (j === i ? { ...it, ...patch } : it)));
  const total = items.reduce((s, i) => s + (i.amount || 0), 0);

  async function addPasted() {
    setError(null);
    try {
      const parsed = await api.parseBillText(paste);
      if (!parsed.items.length) {
        setError("No lines with amounts found. Put the amount at the end of each line.");
        return;
      }
      onChange([...items, ...parsed.items.map((i) => ({ description: i.description, amount: i.amount }))]);
      setPaste("");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <div className="items-editor">
      <table>
        <thead>
          <tr><th>{t("col_item")}</th><th className="num">{t("col_amount")}</th><th>{t("col_type")}</th><th>{t("col_irdai")}</th><th /></tr>
        </thead>
        <tbody>
          {items.map((it, i) => (
            <tr key={i}>
              <td><input aria-label="Item" value={it.description} onChange={(e) => update(i, { description: e.target.value })} /></td>
              <td className="num"><input aria-label="Amount" type="number" min={0} value={String(it.amount)} onChange={(e) => update(i, { amount: num(e.target.value) })} /></td>
              <td>
                <select aria-label="Type" value={it.category ?? ""} onChange={(e) => update(i, { category: (e.target.value || null) as BillCategory | null })}>
                  <option value="">{t("autoDetect")}</option>
                  {CATEGORIES.map((c) => <option key={c} value={c}>{categoryLabel[c]}</option>)}
                </select>
              </td>
              <td>
                <select aria-label="IRDAI list" value={it.irdai_list ?? ""}
                  onChange={(e) => update(i, { irdai_list: (e.target.value || null) as BillItem["irdai_list"] })}>
                  <option value="">{t("autoDetect")}</option>
                  <option value="none">{t("list_none")}</option>
                  {LISTS.map((l) => <option key={l} value={l}>{t(`list_${l}`)}</option>)}
                </select>
              </td>
              <td><button type="button" className="secondary" onClick={() => onChange(items.filter((_, j) => j !== i))}>{t("remove")}</button></td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr><td>{t("total")}</td><td className="num">{inr(total)}</td><td colSpan={3} /></tr>
        </tfoot>
      </table>
      <div className="row">
        <button type="button" className="secondary" onClick={() => onChange([...items, { description: "", amount: 0 }])}>{t("addLine")}</button>
      </div>
      <details>
        <summary>Paste lines from a bill or estimate</summary>
        <textarea rows={5} placeholder={"Surgeon fees 50,000\nOT charges 20,000"} value={paste} onChange={(e) => setPaste(e.target.value)} />
        <button type="button" className="secondary" disabled={!paste.trim()} onClick={addPasted}>Add pasted lines</button>
        <ErrorBox error={error} />
      </details>
    </div>
  );
}
