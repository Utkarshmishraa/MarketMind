"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, getJSON, gb } from "@/lib/ui";
import { istStamp } from "@/lib/time";

interface Run {
  id: number;
  observed_at: string;
  model_id: string;
  task_category: string;
  outcome: "pass" | "fail" | "completed" | "error";
  validator: string | null;
  failure_type: string | null;
  strategy: string | null;
  num_ctx: number | null;
  latency_seconds: number | null;
  tokens_per_second: number | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  peak_vram_bytes: number | null;
  hardware_profile: string | null;
  mode: string | null;
  reviews: number;
}

const OUTCOME_TONE = { pass: "ok", fail: "bad", completed: "muted", error: "warn" } as const;
const OUTCOME_HELP: Record<Run["outcome"], string> = {
  pass: "Validated and passed",
  fail: "Validated and failed (counts against the model)",
  completed: "Finished, but not validated (never counts as capability evidence)",
  error: "Infrastructure problem (never blamed on the model)",
};

function ago(iso: string): string {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return istStamp(iso) || "time unavailable";
}

export default function History() {
  const [runs, setRuns] = useState<Run[] | null>(null);
  const [categories, setCategories] = useState<string[]>([]);
  const [category, setCategory] = useState("");
  const [outcome, setOutcome] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const q = new URLSearchParams({ limit: "100" });
    if (category) q.set("category", category);
    if (outcome) q.set("outcome", outcome);
    try {
      const body = await getJSON<{ runs: Run[]; categories: string[] }>(`/api/aiad/runs?${q}`);
      setRuns(body.runs);
      setCategories(body.categories);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "request failed");
    }
  }, [category, outcome]);

  useEffect(() => {
    void load();
  }, [load]);

  const counts = (runs ?? []).reduce<Record<string, number>>((acc, r) => {
    acc[r.outcome] = (acc[r.outcome] ?? 0) + 1;
    return acc;
  }, {});

  return (
    <section className="card" aria-labelledby="hist-h">
      <div className="chat-head">
        <h2 id="hist-h">Run history and evidence</h2>
        <div className="chat-actions">
          <label className="model-pick">
            <span className="muted small">Category</span>
            <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category filter">
              <option value="">All</option>
              {categories.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </label>
          <label className="model-pick">
            <span className="muted small">Outcome</span>
            <select value={outcome} onChange={(e) => setOutcome(e.target.value)} aria-label="Outcome filter">
              <option value="">All</option>
              <option value="pass">pass</option>
              <option value="fail">fail</option>
              <option value="completed">completed</option>
              <option value="error">error</option>
            </select>
          </label>
          <button className="ghost" onClick={() => void load()}>
            Refresh
          </button>
        </div>
      </div>
      <p className="muted small">
        Every local run is recorded with its model, speed and result, but never your prompts or the replies. Only format-checked runs
        (pass or fail) count as capability evidence; chat and other unvalidated runs, and infrastructure errors, never do.
      </p>

      {error && <div className="notice bad">{error}</div>}
      {runs === null && !error && <p className="muted">Loading…</p>}
      {runs !== null && (
        <>
          <div className="row small">
            {(["pass", "fail", "completed", "error"] as const).map((o) => (
              <Badge key={o} tone={OUTCOME_TONE[o]}>
                {counts[o] ?? 0} {o}
              </Badge>
            ))}
            <span className="muted">in the {runs.length} most recent runs shown</span>
          </div>
          {runs.length === 0 ? (
            <p className="muted">No runs recorded yet. Chat with a model, or propose a fix, and they will appear here.</p>
          ) : (
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>When</th>
                    <th>Model</th>
                    <th>Category</th>
                    <th>Outcome</th>
                    <th>Speed</th>
                    <th>Tokens</th>
                    <th>Time</th>
                    <th>Peak VRAM</th>
                    <th>Reviewed</th>
                  </tr>
                </thead>
                <tbody>
                  {runs.map((r) => (
                    <tr key={r.id}>
                      <td title={istStamp(r.observed_at) || undefined}>{ago(r.observed_at)}</td>
                      <td>
                        {r.model_id}
                        <div className="muted small">
                          {r.strategy ?? ""}
                          {r.mode === "think" && <> · <strong>deeper reasoning</strong></>}
                        </div>
                      </td>
                      <td>
                        {r.task_category}
                        {r.validator && <div className="muted small">{r.validator}</div>}
                      </td>
                      <td>
                        <span title={OUTCOME_HELP[r.outcome]}>
                          <Badge tone={OUTCOME_TONE[r.outcome]}>{r.outcome}</Badge>
                        </span>
                        {r.failure_type && <div className="muted small">{r.failure_type.replace(/_/g, " ").toLowerCase()}</div>}
                      </td>
                      <td>{r.tokens_per_second ? `${r.tokens_per_second.toFixed(1)} tok/s` : "n/a"}</td>
                      <td>{r.prompt_tokens != null || r.completion_tokens != null ? `${r.prompt_tokens ?? "?"} in / ${r.completion_tokens ?? "?"} out` : "n/a"}</td>
                      <td>{r.latency_seconds != null ? `${r.latency_seconds.toFixed(1)}s` : "n/a"}</td>
                      <td>{r.peak_vram_bytes != null ? gb(r.peak_vram_bytes) : "n/a"}</td>
                      <td>{r.reviews > 0 ? r.reviews : "-"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}
