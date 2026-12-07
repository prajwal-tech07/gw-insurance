import type { Member, Relation } from "../types";

const RELATIONS: Relation[] = ["self", "spouse", "son", "daughter", "father", "mother", "other"];

export const newMember = (relation: Relation = "self"): Member => ({
  name: "", relation, birth_date: "1990-01-01", since: null, conditions: [],
});

/** Members ready to send: names trimmed, empty rows and empty illness names dropped. */
export function cleanMembers(members: Member[]): Member[] {
  return members
    .filter((m) => m.name.trim())
    .map((m) => ({ ...m, name: m.name.trim(), conditions: m.conditions.filter((c) => c.name.trim()).map((c) => ({ ...c, name: c.name.trim() })) }));
}

/** Edit the people to insure: name, relation, date of birth and illnesses they already have. */
export function MembersEditor({ value, onChange, addLabel = "Add a person" }: {
  value: Member[]; onChange: (v: Member[]) => void; addLabel?: string;
}) {
  const set = (i: number, patch: Partial<Member>) => onChange(value.map((m, j) => (j === i ? { ...m, ...patch } : m)));
  return (
    <div className="members">
      <table>
        <thead>
          <tr><th>Name</th><th>Relation</th><th>Date of birth</th><th>Illnesses they have now (comma separated)</th><th /></tr>
        </thead>
        <tbody>
          {value.map((m, i) => (
            <tr key={i}>
              <td><input aria-label="Member name" value={m.name} onChange={(e) => set(i, { name: e.target.value })} /></td>
              <td>
                <select aria-label="Relation" value={m.relation} onChange={(e) => set(i, { relation: e.target.value as Relation })}>
                  {RELATIONS.map((r) => <option key={r} value={r}>{r}</option>)}
                </select>
              </td>
              <td><input aria-label="Date of birth" type="date" value={m.birth_date} onChange={(e) => set(i, { birth_date: e.target.value })} /></td>
              <td>
                <input aria-label="Illnesses" placeholder="e.g. diabetes, hypertension" value={m.conditions.map((c) => c.name).join(",")}
                  onChange={(e) => set(i, { conditions: e.target.value.split(",").map((n) => ({ name: n, since: null })) })} />
              </td>
              <td>{value.length > 1 && <button type="button" className="secondary" onClick={() => onChange(value.filter((_, j) => j !== i))}>Remove</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <button type="button" className="secondary" onClick={() => onChange([...value, newMember(value.length ? "spouse" : "self")])}>{addLabel}</button>
    </div>
  );
}
