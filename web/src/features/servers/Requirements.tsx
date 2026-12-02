import { api } from "../../api/client";
import { useAsync } from "../../hooks/useAsync";

/** What a GPU server needs: the same list "Verify this server" judges by. */
export function Requirements() {
  const list = useAsync(() => api.requirements(), undefined, 0);
  if (list.error) return null; // a help text is not worth an error banner
  return (
    <details className="surface requirements">
      <summary>What a server needs</summary>
      <p className="dim">Wakeful’s Verify button checks these for you once the agent is connected.</p>
      <ul>
        {(list.data ?? []).map((r) => (
          <li key={r.id}>
            <strong>{r.title}</strong>
            <p className="dim">{r.text}</p>
          </li>
        ))}
      </ul>
    </details>
  );
}
