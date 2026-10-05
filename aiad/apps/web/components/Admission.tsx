"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, Bar, getJSON, gb } from "@/lib/ui";

interface Plan { num_ctx: number; outcome: "admit" | "reject"; strategy: string; estimated_need_bytes: number | null; reasons: string[] }
interface ModelRow {
  id: string;
  parameter_size: string | null;
  size_bytes: number | null;
  resident: boolean;
  resident_vram_bytes: number | null;
  resident_context: number | null;
  plans: Plan[];
}
interface Decision { action: string; model_id: string | null; reason: string; strategy: string | null; fallbacks: string[] }
interface AdmissionView {
  gpus: { name: string; vram_total: number | null; vram_used: number | null; vram_free: number | null; utilization_percent: number | null }[];
  ram: { total: number | null; available: number | null };
  cpu_percent: number | null;
  reserves: { ram_bytes: number; vram_bytes: number; max_cpu_percent: number; applied_ram_bytes?: number; source?: string };
  ollama_host?: "local" | "windows_host" | "unknown";
  loaded: string[];
  models: ModelRow[];
  decisions: Record<string, Decision>;
  note: string;
}

/** T-117: GPU memory, loaded models and admission: which model can run now at which context, and why not. */
export default function Admission() {
  const [view, setView] = useState<AdmissionView | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setView(await getJSON<AdmissionView>("/api/aiad/admission"));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "admission unavailable");
    }
  }, []);

  useEffect(() => {
    void load();
    const id = setInterval(() => void load(), 15000);
    return () => clearInterval(id);
  }, [load]);

  return (
    <section className="card wide" aria-labelledby="adm-h">
      <h2 id="adm-h">Model admission</h2>
      <p className="muted small">
        Whether each local model may start now, per context size, and the reason when it may not. Read-only: nothing is
        loaded or unloaded. Refreshes every 15 s.
      </p>
      {error && <div className="notice bad">{error}</div>}
      {!view && !error && <p className="muted">Loading…</p>}
      {view && (
        <>
          {view.gpus.map((g) => (
            <Bar key={g.name} used={g.vram_used} total={g.vram_total} label={`${g.name} VRAM (free ${gb(g.vram_free)})`} />
          ))}
          <Bar used={view.ram.total != null && view.ram.available != null ? view.ram.total - view.ram.available : null} total={view.ram.total} label="RAM in use" />
          <p className="muted small">
            Loaded now: {view.loaded.length ? view.loaded.join(", ") : "none"} · reserves kept free: {gb(view.reserves.vram_bytes)} VRAM,{" "}
            {gb(view.reserves.applied_ram_bytes ?? view.reserves.ram_bytes)} RAM
            {view.reserves.source ? ` (${view.reserves.source})` : ""} · CPU {view.cpu_percent ?? "?"}% (limit {view.reserves.max_cpu_percent}%)
            {view.ollama_host === "windows_host" &&
              " · Ollama runs on the Windows host: offload uses host RAM, so the WSL RAM reserve is not applied"}
          </p>

          <h3>What the service capabilities would use now</h3>
          <ul className="checks">
            {Object.entries(view.decisions).map(([cap, d]) => (
              <li key={cap}>
                <Badge tone={d.action === "run_local" ? "ok" : "bad"}>{d.action.replace("_", " ")}</Badge>{" "}
                <strong>{cap}</strong>: {d.model_id ? `${d.model_id} (${d.strategy})` : "no local model"} — <span className="small">{d.reason}</span>
              </li>
            ))}
          </ul>

          <div className="scroll">
            <table>
              <thead>
                <tr><th>Model</th><th>Size</th>{view.models[0]?.plans.map((p) => <th key={p.num_ctx}>{p.num_ctx.toLocaleString()} ctx</th>)}</tr>
              </thead>
              <tbody>
                {view.models.map((m) => (
                  <tr key={m.id}>
                    <td>
                      <strong>{m.id}</strong> {m.resident && <Badge tone="info">loaded{m.resident_context ? ` @ ${m.resident_context}` : ""}</Badge>}
                      <div className="muted small">{m.parameter_size ?? ""}</div>
                    </td>
                    <td>{gb(m.size_bytes)}</td>
                    {m.plans.map((p) => (
                      <td key={p.num_ctx} className="small">
                        <Badge tone={p.outcome === "admit" ? (p.strategy === "cpu" || p.strategy === "hybrid" ? "warn" : "ok") : "bad"}>
                          {p.outcome === "admit" ? p.strategy.replace("_", " ") : "refused"}
                        </Badge>
                        <div className="muted">needs ~{gb(p.estimated_need_bytes)}</div>
                        {p.outcome === "reject" && <div>{p.reasons.join("; ")}</div>}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted small">{view.note}</p>
        </>
      )}
    </section>
  );
}
