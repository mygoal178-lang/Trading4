export type Asset = {
  id: string;
  symbol: string;
  name: string;
  image: string | null;
  rank: number | null;
  price_usd: number | null;
  market_cap_usd: number | null;
  volume_24h_usd: number | null;
  change_24h_pct: number | null;
  high_24h_usd: number | null;
  low_24h_usd: number | null;
  sparkline_7d: number[];
  provider_updated_at: string | null;
};

export type MarketSnapshot = {
  assets: Asset[];
  count: number;
  updated_at: string | null;
  status: "live" | "waiting" | "stale" | "degraded" | "unavailable";
  error: string | null;
  stale?: boolean;
};

export type AgentResult = {
  agent_id: string;
  agent_name: string;
  status: string;
  signal: string;
  confidence: number;
  explanation: string;
  supporting_indicators?: Record<string, unknown>;
  duration_ms?: number;
  error?: string | null;
};

export type TradePlan = {
  bias: string;
  action: string;
  symbol?: string | null;
  reference_price?: number | null;
  suggested_entry?: number | null;
  stop_loss?: number | null;
  take_profit_1?: number | null;
  take_profit_2?: number | null;
  risk_reward_1?: number | null;
  risk_reward_2?: number | null;
  atr?: number | null;
  atr_proxy?: number | null;
  atr_source?: string | null;
  support?: number | null;
  resistance?: number | null;
  position_sizing?: {
    ok?: boolean;
    suggested_qty?: number;
    notional_usd?: number;
    risk_budget_usd?: number;
    loss_if_stopped_usd?: number;
  } | null;
  method?: string | null;
  notes?: string[];
  research_only?: boolean;
  disclaimer?: string;
};

export type AgentRunResponse = {
  mode: string;
  live_trading: boolean;
  symbol: string | null;
  reference_price: number | null;
  binance?: {
    used?: boolean;
    interval?: string;
    candles?: number;
    depth_spread_bps?: number;
    error?: string;
  };
  results: AgentResult[];
  aggregation: {
    signal: string;
    score: number;
    confidence: number;
    explanation: string;
    risk_veto: boolean;
    risk_explanation?: string | null;
    trade_plan?: TradePlan;
  };
  trade_plan: TradePlan;
};

export type Candle = {
  open_time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  close_time: number;
};

export type ScannerResult = {
  symbol: string;
  market: string;
  interval: string;
  price: number | null;
  change_24h_pct: number | null;
  volume_24h_quote: number | null;
  setup: string;
  score: number;
  trend: string;
  trend_strength: number;
  rsi: number | null;
  macd_hist: number | null;
  adx: number | null;
  atr: number | null;
  atr_pct: number | null;
  bb_bandwidth: number | null;
  volume_ratio: number | null;
  vwap: number | null;
  support: number | null;
  resistance: number | null;
  ema9: number | null;
  ema21: number | null;
  ema50: number | null;
  ema200: number | null;
  entry: number | null;
  stop_loss: number | null;
  take_profit_1: number | null;
  take_profit_2: number | null;
  take_profit_3: number | null;
  risk_reward: number | null;
  bias: string;
  explanation: string;
  confirmation: string[];
  conflicts: string[];
  multi_tf: Record<string, unknown>;
  funding_rate: number | null;
  open_interest: number | null;
  analyzed_at: string;
  research_only: boolean;
};

export type RankingsResponse = {
  status: string;
  market: string;
  interval: string;
  scanned?: number;
  duration_sec?: number;
  updated_at?: string;
  bullish: ScannerResult[];
  bearish: ScannerResult[];
  consider_long?: ScannerResult[];
  consider_short?: ScannerResult[];
  waiting: ScannerResult[];
  neutral: ScannerResult[];
  high_volume: ScannerResult[];
  high_volatility: ScannerResult[];
  trending: ScannerResult[];
  ranked?: ScannerResult[];
  all?: ScannerResult[];
  disclaimer?: string;
  message?: string;
};

const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
export const WS_URL =
  import.meta.env.VITE_WS_URL ||
  (typeof window !== "undefined"
    ? `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.host}/ws/market`
    : "ws://localhost:8000/ws/market");

export async function fetchMarket(): Promise<MarketSnapshot> {
  const response = await fetch(`${API_BASE}/api/market/assets`);
  if (!response.ok) throw new Error(`Market API returned ${response.status}`);
  const data = (await response.json()) as MarketSnapshot;
  return {
    assets: data.assets ?? [],
    count: data.count ?? 0,
    updated_at: data.updated_at ?? null,
    status: data.status ?? "waiting",
    error: data.error ?? null,
    stale: Boolean(data.stale),
  };
}

export async function runAgents(symbol: string, interval = "1h"): Promise<AgentRunResponse> {
  const qs = new URLSearchParams({ symbol: symbol.trim(), interval });
  const response = await fetch(`${API_BASE}/api/agents/run?${qs.toString()}`, { method: "POST" });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || `Agents API returned ${response.status}`);
  }
  return response.json() as Promise<AgentRunResponse>;
}

export async function fetchCandles(
  symbol: string,
  interval = "1h",
  limit = 200,
  market: "spot" | "futures" | "forex" = "spot"
): Promise<{ symbol: string; interval: string; market: string; candles: Candle[] }> {
  const qs = new URLSearchParams({ symbol, interval, limit: String(limit), market });
  const response = await fetch(`${API_BASE}/api/market/candles?${qs}`);
  if (!response.ok) throw new Error(`Candles API ${response.status}`);
  return response.json();
}

export async function fetchScannerAnalyze(
  symbol: string,
  market: "spot" | "futures" | "forex" = "spot",
  interval = "1h",
  force = false
): Promise<ScannerResult> {
  const qs = new URLSearchParams({ symbol, market, interval, force: String(force) });
  const response = await fetch(`${API_BASE}/api/scanner/analyze?${qs}`);
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || `Scanner analyze ${response.status}`);
  }
  return response.json();
}

export async function fetchRankings(
  market: "spot" | "futures" | "forex" = "spot",
  interval = "1h"
): Promise<RankingsResponse> {
  const qs = new URLSearchParams({ market, interval });
  const response = await fetch(`${API_BASE}/api/scanner/rankings?${qs}`);
  if (!response.ok) throw new Error(`Rankings ${response.status}`);
  return response.json();
}

export async function runScan(
  market: "spot" | "futures" | "forex" = "spot",
  interval = "1h",
  maxPairs = 200
): Promise<RankingsResponse> {
  const qs = new URLSearchParams({ market, interval, max_pairs: String(maxPairs) });
  const response = await fetch(`${API_BASE}/api/scanner/scan?${qs}`, { method: "POST" });
  if (!response.ok) throw new Error(`Scan ${response.status}`);
  return response.json();
}

export type BinancePair = { symbol: string; base_asset: string; quote_asset: string; market: string; status: string; name?: string };
export async function fetchBinancePairs(
  market: "spot" | "futures" | "forex",
  search = "",
  page = 1,
  pageSize = 200
): Promise<{ total: number; pairs: BinancePair[] }> {
  const qs = new URLSearchParams({ market, search, page: String(page), page_size: String(pageSize) });
  const response = await fetch(`${API_BASE}/api/scanner/pairs?${qs}`);
  if (!response.ok) throw new Error(`Pairs API ${response.status}`);
  return response.json();
}

export async function fetchForexPairs(): Promise<{ pairs: BinancePair[]; count: number }> {
  const response = await fetch(`${API_BASE}/api/market/forex/pairs`);
  if (!response.ok) throw new Error(`Forex pairs ${response.status}`);
  return response.json();
}

export async function fetchTicker(
  symbol: string,
  market: "spot" | "futures" | "forex" = "spot"
): Promise<{ symbol?: string; price?: number; lastPrice?: number; [k: string]: unknown }> {
  const qs = new URLSearchParams({ symbol, market });
  const response = await fetch(`${API_BASE}/api/market/ticker?${qs}`);
  if (!response.ok) throw new Error(`Ticker API ${response.status}`);
  return response.json();
}
