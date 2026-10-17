"use client";

import { useCallback, useEffect, useState } from "react";
import Chat from "@/components/Chat";
import History from "@/components/History";
import Knowledge from "@/components/Knowledge";
import Market from "@/components/Market";
import Overview from "@/components/Overview";
import Repository from "@/components/Repository";
import Requests from "@/components/Requests";
import Registry from "@/components/Registry";
import Storage from "@/components/Storage";
import Admission from "@/components/Admission";
import type { Status, TrustRow } from "@/lib/types";
import { Badge, getJSON, gb } from "@/lib/ui";
import { istClock } from "@/lib/time";

type Tab = "overview" | "chat" | "history" | "knowledge" | "market" | "registry" | "repo" | "requests" | "storage" | "admission";
const TABS: { id: Tab; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "chat", label: "Chat" },
  { id: "history", label: "History" },
  { id: "knowledge", label: "Knowledge" },
  { id: "market", label: "Market" },
  { id: "registry", label: "Registry" },
  { id: "repo", label: "Repository" },
  { id: "requests", label: "Requests" },
  { id: "storage", label: "Storage" },
  { id: "admission", label: "Admission" },
];

export default function Workspace() {
  const [tab, setTab] = useState<Tab>("chat");
  const [status, setStatus] = useState<Status | null>(null);
  const [trust, setTrust] = useState<TrustRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [updated, setUpdated] = useState<Date | null>(null);
  const [seedSymbol, setSeedSymbol] = useState("");

  useEffect(() => {
    // Deep links from MIA: /?tab=knowledge&symbol=INFY, /?tab=requests, /?tab=overview ...
    const params = new URLSearchParams(window.location.search);
    const symbol = params.get("symbol") ?? "";
    const wanted = TABS.find((t) => t.id === params.get("tab"));
    if (wanted) {
      setSeedSymbol(/^[A-Za-z0-9 .&_-]{1,40}$/.test(symbol) ? symbol.toUpperCase() : "");
      setTab(wanted.id);
      return;
    }
    try {
      const saved = window.localStorage.getItem("aiad-tab");
      if (TABS.some((t) => t.id === saved)) setTab(saved as Tab);
    } catch {
      /* storage may be unavailable; the default tab is fine */
    }
  }, []);

  function choose(next: Tab) {
    setTab(next);
    try {
      window.localStorage.setItem("aiad-tab", next);
    } catch {
      /* ignore */
    }
  }

  const refresh = useCallback(async () => {
    try {
      const [s, t] = await Promise.all([
        getJSON<Status>("/api/aiad/status"),
        getJSON<{ assessments: TrustRow[] }>("/api/aiad/trust"),
      ]);
      setStatus(s);
      setTrust(t.assessments);
      setError(null);
      setUpdated(new Date());
    } catch (e) {
      setError(e instanceof Error ? e.message : "request failed");
    }
  }, []);

  useEffect(() => {
    void refresh();
    const id = setInterval(() => void refresh(), 10000);
    return () => clearInterval(id);
  }, [refresh]);

  const loaded = status?.models.find((m) => m.resident);
  const gpu = status?.hardware.gpus[0];

  return (
    <main>
      <header className="top">
        <div>
          <h1>AIAD Workspace</h1>
          <p className="sub">
            Local first. Free first. Paid only when it is justified. ·{" "}
            <a href="http://127.0.0.1:3000/dashboard" target="_blank" rel="noreferrer">MIA ↗</a> ·{" "}
            <a href="http://127.0.0.1:3000/system" target="_blank" rel="noreferrer">All systems ↗</a>
          </p>
        </div>
        <div className="top-right">
          {status ? (
            <>
              <Badge tone={status.healthy ? "ok" : "bad"}>
                Ollama {status.ollama.status}
                {status.ollama.version ? ` v${status.ollama.version}` : ""}
              </Badge>
              <Badge tone={loaded ? "info" : "muted"}>{loaded ? `loaded: ${loaded.id}` : "no model loaded"}</Badge>
              {gpu && (
                <Badge tone="muted">
                  VRAM {gb(gpu.vram_used)} / {gb(gpu.vram_total)}
                </Badge>
              )}
            </>
          ) : (
            <Badge tone="muted">connecting</Badge>
          )}
        </div>
      </header>

      {error && (
        <div className="notice bad" role="alert">
          <strong>Backend unavailable.</strong> {error}
          <div className="small">Start it with <code>.venv/Scripts/ai-router serve --port 8766</code> and reload.</div>
        </div>
      )}

      <nav className="tabs" role="tablist" aria-label="Workspace sections">
        {TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            id={`tab-${t.id}`}
            aria-controls="workspace-panel"
            aria-selected={tab === t.id}
            className={tab === t.id ? "tab active" : "tab"}
            onClick={() => choose(t.id)}
          >
            {t.label}
          </button>
        ))}
      </nav>

      <div id="workspace-panel" className={`tab-view tab-view-${tab}`} role="tabpanel" aria-labelledby={`tab-${tab}`} tabIndex={0}>
        {status && status.warnings.length > 0 && tab === "overview" && (
          <div className="notice warn" role="status">
            <strong>Warnings</strong>
            <ul>
              {status.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          </div>
        )}

        {tab === "chat" && <Chat />}
        {tab === "repo" && <Repository />}
        {tab === "market" && <Market />}
        {tab === "knowledge" && <Knowledge initialSymbol={seedSymbol} />}
        {tab === "registry" && <Registry />}
        {tab === "requests" && <Requests />}
        {tab === "history" && <History />}
        {tab === "overview" && <Overview status={status} trust={trust} />}
        {tab === "storage" && <Storage />}
        {tab === "admission" && <Admission />}
      </div>

      <footer>
        This page only displays what the backend decides. Routing, hardware admission, privacy and credentials live in the
        backend; the browser holds no tokens.
        {updated && <span> Status updated {istClock(updated)} IST.</span>}
      </footer>
    </main>
  );
}
