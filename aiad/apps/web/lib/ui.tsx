import type { TrustRow } from "@/lib/types";

const GIB = 1024 ** 3;

export function gb(n: number | null | undefined): string {
  return n == null ? "unknown" : `${(n / GIB).toFixed(1)} GB`;
}

export async function getJSON<T>(url: string): Promise<T> {
  const res = await fetch(url, { cache: "no-store" });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error ?? (typeof body.detail === "string" ? body.detail : `HTTP ${res.status}`));
  return body as T;
}

export function Bar({ used, total, label }: { used: number | null; total: number | null; label: string }) {
  const pct = used != null && total ? Math.min(100, (used / total) * 100) : 0;
  const tone = pct > 90 ? "bad" : pct > 75 ? "warn" : "ok";
  return (
    <div className="meter">
      <div className="meter-head">
        <span>{label}</span>
        <span>
          {gb(used)} / {gb(total)}
        </span>
      </div>
      <div className="track" role="progressbar" aria-label={`${label} usage`} aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100}>
        <div className={`fill ${tone}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

export function Badge({ children, tone }: { children: React.ReactNode; tone: "ok" | "warn" | "bad" | "info" | "muted" }) {
  return <span className={`badge ${tone}`}>{children}</span>;
}

export function trustTone(level: TrustRow["level"]) {
  return level === "TRUSTED_FOR_CATEGORY" ? "ok" : level === "OBSERVED" ? "info" : "muted";
}
