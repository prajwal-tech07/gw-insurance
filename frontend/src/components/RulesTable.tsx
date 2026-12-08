import { niceDate } from "../format";
import { useApp } from "../state";
import { Badge } from "./ui";

/** Every IRDAI / Ombudsman rule the engine uses, with its dates, status and source. */
export function RulesTable() {
  const { rules } = useApp();
  const ruleList = Object.values(rules).sort((a, b) => a.group.localeCompare(b.group) || (a.effective_from ?? "").localeCompare(b.effective_from ?? ""));
  return (
    <>
      <p className="small muted">Each rule has the dates it applies. The engine uses the version in force on the date that matters (the claim, the premium payment or the change). "reported" means
        the rule was checked in secondary sources only: confirm with the official text before relying on it.</p>
      <table>
        <thead><tr><th>Rule</th><th>What it means for you</th><th>In force</th><th>Source</th></tr></thead>
        <tbody>
          {ruleList.map((r) => (
            <tr key={r.id} id={`rule-${r.id}`}>
              <td><strong>{r.id}</strong><br />{r.title}<br /><Badge tone={r.status === "in_force" ? "good" : "warn"}>{r.status}</Badge></td>
              <td>{r.plain}{r.date_note && <div className="small muted">{r.date_note}</div>}</td>
              <td className="small">{r.effective_from ? `from ${niceDate(r.effective_from)}` : "earlier"}{r.effective_to ? ` to ${niceDate(r.effective_to)}` : ""}</td>
              <td className="small"><a href={r.source.url} target="_blank" rel="noreferrer">{r.source.name}</a><br />{r.source.reference}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
