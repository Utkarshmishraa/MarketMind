"use client";

import { useEffect, useRef, useState } from "react";
import { errorMessage, readEvents } from "@/lib/stream";

interface Project {
  project_id: string;
  root: string;
  files: number;
  indexed_at?: string | null;
}

/** T-156: default to the most recently indexed project that has files, not the first root alphabetically. */
export function defaultProject(projects: Project[]): Project | undefined {
  const time = (p: Project) => {
    const t = p.indexed_at ? Date.parse(p.indexed_at) : NaN;
    return Number.isNaN(t) ? 0 : t;
  };
  return [...projects].sort((a, b) => Number(b.files > 0) - Number(a.files > 0) || time(b) - time(a))[0];
}

interface Result {
  passed: boolean;
  diff: string;
  explanation: string;
  files: string[];
  route: { action: string; model_id: string | null; reason: string; trust: string | null };
  attempts: { outcome: string; failure_type: string | null }[];
  errors: string[];
  notes: string[];
  escalation_note: string | null;
  proposal_id?: string;
}

function Diff({ text }: { text: string }) {
  return (
    <pre className="diff" aria-label="Proposed diff">
      {text.split("\n").map((line, i) => {
        const cls = line.startsWith("+++") || line.startsWith("---") ? "file" : line.startsWith("@@") ? "hunk" : line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : "";
        return (
          <div key={i} className={`line ${cls}`}>
            {line || " "}
          </div>
        );
      })}
    </pre>
  );
}

export default function Repository() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [projectId, setProjectId] = useState("");
  const [task, setTask] = useState("");
  const [running, setRunning] = useState(false);
  const [stage, setStage] = useState<string | null>(null);
  const [attempts, setAttempts] = useState<string[]>([]);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [stopped, setStopped] = useState(false);
  const [copied, setCopied] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [applying, setApplying] = useState(false);
  const [applied, setApplied] = useState<string[] | null>(null);
  const [applyErrors, setApplyErrors] = useState<string[]>([]);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => {
    void (async () => {
      try {
        const res = await fetch("/api/aiad/projects", { cache: "no-store" });
        if (!res.ok) throw new Error(await errorMessage(res));
        const body = (await res.json()) as { projects: Project[] };
        setProjects(body.projects);
        const initial = defaultProject(body.projects);
        if (initial) setProjectId(initial.project_id);
      } catch (e) {
        setLoadError(e instanceof Error ? e.message : "request failed");
      }
    })();
  }, []);

  async function propose(e: React.FormEvent) {
    e.preventDefault();
    if (running || !projectId || task.trim().length < 3) return;
    setRunning(true);
    setResult(null);
    setError(null);
    setStopped(false);
    setConfirming(false);
    setApplied(null);
    setApplyErrors([]);
    setAttempts([]);
    setStage("starting");
    const controller = new AbortController();
    abort.current = controller;
    try {
      const res = await fetch("/api/aiad/propose", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project_id: projectId, task: task.trim() }),
        signal: controller.signal,
      });
      if (!res.ok) throw new Error(await errorMessage(res));
      for await (const ev of readEvents(res)) {
        if (ev.type === "stage") setStage(String(ev.stage));
        else if (ev.type === "attempt") setAttempts((a) => [...a, String(ev.outcome)]);
        else if (ev.type === "result") setResult(ev as unknown as Result);
        else if (ev.type === "error") setError(String(ev.message ?? "The request failed."));
      }
    } catch (x) {
      if (x instanceof DOMException && x.name === "AbortError") setStopped(true);
      else setError(x instanceof Error ? x.message : "The request failed.");
    } finally {
      setRunning(false);
      setStage(null);
      abort.current = null;
    }
  }

  async function applyPatch() {
    if (!result?.proposal_id || applying) return;
    setApplying(true);
    setApplyErrors([]);
    try {
      const res = await fetch("/api/aiad/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ proposal_id: result.proposal_id, confirm: true }),
      });
      if (!res.ok) throw new Error(await errorMessage(res));
      const body = (await res.json()) as { ok: boolean; applied: string[]; errors: string[]; warnings?: string[] };
      if (body.ok) {
        setApplied(body.applied);
        setApplyErrors(body.warnings ?? []);
      }
      else setApplyErrors(body.errors);
    } catch (x) {
      setApplyErrors([x instanceof Error ? x.message : "Apply failed."]);
    } finally {
      setApplying(false);
      setConfirming(false);
    }
  }

  async function copy() {
    if (!result) return;
    try {
      await navigator.clipboard.writeText(result.diff);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setError("Could not copy; select the diff and copy it manually.");
    }
  }

  if (loadError) {
    return (
      <section className="card">
        <h2>Repository</h2>
        <div className="notice bad">{loadError}</div>
      </section>
    );
  }

  return (
    <section className="card" aria-labelledby="repo-h">
      <h2 id="repo-h">Propose a fix in an attached repository</h2>
      <p className="muted small">
        The local model reads your code through the exact-source index and proposes a change. The change is checked (it must
        match your files exactly, and Python must still parse) and shown as a diff. <strong>Nothing is written to your
        repository.</strong> You review the diff and apply it yourself.
      </p>

      {projects === null && <p className="muted">Loading…</p>}
      {projects !== null && projects.length === 0 && (
        <div className="notice warn">
          <strong>No repository attached yet.</strong> Attach MarketMind (or any project) from Windows PowerShell, then reload:
          <pre className="code">wsl -u root -- marketmind attach</pre>
          Another project: <code>wsl -u root -- marketmind attach /mnt/d/path/to/repo</code>. AIAD only reads it;
          the UI cannot attach folders by itself, by design.
        </div>
      )}

      {projects !== null && projects.length > 0 && (
        <form onSubmit={propose} className="stack">
          <label>
            Project
            <select value={projectId} onChange={(e) => setProjectId(e.target.value)} disabled={running}>
              {projects.map((p) => (
                <option key={p.project_id} value={p.project_id}>
                  {p.root} ({p.files} files)
                </option>
              ))}
            </select>
          </label>
          <label>
            What is wrong, or what should change?
            <textarea
              value={task}
              onChange={(e) => setTask(e.target.value)}
              rows={3}
              maxLength={2000}
              placeholder="e.g. chunk([1,2,3,4,5], 2) drops the last element. Fix chunk."
              disabled={running}
            />
          </label>
          <div className="row">
            {running ? (
              <button type="button" className="stop" onClick={() => abort.current?.abort()}>
                Stop
              </button>
            ) : (
              <button type="submit" disabled={task.trim().length < 3 || !projectId}>
                Propose patch
              </button>
            )}
            {running && (
              <span className="progress" role="status">
                <span className="spinner" aria-hidden="true" />
                {stage === "indexing" ? "Indexing the repository…" : stage === "proposing" ? "Asking the local model…" : stage === "thinking" ? "Trying again with deeper reasoning (slower, can take a few minutes)…" : "Starting…"}
                {attempts.length > 0 && <span className="muted"> · attempt {attempts.length}: {attempts[attempts.length - 1]}</span>}
              </span>
            )}
          </div>
        </form>
      )}

      {stopped && <div className="notice warn">Stopped. The current model attempt finishes first, then nothing more runs.</div>}
      {error && <div className="notice bad">{error}</div>}

      {result && (
        <div className="result">
          <div className="result-head">
            <span className={`badge ${result.passed ? "ok" : "bad"}`}>{result.passed ? "valid patch" : "no valid patch"}</span>
            {result.route.model_id && <span className="badge info">{result.route.model_id}</span>}
            <span className="muted small">
              {result.attempts.length} attempt(s)
              {result.attempts.length > 0 && `: ${result.attempts.map((a) => a.outcome).join(", ")}`}
            </span>
          </div>
          {result.passed ? (
            <>
              {result.explanation && <p>{result.explanation}</p>}
              <p className="muted small">Files: {result.files.join(", ")}. Not applied.</p>
              <p className="muted small">
                Checked: every edit matches your files exactly and changed Python still parses. <strong>Your tests were not run.</strong>{" "}
                Review the diff and run your tests after applying.
              </p>
              <Diff text={result.diff} />
              <div className="row">
                <button className="ghost" onClick={() => void copy()}>
                  {copied ? "Copied" : "Copy diff"}
                </button>
                {result.proposal_id && applied === null && !confirming && (
                  <button onClick={() => setConfirming(true)} disabled={applying}>
                    Apply to repository…
                  </button>
                )}
              </div>
              {confirming && (
                <div className="notice warn" role="alertdialog" aria-label="Confirm apply">
                  <strong>Write this change to your repository?</strong>
                  <div className="small">
                    It will overwrite: {result.files.join(", ")}. It only writes if the files are unchanged since the proposal.
                    Nothing is committed or pushed, and you can undo it with git.
                  </div>
                  <div className="row">
                    <button onClick={() => void applyPatch()} disabled={applying}>
                      {applying ? "Applying…" : "Yes, apply"}
                    </button>
                    <button className="ghost" onClick={() => setConfirming(false)} disabled={applying}>
                      Cancel
                    </button>
                  </div>
                </div>
              )}
              {applied !== null && (
                <div className="notice ok-note" role="status">
                  <strong>Applied to {applied.join(", ")}.</strong> Run your tests, review with <code>git diff</code>, then commit
                  yourself.
                </div>
              )}
              {applyErrors.length > 0 && <div className="notice bad">{applyErrors.join(" · ")}</div>}
            </>
          ) : (
            <div className="notice warn">
              {result.errors.length > 0 && <div>{result.errors.join(" · ")}</div>}
              {result.escalation_note && <div className="small">{result.escalation_note}</div>}
              <div className="small">Route: {result.route.action}. {result.route.reason}</div>
            </div>
          )}
          {result.notes.length > 0 && <ul className="muted small">{result.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
        </div>
      )}
    </section>
  );
}
