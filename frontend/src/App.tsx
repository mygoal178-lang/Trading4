import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity, AlertTriangle, ArrowDownRight, ArrowUpRight, Bot, CircleDollarSign,
  Clock3, Crosshair, Gauge, Radio, Search, ShieldCheck, Target, Wifi, WifiOff,
  CandlestickChart, RefreshCw,
} from "lucide-react";
import {
  Asset, AgentResult, AgentRunResponse, TradePlan, ScannerResult, RankingsResponse,
  Candle, fetchMarket, runAgents, fetchCandles, fetchScannerAnalyze, fetchRankings,
  runScan, MarketSnapshot, WS_URL, fetchBinancePairs, BinancePair,
} from "./api";
import TradingChart from "./components/TradingChart";

function money(value: number | null | undefined, forex = false): string {
  if (value == null) return "-";
  if (forex) {
    const digits = value >= 100 ? 3 : value >= 10 ? 4 : 5;
    return value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  }
  return value.toLocaleString("en-US", {
    style: "currency", currency: "USD",
    maximumFractionDigits: value < 1 ? 6 : 2,
  });
}

function signalClass(signal: string): string {
  const s = (signal || "").toUpperCase();
  if (["BUY", "LONG", "CONSIDER_LONG", "BULLISH"].includes(s)) return "sig-buy";
  if (["SELL", "SHORT", "CONSIDER_SHORT", "BEARISH"].includes(s)) return "sig-sell";
  if (["NO_TRADE", "INSUFFICIENT_DATA"].includes(s)) return "sig-none";
  return "sig-hold";
}

function setupClass(setup: string): string {
  if (setup === "bullish") return "setup-bullish";
  if (setup === "bearish") return "setup-bearish";
  if (setup === "waiting") return "setup-waiting";
  return "setup-neutral";
}

function Sparkline({ values, positive }: { values: number[]; positive: boolean }) {
  if (!values || values.length === 0) return <span className="muted">-</span>;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const points = values.map((v, i) => {
    const x = values.length === 1 ? 50 : (i / (values.length - 1)) * 100;
    const y = max === min ? 20 : 38 - ((v - min) / (max - min)) * 34;
    return `${x},${y}`;
  }).join(" ");
  return (
    <svg className="spark" viewBox="0 0 100 42" preserveAspectRatio="none">
      <polyline points={points} fill="none" stroke={positive ? "#35d49a" : "#ff647c"} strokeWidth="2.2" />
    </svg>
  );
}

const EMPTY: MarketSnapshot = { assets: [], count: 0, updated_at: null, status: "waiting", error: null, stale: false };
const TIMEFRAMES = ["5m", "15m", "1h", "4h", "1d"] as const;

export default function App() {
  const [snapshot, setSnapshot] = useState<MarketSnapshot>(EMPTY);
  const [connected, setConnected] = useState(false);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<"rank" | "change" | "volume">("rank");
  const [loading, setLoading] = useState(true);
  const [marketType, setMarketType] = useState<"spot" | "futures" | "forex">("spot");
  const [interval, setIntervalTf] = useState("1h");
  const [selectedSymbol, setSelectedSymbol] = useState("BTCUSDT");
  const [candles, setCandles] = useState<Candle[]>([]);
  const [analysis, setAnalysis] = useState<ScannerResult | null>(null);
  const [rankings, setRankings] = useState<RankingsResponse | null>(null);
  const [binancePairs, setBinancePairs] = useState<BinancePair[]>([]);
  const [pairQuery, setPairQuery] = useState("BTCUSDT");
  const [pairsError, setPairsError] = useState<string | null>(null);
  const [scanLoading, setScanLoading] = useState(false);
  const [chartLoading, setChartLoading] = useState(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [agentSymbol, setAgentSymbol] = useState("BTC");
  const [agentLoading, setAgentLoading] = useState(false);
  const [agentError, setAgentError] = useState<string | null>(null);
  const [agentRun, setAgentRun] = useState<AgentRunResponse | null>(null);
  const [livePrice, setLivePrice] = useState<number | null>(null);
  const FOREX_MAJORS = ["EURUSD","GBPUSD","USDJPY","AUDUSD","USDCAD","USDCHF","NZDUSD","EURJPY","GBPJPY","EURGBP","AUDJPY","EURAUD","EURCHF","GBPAUD","XAUUSD","XAGUSD"] as const;

  useEffect(() => {
    let alive = true;
    let socket: WebSocket | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
    const load = async () => {
      try {
        const data = await fetchMarket();
        if (alive) setSnapshot({ ...data, assets: data.assets ?? [], stale: Boolean(data.stale) });
      } catch (error) {
        if (alive) setSnapshot((prev) => ({ ...prev, error: error instanceof Error ? error.message : "Unable to load market data" }));
      } finally {
        if (alive) setLoading(false);
      }
    };
    load();
    const poll = window.setInterval(load, 60_000);
    const connect = () => {
      if (!alive) return;
      try {
        socket = new WebSocket(WS_URL);
        socket.onopen = () => alive && setConnected(true);
        socket.onclose = () => { if (alive) { setConnected(false); reconnectTimer = setTimeout(connect, 4000); } };
        socket.onerror = () => socket?.close();
        socket.onmessage = (event) => {
          try {
            const message = JSON.parse(event.data as string) as { type?: string; data?: MarketSnapshot };
            if ((message.type === "market_snapshot" || message.type === "market_error") && message.data && alive) {
              setSnapshot({ ...message.data, assets: message.data.assets ?? [], stale: Boolean(message.data.stale) });
            }
          } catch { /* ignore */ }
        };
      } catch { if (alive) setConnected(false); }
    };
    connect();
    return () => { alive = false; window.clearInterval(poll); if (reconnectTimer) clearTimeout(reconnectTimer); socket?.close(); };
  }, []);

  const loadChartAndAnalysis = useCallback(async (symbol: string, mkt: "spot" | "futures" | "forex", tf: string) => {
    setChartLoading(true);
    setAnalysisError(null);
    try {
      const [cRes, aRes] = await Promise.all([
        fetchCandles(symbol, tf, 200, mkt),
        fetchScannerAnalyze(symbol, mkt, tf, false),
      ]);
      setCandles(cRes.candles || []);
      setAnalysis(aRes);
      setSelectedSymbol(symbol);
      setPairQuery(symbol);
      const list = cRes.candles || [];
      if (list.length && list[list.length - 1]?.close != null) setLivePrice(Number(list[list.length - 1].close));
    } catch (e) {
      setAnalysisError(e instanceof Error ? e.message : "Analysis failed");
      setAnalysis(null);
    } finally {
      setChartLoading(false);
    }
  }, []);

  useEffect(() => { void loadChartAndAnalysis(selectedSymbol, marketType, interval); }, [marketType, interval]); // eslint-disable-line

  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      fetchBinancePairs(marketType, pairQuery.trim(), 1, 200)
        .then((data) => { if (active) { setBinancePairs(data.pairs || []); setPairsError(null); } })
        .catch((error) => { if (active) setPairsError(error instanceof Error ? error.message : "Unable to load pairs"); });
    }, 250);
    return () => { active = false; window.clearTimeout(timer); };
  }, [marketType, pairQuery]);

  // Live candles every 5s — last close drives the live price display
  useEffect(() => {
    let active = true;
    let busy = false;
    let lastAnalysisAt = 0;
    const tick = async () => {
      if (busy || !active) return;
      busy = true;
      try {
        const latest = await fetchCandles(selectedSymbol, interval, 200, marketType);
        if (!active) return;
        const list = latest.candles || [];
        setCandles(list);
        if (list.length) {
          const last = list[list.length - 1];
          if (last?.close != null && Number.isFinite(Number(last.close))) setLivePrice(Number(last.close));
        }
        if (Date.now() - lastAnalysisAt >= 45_000) {
          const updated = await fetchScannerAnalyze(selectedSymbol, marketType, interval, true);
          if (active) setAnalysis(updated);
          lastAnalysisAt = Date.now();
        }
      } catch (error) {
        if (active) setAnalysisError(error instanceof Error ? error.message : "Chart refresh failed");
      } finally { busy = false; }
    };
    void tick();
    const timer = window.setInterval(tick, 5_000);
    return () => { active = false; window.clearInterval(timer); };
  }, [selectedSymbol, marketType, interval]);

  const loadPairFromSearch = () => {
    const pair = pairQuery.trim().toUpperCase().replace(/[\/_-]/g, "");
    if (!pair) return;
    void loadChartAndAnalysis(
      marketType === "forex" ? pair.replace(/=X$/i, "") : (pair.endsWith("USDT") ? pair : `${pair}USDT`),
      marketType,
      interval,
    );
  };

  const loadRankings = async (force = false) => {
    setScanLoading(true);
    try {
      const data = force ? await runScan(marketType, interval, 30) : await fetchRankings(marketType, interval);
      setRankings(data);
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Scan failed";
      setAnalysisError(msg.includes("451") || msg.toLowerCase().includes("restricted")
        ? "Binance blocked this region (HTTP 451). Try Forex mode, or deploy backend on a non-restricted VPS."
        : msg);
    } finally {
      setScanLoading(false);
    }
  };

  useEffect(() => { void loadRankings(false); }, [marketType, interval]); // eslint-disable-line

  const assets = useMemo(() => {
    const list = snapshot.assets ?? [];
    const filtered = list.filter((a) => `${a.name ?? ""} ${a.symbol ?? ""}`.toLowerCase().includes(query.toLowerCase()));
    return [...filtered].sort((a, b) => {
      if (sort === "change") return (b.change_24h_pct ?? -Infinity) - (a.change_24h_pct ?? -Infinity);
      if (sort === "volume") return (b.volume_24h_usd ?? 0) - (a.volume_24h_usd ?? 0);
      return (a.rank ?? 9999) - (b.rank ?? 9999);
    });
  }, [snapshot.assets, query, sort]);

  const gainers = (snapshot.assets ?? []).filter((a) => (a.change_24h_pct ?? 0) > 0).length;
  const losers = (snapshot.assets ?? []).filter((a) => (a.change_24h_pct ?? 0) < 0).length;
  const updated = snapshot.updated_at ? new Date(snapshot.updated_at).toLocaleTimeString() : "Waiting";

  const onAnalyzeAgents = async () => {
    if (!agentSymbol.trim()) return;
    setAgentLoading(true); setAgentError(null);
    try { setAgentRun(await runAgents(agentSymbol.trim(), interval)); }
    catch (e) { setAgentError(e instanceof Error ? e.message : "Agent run failed"); setAgentRun(null); }
    finally { setAgentLoading(false); }
  };

  const analyzeAsset = (symbol: string) => {
    setAgentSymbol(symbol);
    const pair = symbol.toUpperCase().endsWith("USDT") ? symbol.toUpperCase() : `${symbol.toUpperCase()}USDT`;
    void loadChartAndAnalysis(pair, marketType === "forex" ? "spot" : marketType, interval);
    void (async () => {
      setAgentLoading(true); setAgentError(null);
      try { setAgentRun(await runAgents(symbol, interval)); }
      catch (e) { setAgentError(e instanceof Error ? e.message : "Agent run failed"); setAgentRun(null); }
      finally { setAgentLoading(false); }
    })();
  };

  const plan: TradePlan | null = agentRun?.trade_plan ?? agentRun?.aggregation?.trade_plan ?? null;
  const agg = agentRun?.aggregation;
  const selectFromRank = (r: ScannerResult) => { void loadChartAndAnalysis(r.symbol, marketType, interval); };

  return (
    <main className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark"><Activity size={21} /></div>
          <div>
            <strong>TRADING3 <span>SCANNER</span></strong>
            <small>SPOT · FUTURES · FOREX · RESEARCH ONLY</small>
          </div>
        </div>
        <div className="top-actions">
          <div className="market-toggle">
            <button type="button" className={marketType === "spot" ? "active" : ""} onClick={() => { setMarketType("spot"); setSelectedSymbol("BTCUSDT"); setPairQuery("BTCUSDT"); }}>Spot</button>
            <button type="button" className={marketType === "futures" ? "active" : ""} onClick={() => { setMarketType("futures"); setSelectedSymbol("BTCUSDT"); setPairQuery("BTCUSDT"); }}>Futures</button>
            <button type="button" className={marketType === "forex" ? "active" : ""} onClick={() => { setMarketType("forex"); setSelectedSymbol("EURUSD"); setPairQuery("EUR"); }}>Forex</button>
          </div>
          <span className="paper-pill"><span className="pulse-dot" /> ANALYSIS ONLY</span>
          <span className={`connection ${connected ? "online" : ""}`}>
            {connected ? <Wifi size={15} /> : <WifiOff size={15} />}
            {connected ? " WebSocket" : " REST"}
          </span>
        </div>
      </header>

      <section className="hero">
        <div>
          <div className="eyebrow"><Radio size={14} /> {marketType === "forex" ? "FOREX" : "BINANCE"} {marketType.toUpperCase()} <span className="live-label">PUBLIC DATA</span></div>
          <h1>Full-market scanner with <em>real levels on chart.</em></h1>
          <p>Crypto USDT pairs + Forex majors · multi-timeframe setups · entry / stop / take-profit overlays. Research only — no live orders.</p>
        </div>
        <div className="refresh-card"><Clock3 size={16} /><div><small>LAST SNAPSHOT</small><strong>{updated}</strong></div></div>
      </section>

      <div className="notice">
        <ShieldCheck size={17} />
        <span><b>No live trading.</b> Scores are directional technical consensus, not probability of profit. Levels from ATR/structure on real candles. Chart shows ENTRY (blue), SL (red), TP1–TP3 (green).</span>
      </div>

      <section className="stats-grid">
        <div className="stat-card"><div className="stat-head">MARKET <CandlestickChart size={17} /></div><strong>{marketType.toUpperCase()}</strong><span className="stat-foot">{marketType === "forex" ? "Yahoo Finance public" : "Binance public API"}</span></div>
        <div className="stat-card"><div className="stat-head">GAINERS <ArrowUpRight size={17} /></div><strong className="green">{gainers}</strong><span className="stat-foot">Top-50 CG reference</span></div>
        <div className="stat-card"><div className="stat-head">LOSERS <ArrowDownRight size={17} /></div><strong className="red">{losers}</strong><span className="stat-foot">Negative 24h change</span></div>
        <div className="stat-card"><div className="stat-head">SCANNER <Target size={17} /></div><strong>{rankings?.scanned ?? "—"}</strong><span className="stat-foot">Pairs last scan</span></div>
      </section>

      <section className="market-panel" style={{ marginBottom: 18 }}>
        <div className="panel-heading">
          <div>
            <div className="eyebrow"><CandlestickChart size={14} /> CHART & LEVELS</div>
            <h2>{selectedSymbol} · {marketType} · {interval}{livePrice != null ? ` · ${money(livePrice, marketType === "forex")}` : ""}</h2>
          </div>
          <div className="tf-row">
            <input aria-label="Trading pair" list="pair-options" value={pairQuery}
              onChange={(e) => setPairQuery(e.target.value.toUpperCase())}
              onKeyDown={(e) => { if (e.key === "Enter") loadPairFromSearch(); }}
              placeholder={marketType === "forex" ? "e.g. EURUSD" : "e.g. BTCUSDT"}
              style={{ width: 165, minWidth: 110, padding: "7px 9px", borderRadius: 6, border: "1px solid #29364a", background: "#111b28", color: "#e4eaf2" }} />
            <datalist id="pair-options">{binancePairs.map((pair) => <option key={pair.symbol} value={pair.symbol} />)}</datalist>
            <button type="button" onClick={loadPairFromSearch}>Load pair</button>
            {TIMEFRAMES.map((tf) => <button key={tf} type="button" className={interval === tf ? "active" : ""} onClick={() => setIntervalTf(tf)}>{tf}</button>)}
          </div>
        </div>
        {marketType === "forex" ? (
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6, padding: "0 22px 12px" }}>
            {FOREX_MAJORS.map((p) => (
              <button
                key={p}
                type="button"
                className={selectedSymbol === p ? "active" : ""}
                style={{ fontSize: 12, padding: "4px 8px" }}
                onClick={() => void loadChartAndAnalysis(p, "forex", interval)}
              >
                {p}
              </button>
            ))}
          </div>
        ) : null}
        {livePrice != null ? (
          <div style={{ padding: "0 22px 8px", fontSize: 13, color: "#9aa4b2" }}>
            Live price: <strong style={{ color: "#e4eaf2" }}>{money(livePrice, marketType === "forex")}</strong>
            <span style={{ marginLeft: 8, fontSize: 11 }}>(updates every 5s)</span>
          </div>
        ) : null}
        {analysisError ? <div className="error-banner"><AlertTriangle size={16} />{analysisError}</div> : null}
        {pairsError ? <div className="error-banner"><AlertTriangle size={16} />{pairsError}</div> : null}
        <div className="workspace" style={{ padding: "0 22px 18px" }}>
          <div>
            {chartLoading ? <div className="empty">Loading chart…</div> : null}
            <TradingChart candles={candles} analysis={analysis} height={420} />
          </div>
          <div className="analysis-panel">
            <h3>Trade analysis — where to put your trade</h3>
            {analysis ? (
              <>
                <div className="analysis-meta">
                  <div><small>SETUP</small><strong className={setupClass(analysis.setup)}>{analysis.setup.toUpperCase()}</strong></div>
                  <div><small>SCORE (not P(profit))</small><strong>{analysis.score?.toFixed(3)}</strong></div>
                  <div><small>TREND</small><strong>{analysis.trend}</strong></div>
                  <div><small>PRICE</small><strong>{money(analysis.price, marketType === "forex")}</strong></div>
                  <div><small>RSI</small><strong>{analysis.rsi?.toFixed(1) ?? "—"}</strong></div>
                  <div><small>ADX</small><strong>{analysis.adx?.toFixed(1) ?? "—"}</strong></div>
                </div>
                {analysis.entry != null && !(marketType === "spot" && analysis.setup === "bearish") ? (
                  <ul className="level-list">
                    <li><span>Live</span><b>{money(livePrice ?? analysis.price, marketType === "forex")}</b></li>
                    <li><span>Entry</span><b>{money(analysis.entry, marketType === "forex")}</b></li>
                    <li><span>Stop loss</span><b className="sig-sell">{money(analysis.stop_loss, marketType === "forex")}</b></li>
                    <li><span>TP1</span><b className="sig-buy">{money(analysis.take_profit_1, marketType === "forex")}</b></li>
                    <li><span>TP2</span><b className="sig-buy">{money(analysis.take_profit_2, marketType === "forex")}</b></li>
                    <li><span>TP3</span><b className="sig-buy">{money(analysis.take_profit_3, marketType === "forex")}</b></li>
                    <li><span>R:R</span><b>{analysis.risk_reward ?? "—"}</b></li>
                    <li><span>Support</span><b>{money(analysis.support, marketType === "forex")}</b></li>
                    <li><span>Resistance</span><b>{money(analysis.resistance, marketType === "forex")}</b></li>
                    {marketType === "futures" && analysis.funding_rate != null ? (
                      <li><span>Funding</span><b>{(analysis.funding_rate * 100).toFixed(4)}%</b></li>
                    ) : null}
                  </ul>
                ) : (
                  <div className="no-trade">{marketType === "spot" && analysis.setup === "bearish" ? "BEARISH MARKET — Spot shorting is unsupported; no short trade plan is shown." : "NO TRADE — conditions unclear, conflicting, or no valid levels."}</div>
                )}
                <p style={{ fontSize: 11, color: "#8b99ad", marginTop: 12, lineHeight: 1.5 }}>{analysis.explanation}</p>
                {analysis.confirmation?.length ? <p style={{ fontSize: 11, color: "#62d9a8" }}>Evidence: {analysis.confirmation.slice(0, 4).join(" · ")}</p> : null}
                {analysis.conflicts?.length ? <p style={{ fontSize: 11, color: "#ffb0b8" }}>Conflicts: {analysis.conflicts.slice(0, 3).join(" · ")}</p> : null}
              </>
            ) : (
              <div className="empty">Select a pair to analyze.</div>
            )}
          </div>
        </div>
      </section>

      <section className="market-panel" style={{ marginBottom: 18 }}>
        <div className="panel-heading">
          <div>
            <div className="eyebrow"><Target size={14} /> MARKET SCANNER</div>
            <h2>Strongest setups · {marketType}</h2>
          </div>
          <button className="btn-primary" type="button" disabled={scanLoading} onClick={() => void loadRankings(true)}>
            <RefreshCw size={14} style={{ marginRight: 6, verticalAlign: "middle" }} />
            {scanLoading ? "Scanning…" : "Rescan"}
          </button>
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16, padding: "0 22px 18px" }}>
          <div className="rank-section">
            <h3 className="setup-bullish">Bullish</h3>
            {(rankings?.bullish || []).slice(0, 10).map((r) => (
              <button key={r.symbol + "b"} type="button" className="rank-row" onClick={() => selectFromRank(r)}>
                <span>{r.symbol}</span>
                <span className="setup-bullish">{r.score?.toFixed(2)}</span>
              </button>
            ))}
            {!rankings?.bullish?.length ? <div className="empty">No bullish setups — press Rescan</div> : null}
          </div>
          <div className="rank-section">
            <h3 className="setup-bearish">Bearish</h3>
            {(rankings?.bearish || []).slice(0, 10).map((r) => (
              <button key={r.symbol + "s"} type="button" className="rank-row" onClick={() => selectFromRank(r)}>
                <span>{r.symbol}</span>
                <span className="setup-bearish">{r.score?.toFixed(2)}</span>
              </button>
            ))}
            {!rankings?.bearish?.length ? <div className="empty">No bearish setups — press Rescan</div> : null}
          </div>
        </div>
      </section>

      <section className="market-panel">
        <div className="panel-heading">
          <div>
            <div className="eyebrow"><Bot size={14} /> AI AGENTS</div>
            <h2>Multi-agent research</h2>
          </div>
          <div className="tf-row">
            <input value={agentSymbol} onChange={(e) => setAgentSymbol(e.target.value.toUpperCase())} placeholder="BTC or ETH" style={{ width: 100, padding: "7px 9px", borderRadius: 6, border: "1px solid #29364a", background: "#111b28", color: "#e4eaf2" }} />
            <button className="btn-primary" type="button" disabled={agentLoading} onClick={() => void onAnalyzeAgents()}>{agentLoading ? "Running…" : "Run agents"}</button>
          </div>
        </div>
        {agentError ? <div className="error-banner"><AlertTriangle size={16} />{agentError}</div> : null}
        {agg ? (
          <div style={{ padding: "0 22px 18px" }}>
            <div className="analysis-meta">
              <div><small>SIGNAL</small><strong className={signalClass(agg.signal)}>{agg.signal}</strong></div>
              <div><small>CONFIDENCE</small><strong>{(agg.confidence * 100).toFixed(0)}%</strong></div>
              <div><small>RISK VETO</small><strong>{agg.risk_veto ? "YES" : "NO"}</strong></div>
            </div>
            <p style={{ fontSize: 12, color: "#9aa4b2" }}>{agg.explanation}</p>
            {plan ? (
              <ul className="level-list">
                <li><span>Bias</span><b>{plan.bias}</b></li>
                <li><span>Entry</span><b>{money(plan.suggested_entry)}</b></li>
                <li><span>SL</span><b className="sig-sell">{money(plan.stop_loss)}</b></li>
                <li><span>TP1</span><b className="sig-buy">{money(plan.take_profit_1)}</b></li>
                <li><span>TP2</span><b className="sig-buy">{money(plan.take_profit_2)}</b></li>
              </ul>
            ) : null}
          </div>
        ) : null}
      </section>

      <section className="market-panel" style={{ marginTop: 18 }}>
        <div className="panel-heading">
          <div>
            <div className="eyebrow"><Search size={14} /> TOP ASSETS</div>
            <h2>CoinGecko snapshot</h2>
          </div>
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Filter…" style={{ width: 140, padding: "7px 9px", borderRadius: 6, border: "1px solid #29364a", background: "#111b28", color: "#e4eaf2" }} />
        </div>
        <div className="asset-table-wrap">
          {loading ? <div className="empty">Loading market…</div> : null}
          <table className="asset-table">
            <thead>
              <tr>
                <th onClick={() => setSort("rank")}>#</th>
                <th>Asset</th>
                <th onClick={() => setSort("change")}>24h</th>
                <th onClick={() => setSort("volume")}>Vol</th>
                <th>7d</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {assets.slice(0, 30).map((a) => (
                <tr key={a.id}>
                  <td>{a.rank ?? "—"}</td>
                  <td><strong>{a.symbol}</strong> <span className="muted">{a.name}</span></td>
                  <td className={(a.change_24h_pct ?? 0) >= 0 ? "green" : "red"}>{(a.change_24h_pct ?? 0).toFixed(2)}%</td>
                  <td>{a.volume_24h_usd != null ? `$${(a.volume_24h_usd / 1e6).toFixed(1)}M` : "—"}</td>
                  <td><Sparkline values={a.sparkline_7d || []} positive={(a.change_24h_pct ?? 0) >= 0} /></td>
                  <td><button type="button" onClick={() => analyzeAsset(a.symbol)}>Analyze</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </main>
  );
}
