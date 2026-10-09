"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, getJSON } from "@/lib/ui";

interface Store {
  id: string;
  name: string;
  path: string | null;
  bytes: number | null;
  complete?: boolean;
  retention: string;
  details: Record<string, unknown>;
}
interface Filesystem {
  id: string;
  path: string;
  available: boolean;
  total?: number;
  free?: number;
  free_percent?: number;
  warn?: boolean;
  detail?: string;
  stores: string[];
  days_until_full_at_request_rate?: number;
  virtual_disk?: boolean;
  note?: string;
  projection?: string;
  host?: { path: string; total: number; free: number; free_percent: number; warn: boolean };
}
interface Retention {
  value: number;
  source: "ui" | "env" | "default";
  env_default: number;
  changed_at: string | null;
  range: [number, number];
}
interface StorageView {
  data_dir: string;
  stores: Store[];
  filesystems: Filesystem[];
  thresholds: { free_gb: number; free_percent: number };
  request_log_bytes_per_day: number;
  warnings: string[];
  retention: Retention;
  mia: { evidence_retention: string; detail: string };
}
interface Preview {
  days: number;
  rows: number;
  detail_bytes: number;
  oldest: string | null;
  newest: string | null;
  by_capability: Record<string, number>;
  kept: string;
}
interface RetentionAnswer {
  applied: boolean;
  target_days: number;
  preview: Preview;
  compacted?: number;
  current: Retention;
}

const RETENTION_TIP =
  "How long AIAD keeps the full evidence sent to the AI and its full answer. Older requests are compacted: " +
  "the evidence and answer text are removed for good; time, client, capability, status, model and timing stay. " +
  "A shorter window frees disk space but you can no longer see what the AI was given for older requests. " +
  "The machine default comes from AIAD_REQUEST_DETAIL_DAYS; a value set here overrides it until you reset it.";

function size(n: number | null | undefined): string {
  if (n == null) return "unknown";
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)} MB`;
  if (n >= 1e3) return `${(n / 1e3).toFixed(0)} KB`;
  return `${n} B`;
}

function day(iso: string | null): string {
  return iso ? new Date(iso).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "numeric" }) : "—";
}

async function postRetention(days: number | null, confirm: boolean): Promise<RetentionAnswer> {
  const res = await fetch("/api/aiad/settings/retention", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ request_detail_days: days, confirm }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error ?? (typeof body.detail === "string" ? body.detail : `HTTP ${res.status}`));
  return body as RetentionAnswer;
}

/** T-159: data size and free disk space per store, early disk warning, and the request detail window. */
export default function Storage() {
  const [view, setView] = useState<StorageView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [days, setDays] = useState<string>("");
  const [preview, setPreview] = useState<RetentionAnswer | null>(null);
  const [pendingReset, setPendingReset] = useState(false);
  const [understood, setUnderstood] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const v = await getJSON<StorageView>("/api/aiad/data/storage");
      setView(v);
      setDays((d) => (d === "" ? String(v.retention.value) : d));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "storage unavailable");
    }
  }, []);

  useEffect(() => {
    void load();
    const id = setInterval(() => void load(), 60000);
    return () => clearInterval(id);
  }, [load]);

  async function ask(reset: boolean) {
    setBusy(true);
    setDone(null);
    setUnderstood(false);
    try {
      const n = reset ? null : Number(days);
      if (!reset && (!Number.isInteger(n) || n === null || n < 1 || n > 365)) throw new Error("enter whole days between 1 and 365");
      setPreview(await postRetention(n, false));
      setPendingReset(reset);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "preview failed");
    } finally {
      setBusy(false);
    }
  }

  async function apply() {
    if (!preview) return;
    setBusy(true);
    try {
      const out = await postRetention(pendingReset ? null : preview.target_days, true);
      setDone(`Saved: request detail kept ${out.current.value} days (${out.current.source === "ui" ? "set here" : "machine default"}). ` +
        `${out.compacted ?? 0} request(s) compacted now.`);
      setPreview(null);
      setDays(String(out.current.value));
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "apply failed");
    } finally {
      setBusy(false);
    }
  }

  const r = view?.retention;
  return (
    <section className="card wide" aria-labelledby="storage-h">
      <h2 id="storage-h">Storage and retention</h2>
      {error && <div className="notice bad">{error}</div>}
      {view && view.warnings.length > 0 && (
        <div className="notice warn" role="alert">
          <strong>Disk space</strong>
          <ul>{view.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
        </div>
      )}
      {!view && !error && <p className="muted">Loading…</p>}
      {view && (
        <>
          <div className="scroll">
            <table>
              <thead>
                <tr><th>Store</th><th>Size</th><th>Contents</th><th>Retention</th></tr>
              </thead>
              <tbody>
                {view.stores.map((s) => (
                  <tr key={s.id}>
                    <td>
                      <strong>{s.name}</strong>
                      {s.path && <div className="muted small">{s.path}</div>}
                    </td>
                    <td>{size(s.bytes)}{s.complete === false ? "+" : ""}</td>
                    <td className="small">
                      {Object.entries(s.details)
                        .filter(([, v]) => v != null && typeof v !== "object")
                        .map(([k, v]) => `${k.replace(/_/g, " ")}: ${k.endsWith("bytes") ? size(Number(v)) : String(v)}`)
                        .join(" · ") || "—"}
                    </td>
                    <td className="small">{s.retention}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h3>Free disk space</h3>
          {view.filesystems.map((fs) => {
            const usedPct = fs.total && fs.free != null ? Math.min(100, ((fs.total - fs.free) / fs.total) * 100) : 0;
            return (
              <div key={fs.id} className="meter">
                <div className="meter-head">
                  <span>
                    {fs.path} <span className="muted small">({fs.stores.join(", ")})</span>{" "}
                    {fs.warn ? <Badge tone="bad">low</Badge> : fs.available ? <Badge tone="ok">ok</Badge> : <Badge tone="muted">unknown</Badge>}
                  </span>
                  <span>{fs.available ? `${size(fs.free)} free of ${size(fs.total)} (${fs.free_percent}%)` : fs.detail}</span>
                </div>
                <div className="track" role="progressbar" aria-label={`${fs.path} used space`} aria-valuenow={Math.round(usedPct)} aria-valuemin={0} aria-valuemax={100}>
                  <div className={`fill ${fs.warn ? "bad" : usedPct > 75 ? "warn" : "ok"}`} style={{ width: `${usedPct}%` }} />
                </div>
                {fs.virtual_disk && (
                  <p className="muted small">
                    {fs.host
                      ? `WSL virtual disk; the Windows drive behind it (${fs.host.path}) has ${size(fs.host.free)} free of ${size(fs.host.total)} (${fs.host.free_percent}%).`
                      : fs.note}
                  </p>
                )}
                {fs.days_until_full_at_request_rate != null ? (
                  <p className="muted small">At the request log's last-7-day rate ({size(view.request_log_bytes_per_day)}/day) this {fs.host ? "drive" : "disk"} lasts about {fs.days_until_full_at_request_rate.toLocaleString()} days.</p>
                ) : fs.projection ? (
                  <p className="muted small">Days until full: unknown.</p>
                ) : null}
              </div>
            );
          })}
          <p className="muted small">
            Warning below {view.thresholds.free_gb} GB or {view.thresholds.free_percent}% free (AIAD_DISK_WARN_FREE_GB,
            AIAD_DISK_WARN_FREE_PERCENT).
          </p>

          <h3>Request detail retention</h3>
          {r && (
            <p className="muted small">
              Now {r.value} days ({r.source === "ui" ? `set here${r.changed_at ? ` on ${day(r.changed_at)}` : ""}` : r.source === "env" ? "machine default from AIAD_REQUEST_DETAIL_DAYS" : "built-in default"}); machine default {r.env_default} days.
            </p>
          )}
          <div className="form">
            <label title={RETENTION_TIP}>
              Keep full evidence and answers for (days) ⚠
              <input type="number" min={1} max={365} value={days} onChange={(e) => { setDays(e.target.value); setPreview(null); }} aria-describedby="retention-tip" />
            </label>
            <div className="stack" style={{ marginTop: 0 }}>
              <button type="button" disabled={busy} onClick={() => void ask(false)}>Preview change</button>
              {r?.source === "ui" && (
                <button type="button" className="ghost" disabled={busy} onClick={() => void ask(true)}>Back to machine default</button>
              )}
            </div>
          </div>
          <p id="retention-tip" className="notice warn small">{RETENTION_TIP}</p>

          {preview && (
            <div className="notice warn" role="status">
              <strong>
                {pendingReset ? `Reset to the machine default (${preview.target_days} days)` : `Change to ${preview.target_days} days`}:{" "}
                {preview.preview.rows === 0
                  ? "nothing will be compacted."
                  : `${preview.preview.rows} request(s) from ${day(preview.preview.oldest)} to ${day(preview.preview.newest)} will be compacted now (${size(preview.preview.detail_bytes)} of evidence and answers removed).`}
              </strong>
              {preview.preview.rows > 0 && (
                <ul>
                  {Object.entries(preview.preview.by_capability).map(([cap, n]) => <li key={cap}>{cap}: {n}</li>)}
                </ul>
              )}
              <p className="small">Kept: {preview.preview.kept}.</p>
              {preview.preview.rows > 0 && (
                <label className="check">
                  <input type="checkbox" checked={understood} onChange={(e) => setUnderstood(e.target.checked)} /> I understand this
                  evidence text cannot be recovered
                </label>
              )}
              <div>
                <button type="button" disabled={busy || (preview.preview.rows > 0 && !understood)} onClick={() => void apply()}>Apply</button>{" "}
                <button type="button" className="ghost" onClick={() => setPreview(null)}>Cancel</button>
              </div>
            </div>
          )}
          {done && <div className="notice ok-note" role="status">{done}</div>}

          <h3>MIA evidence</h3>
          <p className="small"><Badge tone="muted">{view.mia.evidence_retention}</Badge> {view.mia.detail}</p>
        </>
      )}
    </section>
  );
}
