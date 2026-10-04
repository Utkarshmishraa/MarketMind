"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, getJSON } from "@/lib/ui";

interface Use { capability: string; status: string; count: number }
interface ClientRow {
  name: string;
  scopes: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
  tags: string[];
  capabilities: string[] | null;
  description: string | null;
  requests_7d: Use[];
}

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "never";
}

/** T-117/T-128: registered applications, their tags and allowed capabilities, and what they asked for in 7 days. */
export default function Registry() {
  const [rows, setRows] = useState<ClientRow[] | null>(null);
  const [caps, setCaps] = useState<string[]>([]);
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const body = await getJSON<{ clients: ClientRow[]; capabilities: string[]; note: string }>("/api/aiad/clients");
      setRows(body.clients);
      setCaps(body.capabilities);
      setNote(body.note);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "registry unavailable");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <section className="card wide" aria-labelledby="reg-h">
      <h2 id="reg-h">Applications</h2>
      {error && <div className="notice bad">{error}</div>}
      {rows && rows.length === 0 && <p className="muted">No applications registered. Register one with <code>ai-router client add NAME</code>.</p>}
      {rows && rows.length > 0 && (
        <div className="scroll">
          <table>
            <thead>
              <tr><th>Application</th><th>State</th><th>Tags</th><th>Allowed capabilities</th><th>Last used</th><th>Requests (7 days)</th></tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const total = r.requests_7d.reduce((a, u) => a + u.count, 0);
                return (
                  <tr key={r.name}>
                    <td><strong>{r.name}</strong>{r.description && <div className="muted small">{r.description}</div>}</td>
                    <td>{r.revoked_at ? <Badge tone="bad">revoked</Badge> : <Badge tone="ok">active</Badge>}</td>
                    <td className="small">{r.tags.length ? r.tags.join(", ") : "—"}</td>
                    <td className="small">{r.capabilities === null ? "all" : r.capabilities.join(", ")}</td>
                    <td className="small">{when(r.last_used_at)}</td>
                    <td className="small" title={r.requests_7d.map((u) => `${u.capability} ${u.status}: ${u.count}`).join("\n")}>
                      {total}{total > 0 && ` (${Array.from(new Set(r.requests_7d.map((u) => u.capability))).join(", ")})`}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <p className="muted small">Capabilities AIAD offers: {caps.join(", ")}. {note}</p>
    </section>
  );
}
