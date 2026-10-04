// Shapes returned by the AIAD backend (see src/aiad/api/app.py). Display only; no decisions here.

export interface Gpu {
  index: number;
  name: string;
  vram_total: number | null;
  vram_used: number | null;
  vram_free: number | null;
  utilization_percent: number | null;
  cuda_driver_version: string | null;
}

export interface Hardware {
  environment: string;
  inference_location: string;
  cpu: {
    model: string | null;
    physical_cores: number | null;
    logical_cores: number | null;
    utilization_percent: number | null;
  };
  ram: { total: number | null; available: number | null; used: number | null };
  gpus: Gpu[];
  missing: string[];
}

export interface ModelInfo {
  id: string;
  parameter_size: string | null;
  quantization: string | null;
  size_bytes: number | null;
  local_verified: boolean;
  declared_capabilities: string[];
  verified_capabilities: string[];
  resident: boolean;
  resident_vram_bytes: number | null;
}

export interface Status {
  healthy: boolean;
  hardware: Hardware;
  ollama: { status: string; version: string | null; error: string | null };
  models: ModelInfo[];
  warnings: string[];
}

export interface TrustRow {
  model_id: string;
  category: string;
  level: "UNPROVEN" | "OBSERVED" | "TRUSTED_FOR_CATEGORY";
  eligible: number;
  passed: number;
  pass_rate: number | null;
  reviewed: number;
  infra_errors: number;
  signed_off: boolean;
  reasons: string[];
}

export interface RouteDecision {
  action: "run_local" | "escalate" | "blocked";
  provider: string | null;
  model_id: string | null;
  plan: { strategy: string; reasons: string[] } | null;
  trust: string | null;
  review_required: boolean;
  requires_approval: boolean;
  reason: string;
  fallbacks: string[];
  escalation_provider: string | null;
}

// ---- market (MIA) ----

export interface DataQuality {
  level: "LIVE_FRESH" | "DEGRADED" | "STALE" | "CONFLICT" | "NON_LIVE" | "UNKNOWN";
  reasons: string[];
  max_age_seconds: number | null;
}

export interface MarketDecision {
  decision_id: string | null;
  created_at: string | null;
  instrument: string;
  decision: string;
  mode: string | null;
  regime: string | null;
  setup_state: string | null;
  risk_status: string | null;
  data_confidence: string | null;
  data_quality: DataQuality;
  reasons: string[];
}

export interface MarketStatus {
  mia_url: string;
  reachable: boolean;
  detail?: string;
  decision: MarketDecision | null;
  decision_error?: string;
}

export interface Reliability {
  label: "insufficient" | "low" | "moderate" | "reasonable";
  note: string;
}

export interface TradeStats {
  n_closed: number;
  wins: number;
  losses: number;
  win_rate: number | null;
  win_rate_ci95: [number, number] | null;
  expectancy_points: number | null;
  avg_win_points: number | null;
  avg_loss_points: number | null;
  profit_factor: number | null;
  max_drawdown_points: number | null;
  longest_losing_streak: number;
  total_points: number | null;
  avg_r: number | null;
  r_trades: number;
  reliability: Reliability;
}

export interface Analytics {
  overall: TradeStats;
  breakdowns: Record<string, { key: string; stats: TradeStats; insufficient_sample: boolean }[]>;
  excluded: Record<string, number>;
  warnings: string[];
  records_pulled: number;
  records_unreadable: number;
  note: string;
}

export interface ValidationCheck {
  name: string;
  passed: boolean;
  detail: string | null;
}

export interface Explanation {
  status: "ok" | "unavailable" | "rejected";
  result: {
    summary: string;
    drivers: { statement: string; evidence: string[] }[];
    contradictions: string[];
    risk_flags: string[];
    missing_information: string[];
    uncertainty: string;
  } | null;
  warnings: string[];
  data_quality: DataQuality;
  model_path: { model_id: string; mode: string; outcome: string }[];
  validation: { passed: boolean; checks: ValidationCheck[] };
  usage: { attempts: number; completion_tokens: number; seconds: number };
  disclaimer: string;
}
