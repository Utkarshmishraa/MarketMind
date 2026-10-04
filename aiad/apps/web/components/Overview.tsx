"use client";

import { useState } from "react";
import type { RouteDecision, Status, TrustRow } from "@/lib/types";
import { Badge, Bar, getJSON, gb, trustTone } from "@/lib/ui";
import Admission from "@/components/Admission";
import Registry from "@/components/Registry";
import Storage from "@/components/Storage";

export default function Overview({ status, trust }: { status: Status | null; trust: TrustRow[] }) {
  return (
    <div className="grid">
        <section className="card" aria-labelledby="hw">
          <h2 id="hw">Hardware</h2>
          {status ? (
            <>
              <p className="muted">
                {status.hardware.environment} &middot; {status.hardware.cpu.model ?? "unknown CPU"} (
                {status.hardware.cpu.physical_cores ?? "?"}c/{status.hardware.cpu.logical_cores ?? "?"}t, load{" "}
                {status.hardware.cpu.utilization_percent ?? "?"}%)
              </p>
              <Bar used={status.hardware.ram.used} total={status.hardware.ram.total} label="RAM" />
              {status.hardware.gpus.length === 0 && <p className="muted">No GPU detected (CPU-only).</p>}
              {status.hardware.gpus.map((g) => (
                <div key={g.index}>
                  <Bar used={g.vram_used} total={g.vram_total} label={`GPU ${g.index}: ${g.name} VRAM`} />
                  <p className="muted small">
                    GPU load {g.utilization_percent ?? "?"}% &middot; CUDA driver {g.cuda_driver_version ?? "unknown"}
                  </p>
                </div>
              ))}
              <p className="muted small">
                Inference location: {status.hardware.inference_location}. Unknown values are shown as unknown, never 0.
              </p>
            </>
          ) : (
            <p className="muted">Loading…</p>
          )}
        </section>

        <section className="card wide" aria-labelledby="models">
          <h2 id="models">Local models</h2>
          {status ? (
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>Model</th>
                    <th>Size</th>
                    <th>Quant</th>
                    <th>State</th>
                    <th>Declared capabilities</th>
                  </tr>
                </thead>
                <tbody>
                  {status.models.map((m) => (
                    <tr key={m.id}>
                      <td>
                        <strong>{m.id}</strong>
                        <div className="muted small">{m.parameter_size ?? ""}</div>
                      </td>
                      <td>{gb(m.size_bytes)}</td>
                      <td>{m.quantization ?? "?"}</td>
                      <td>
                        {m.resident && <Badge tone="info">loaded</Badge>}{" "}
                        {m.local_verified ? <Badge tone="ok">local</Badge> : <Badge tone="bad">not local</Badge>}
                      </td>
                      <td className="small">{m.declared_capabilities.join(", ")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="muted small">
                Capabilities are configuration hints. Verified capability comes only from recorded, validated runs (see Trust).
              </p>
            </div>
          ) : (
            <p className="muted">Loading…</p>
          )}
        </section>

        <Admission />

        <Storage />

        <RouteExplorer />

        <section className="card wide" aria-labelledby="trust">
          <h2 id="trust">Evidence and trust</h2>
          {trust.length === 0 ? (
            <p className="muted">No observations recorded yet.</p>
          ) : (
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>Model</th>
                    <th>Category</th>
                    <th>Level</th>
                    <th>Validated runs</th>
                    <th>Pass</th>
                    <th>Reviewed</th>
                    <th>Infra errors</th>
                    <th>Why</th>
                  </tr>
                </thead>
                <tbody>
                  {trust.map((t) => (
                    <tr key={`${t.model_id}/${t.category}`}>
                      <td>{t.model_id}</td>
                      <td>{t.category}</td>
                      <td>
                        <Badge tone={trustTone(t.level)}>{t.level.replace(/_/g, " ")}</Badge>
                      </td>
                      <td>{t.eligible}</td>
                      <td>{t.pass_rate == null ? "n/a" : `${Math.round(t.pass_rate * 100)}%`}</td>
                      <td>{t.reviewed}</td>
                      <td>{t.infra_errors}</td>
                      <td className="small">{t.reasons.join("; ")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="muted small">
            Trust is per model and category, from validated runs only. Infrastructure errors are counted apart and never
            blamed on the model.
          </p>
        </section>

        <Registry />
      </div>
  );
}

function RouteExplorer() {
  const [category, setCategory] = useState("documentation");
  const [risk, setRisk] = useState("LOW");
  const [privacy, setPrivacy] = useState("ASK_BEFORE_CLOUD");
  const [sensitive, setSensitive] = useState(false);
  const [attempts, setAttempts] = useState(0);
  const [noValidator, setNoValidator] = useState(false);
  const [decision, setDecision] = useState<RouteDecision | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function ask(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    const q = new URLSearchParams({
      category,
      risk,
      privacy,
      security_sensitive: String(sensitive),
      attempts: String(attempts),
      no_validator: String(noValidator),
    });
    try {
      setDecision(await getJSON<RouteDecision>(`/api/aiad/route?${q}`));
    } catch (x) {
      setDecision(null);
      setErr(x instanceof Error ? x.message : "request failed");
    } finally {
      setBusy(false);
    }
  }

  const tone = decision?.action === "run_local" ? "ok" : decision?.action === "escalate" ? "warn" : "bad";

  return (
    <section className="card" aria-labelledby="route">
      <h2 id="route">Routing explorer</h2>
      <p className="muted small">Shows what the router would do. Read-only: nothing is run and no provider is called.</p>
      <form onSubmit={ask} className="form">
        <label>
          Category
          <input value={category} onChange={(e) => setCategory(e.target.value)} maxLength={64} required />
        </label>
        <label>
          Risk
          <select value={risk} onChange={(e) => setRisk(e.target.value)}>
            <option>LOW</option>
            <option>MEDIUM</option>
            <option>HIGH</option>
          </select>
        </label>
        <label>
          Privacy mode
          <select value={privacy} onChange={(e) => setPrivacy(e.target.value)}>
            <option>LOCAL_ONLY</option>
            <option>ASK_BEFORE_CLOUD</option>
            <option>AUTO</option>
            <option>CLOUD_ALLOWED</option>
          </select>
        </label>
        <label>
          Local attempts so far
          <input type="number" min={0} max={20} value={attempts} onChange={(e) => setAttempts(Number(e.target.value))} />
        </label>
        <label className="check">
          <input type="checkbox" checked={sensitive} onChange={(e) => setSensitive(e.target.checked)} /> Security-sensitive
        </label>
        <label className="check">
          <input type="checkbox" checked={noValidator} onChange={(e) => setNoValidator(e.target.checked)} /> No objective
          validator
        </label>
        <button type="submit" disabled={busy}>
          {busy ? "Asking…" : "Show decision"}
        </button>
      </form>

      {err && <div className="notice bad">{err}</div>}
      {decision && (
        <div className="decision" aria-live="polite">
          <div>
            <Badge tone={tone}>{decision.action.replace("_", " ")}</Badge>{" "}
            {decision.model_id && <strong>{decision.model_id}</strong>}
            {decision.trust && <Badge tone="info">{decision.trust.replace(/_/g, " ")}</Badge>}
          </div>
          <dl>
            {decision.plan && (
              <>
                <dt>Resource plan</dt>
                <dd>{decision.plan.strategy}</dd>
              </>
            )}
            <dt>Review</dt>
            <dd>
              {decision.review_required ? "required" : "not required"}
              {decision.requires_approval ? "; cloud approval required" : ""}
            </dd>
            <dt>Reason</dt>
            <dd>{decision.reason}</dd>
            {decision.fallbacks.length > 0 && (
              <>
                <dt>Fallbacks</dt>
                <dd>{decision.fallbacks.join(", ")}</dd>
              </>
            )}
            {decision.escalation_provider && (
              <>
                <dt>If escalated</dt>
                <dd>{decision.escalation_provider} (paid providers are disabled until enabled by the owner)</dd>
              </>
            )}
          </dl>
        </div>
      )}
    </section>
  );
}
