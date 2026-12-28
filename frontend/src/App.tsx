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

function money(value: number | null | undefined): string {
  if (value == null) return "-";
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
  const [marketType, setMarketType] = useState<"spot" | "futures">("spot");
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

  const loadChartAndAnalysis = useCallback(async (symbol: string, mkt: "spot" | "futures", tf: string) => {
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
        .catch((error) => { if (active) setPairsError(error instanceof Error ? error.message : "Unable to load Binance pairs"); });
    }, 250);
    return () => { active = false; window.clearTimeout(timer); };
  }, [marketType, pairQuery]);

  // Refresh the chart candle stream periodically; refresh the analysis less often to limit API load.
  useEffect(() => {
    let active = true;
    let busy = false;
    let lastAnalysisAt = 0;
    const timer = window.setInterval(async () => {
      if (busy) return;
      busy = true;
      try {
        const latest = await fetchCandles(selectedSymbol, interval, 200, marketType);
        if (active) setCandles(latest.candles || []);
        if (Date.now() - lastAnalysisAt >= 60_000) {
          const updated = await fetchScannerAnalyze(selectedSymbol, marketType, interval, true);
          if (active) setAnalysis(updated);
          lastAnalysisAt = Date.now();
        }
      } catch (error) {
        if (active) setAnalysisError(error instanceof Error ? error.message : "Chart refresh failed");
      } finally { busy = false; }
    }, 15_000);
    return () => { active = false; window.clearInterval(timer); };
  }, [selectedSymbol, marketType, interval]);

  const loadPairFromSearch = () => {
    const pair = pairQuery.trim().toUpperCase().replace(/[\/_-]/g, "");
    if (!pair) return;
    void loadChartAndAnalysis(pair.endsWith("USDT") ? pair : `${pair}USDT`, marketType, interval);
  };

  const loadRankings = async (force = false) => {
    setScanLoading(true);
    try {
      const data = force ? await runScan(marketType, interval, 200) : await fetchRankings(marketType, interval);
      setRankings(data);
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Scan failed";
      setAnalysisError(msg.includes("451") || msg.toLowerCase().includes("restricted")
        ? "Binance blocked this region (HTTP 451). Deploy backend on a non-restricted VPS."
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

  const topSymbols = useMemo(() => (snapshot.assets ?? []).slice(0, 12).map((a) => a.symbol).filter(Boolean), [snapshot.assets]);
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
    void loadChartAndAnalysis(pair, marketType, interval);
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
            <small>SPOT & FUTURES · RESEARCH ONLY</small>
          </div>
        </div>
        <div className="top-actions">
          <div className="market-toggle">
            <button type="button" className={marketType === "spot" ? "active" : ""} onClick={() => setMarketType("spot")}>Spot</button>
            <button type="button" className={marketType === "futures" ? "active" : ""} onClick={() => setMarketType("futures")}>Futures</button>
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
          <div className="eyebrow"><Radio size={14} /> BINANCE {marketType.toUpperCase()} <span className="live-label">PUBLIC DATA</span></div>
          <h1>Full-market scanner with <em>real levels on chart.</em></h1>
          <p>Dynamic USDT pairs · multi-timeframe setups · entry / stop / take-profit overlays. No hardcoded list. No live orders.</p>
        </div>
        <div className="refresh-card"><Clock3 size={16} /><div><small>LAST SNAPSHOT</small><strong>{updated}</strong></div></div>
      </section>

      <div className="notice">
        <ShieldCheck size={17} />
        <span><b>No live trading.</b> Scores are directional technical consensus, not probability of profit. Levels from ATR/structure on real candles.</span>
      </div>

      <section className="stats-grid">
        <div className="stat-card"><div className="stat-head">MARKET <CandlestickChart size={17} /></div><strong>{marketType.toUpperCase()}</strong><span className="stat-foot">Binance public API</span></div>
        <div className="stat-card"><div className="stat-head">GAINERS <ArrowUpRight size={17} /></div><strong className="green">{gainers}</strong><span className="stat-foot">Top-50 CG reference</span></div>
        <div className="stat-card"><div className="stat-head">LOSERS <ArrowDownRight size={17} /></div><strong className="red">{losers}</strong><span className="stat-foot">Negative 24h change</span></div>
        <div className="stat-card"><div className="stat-head">SCANNER <Target size={17} /></div><strong>{rankings?.scanned ?? "—"}</strong><span className="stat-foot">Pairs last scan</span></div>
      </section>

      <section className="market-panel" style={{ marginBottom: 18 }}>
        <div className="panel-heading">
          <div>
            <div className="eyebrow"><CandlestickChart size={14} /> CHART & LEVELS</div>
            <h2>{selectedSymbol} · {marketType} · {interval}</h2>
          </div>
          <div className="tf-row">
            <input aria-label="Binance trading pair" list="binance-pair-options" value={pairQuery}
              onChange={(e) => setPairQuery(e.target.value.toUpperCase())}
              onKeyDown={(e) => { if (e.key === "Enter") loadPairFromSearch(); }}
              placeholder="Search pair e.g. BTCUSDT"
              style={{ width: 165, minWidth: 110, padding: "7px 9px", borderRadius: 6, border: "1px solid #29364a", background: "#111b28", color: "#e4eaf2" }} />
            <datalist id="binance-pair-options">{binancePairs.map((pair) => <option key={pair.symbol} value={pair.symbol} />)}</datalist>
            <button type="button" onClick={loadPairFromSearch}>Load pair</button>
            {TIMEFRAMES.map((tf) => <button key={tf} type="button" className={interval === tf ? "active" : ""} onClick={() => setIntervalTf(tf)}>{tf}</button>)}
          </div>
        </div>
        {analysisError ? <div className="error-banner"><AlertTriangle size={16} />{analysisError}</div> : null}
        {pairsError ? <div className="error-banner"><AlertTriangle size={16} />{pairsError}</div> : null}
        <div className="workspace" style={{ padding: "0 22px 18px" }}>
          <div>
            {chartLoading ? <div className="empty">Loading chart…</div> : null}
            <TradingChart candles={candles} analysis={analysis} height={420} />
          </div>
          <div className="analysis-panel">
            <h3>Trade analysis</h3>
            {analysis ? (
              <>
                <div className="analysis-meta">
                  <div><small>SETUP</small><strong className={setupClass(analysis.setup)}>{analysis.setup.toUpperCase()}</strong></div>
                  <div><small>SCORE (not P(profit))</small><strong>{analysis.score?.toFixed(3)}</strong></div>
                  <div><small>TREND</small><strong>{analysis.trend}</strong></div>
                  <div><small>PRICE</small><strong>{money(analysis.price)}</strong></div>
                  <div><small>RSI</small><strong>{analysis.rsi?.toFixed(1) ?? "—"}</strong></div>
                  <div><small>ADX</small><strong>{analysis.adx?.toFixed(1) ?? "—"}</strong></div>
                </div>
                {((analysis.setup === "bullish" && analysis.bias === "LONG") || (analysis.setup === "bearish" && marketType === "futures" && analysis.bias === "SHORT")) && analysis.entry != null ? (
                  <ul className="level-list">
                    <li><span>Entry</span><b>{money(analysis.entry)}</b></li>
                    <li><span>Stop loss</span><b className="sig-sell">{money(analysis.stop_loss)}</b></li>
                    <li><span>TP1</span><b className="sig-buy">{money(analysis.take_profit_1)}</b></li>
                    <li><span>TP2</span><b className="sig-buy">{money(analysis.take_profit_2)}</b></li>
                    <li><span>TP3</span><b className="sig-buy">{money(analysis.take_profit_3)}</b></li>
                    <li><span>R:R</span><b>{analysis.risk_reward ?? "—"}</b></li>
                    <li><span>Support</span><b>{money(analysis.support)}</b></li>
                    <li><span>Resistance</span><b>{money(analysis.resistance)}</b></li>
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
            <h3 className="setup-bullish">Strongest bullish</h3>
            <table className="rank-table">
              <thead><tr><th>PAIR</th><th>SCORE</th><th>RSI</th><th>Δ24H</th></tr></thead>
              <tbody>
                {(rankings?.bullish || []).slice(0, 10).map((r) => (
                  <tr key={r.symbol} onClick={() => selectFromRank(r)}>
                    <td>{r.symbol}</td>
                    <td className="setup-bullish">{r.score?.toFixed(2)}</td>
                    <td>{r.rsi?.toFixed(0) ?? "—"}</td>
                    <td>{r.change_24h_pct?.toFixed(2) ?? "—"}%</td>
                  </tr>
                ))}
                {!rankings?.bullish?.length ? <tr><td colSpan={4} className="empty">Run a scan to populate</td></tr> : null}
              </tbody>
            </table>
          </div>
          <div className="rank-section">
            <h3 className="setup-bearish">Strongest bearish</h3>
            <table className="rank-table">
              <thead><tr><th>PAIR</th><th>SCORE</th><th>RSI</th><th>Δ24H</th></tr></thead>
              <tbody>
                {(rankings?.bearish || []).slice(0, 10).map((r) => (
                  <tr key={r.symbol} onClick={() => selectFromRank(r)}>
                    <td>{r.symbol}</td>
                    <td className="setup-bearish">{r.score?.toFixed(2)}</td>
                    <td>{r.rsi?.toFixed(0) ?? "—"}</td>
                    <td>{r.change_24h_pct?.toFixed(2) ?? "—"}%</td>
                  </tr>
                ))}
                {!rankings?.bearish?.length ? <tr><td colSpan={4} className="empty">Run a scan to populate</td></tr> : null}
              </tbody>
            </table>
          </div>
        </div>
        <div style={{ padding: "0 22px 18px", fontSize: 11, color: "#6f7d91" }}>
          {rankings?.disclaimer || "Scores are directional consensus only."}
          {rankings?.scanned != null ? ` · Scanned ${rankings.scanned} pairs in ${rankings.duration_sec ?? "?"}s` : ""}
        </div>
      </section>

      <section className="market-panel agents-panel">
        <div className="panel-heading">
          <div>
            <div className="eyebrow"><Bot size={14} /> AI AGENTS</div>
            <h2>Research desk</h2>
          </div>
          <div className="market-status">RESEARCH ONLY · NO LIVE ORDERS</div>
        </div>
        <div className="agent-controls">
          <label className="search-box agent-symbol">
            <Crosshair size={16} />
            <input value={agentSymbol} onChange={(e) => setAgentSymbol(e.target.value.toUpperCase())}
              placeholder="Symbol e.g. BTC" onKeyDown={(e) => { if (e.key === "Enter") void onAnalyzeAgents(); }} />
          </label>
          <button className="btn-primary" type="button" disabled={agentLoading} onClick={() => void onAnalyzeAgents()}>
            {agentLoading ? "Running agents…" : "Run 10 agents"}
          </button>
          <div className="chip-row">
            {topSymbols.map((s) => (
              <button key={s} type="button" className="chip" onClick={() => analyzeAsset(s)}>{s}</button>
            ))}
          </div>
        </div>
        {agentError ? <div className="error-banner"><AlertTriangle size={16} />{agentError}</div> : null}
        {agg ? (
          <div className="consensus-row">
            <div className="consensus-card"><small>CONSENSUS</small><strong className={signalClass(agg.signal)}>{agg.signal}</strong>
              <span>score {agg.score?.toFixed?.(3) ?? agg.score} · conf {(agg.confidence * 100).toFixed(0)}%</span></div>
            <div className="consensus-card"><small>RISK VETO</small><strong className={agg.risk_veto ? "sig-sell" : "sig-buy"}>{agg.risk_veto ? "BLOCKED" : "CLEAR"}</strong>
              <span>{agg.risk_veto ? agg.risk_explanation || "Veto active" : "Risk checks passed"}</span></div>
            <div className="consensus-card"><small>BIAS</small><strong className={signalClass(plan?.bias || "NONE")}>{plan?.bias || "NONE"}</strong>
              <span>{plan?.action || "-"}</span></div>
          </div>
        ) : null}
        {plan && plan.suggested_entry != null ? (
          <div className="plan-grid">
            <div className="plan-card"><Target size={15} /><small>ENTRY</small><strong>{money(plan.suggested_entry)}</strong></div>
            <div className="plan-card plan-sl"><small>STOP LOSS</small><strong>{money(plan.stop_loss)}</strong></div>
            <div className="plan-card plan-tp"><small>TAKE PROFIT 1</small><strong>{money(plan.take_profit_1)}</strong><span>R:R {plan.risk_reward_1 ?? "-"}</span></div>
            <div className="plan-card plan-tp"><small>TAKE PROFIT 2</small><strong>{money(plan.take_profit_2)}</strong><span>R:R {plan.risk_reward_2 ?? "-"}</span></div>
            <div className="plan-card"><small>SUPPORT</small><strong>{money(plan.support)}</strong></div>
            <div className="plan-card"><small>RESISTANCE</small><strong>{money(plan.resistance)}</strong></div>
          </div>
        ) : null}
        {agentRun?.results ? (
          <div className="agent-grid">
            {agentRun.results.map((r: AgentResult) => (
              <div key={r.agent_id} className="agent-card">
                <div className="agent-card-top"><b>{r.agent_name}</b><span className={`sig-pill ${signalClass(r.signal)}`}>{r.signal}</span></div>
                <div className="agent-meta">conf {(r.confidence * 100).toFixed(0)}% · {r.status}{r.duration_ms != null ? ` · ${r.duration_ms.toFixed(0)}ms` : ""}</div>
                <p>{r.explanation}</p>
              </div>
            ))}
          </div>
        ) : (
          <div className="empty agents-empty">Pick a symbol and run the 10 agents.</div>
        )}
      </section>

      <section className="market-panel" style={{ marginTop: 18 }}>
        <div className="panel-heading">
          <div>
            <div className="eyebrow"><Gauge size={14} /> MARKET WATCH</div>
            <h2>Top cryptocurrencies (CoinGecko reference)</h2>
          </div>
          <div className="market-status">
            <span className={`status-dot ${snapshot.status === "live" ? "ok" : ""}`} />
            {snapshot.status === "live" ? "Feed live" : snapshot.status}
          </div>
        </div>
        {snapshot.error ? <div className="error-banner"><AlertTriangle size={16} />{snapshot.error}</div> : null}
        <div className="toolbar">
          <label className="search-box"><Search size={16} />
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search coin or symbol..." />
          </label>
          <select value={sort} onChange={(e) => setSort(e.target.value as "rank" | "change" | "volume")}>
            <option value="rank">Market cap rank</option>
            <option value="change">24h change</option>
            <option value="volume">24h volume</option>
          </select>
        </div>
        <div className="table-wrap">
          <table>
            <thead><tr><th>ASSET</th><th>PRICE</th><th>24H CHANGE</th><th>7D TREND</th><th>MARKET CAP</th><th>24H VOLUME</th><th>ANALYZE</th></tr></thead>
            <tbody>
              {loading && assets.length === 0 ? <tr><td colSpan={7} className="empty">Loading…</td></tr> : null}
              {!loading && assets.length === 0 ? <tr><td colSpan={7} className="empty">No matching assets.</td></tr> : null}
              {assets.map((asset) => {
                const change = asset.change_24h_pct;
                const positive = (change ?? 0) >= 0;
                return (
                  <tr key={asset.id}>
                    <td>
                      <div className="asset-cell">
                        <span className="rank">{asset.rank ?? "-"}</span>
                        {asset.image ? <img src={asset.image} alt="" /> : <span className="coin-placeholder">{(asset.symbol ?? "?").slice(0, 1)}</span>}
                        <div><b>{asset.name}</b><small>{asset.symbol}</small></div>
                      </div>
                    </td>
                    <td className="price">{money(asset.price_usd)}</td>
                    <td><span className={`change ${positive ? "green-bg" : "red-bg"}`}>{positive ? "+" : ""}{change?.toFixed(2) ?? "-"}%</span></td>
                    <td><Sparkline values={asset.sparkline_7d ?? []} positive={positive} /></td>
                    <td>{money(asset.market_cap_usd)}</td>
                    <td>{money(asset.volume_24h_usd)}</td>
                    <td><button type="button" className="chip" onClick={() => analyzeAsset(asset.symbol)}>Analyze</button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div className="table-footer">
          <span>Showing {assets.length} of {snapshot.count} assets</span>
          <span>CoinGecko top list · Scanner uses full Binance USDT universe</span>
        </div>
      </section>

      <footer>
        <div className="footer-brand"><CircleDollarSign size={17} /> TRADING3</div>
        <span>Research only. No real-money trading is enabled.</span>
        <span className="version">V2 · SPOT+FUTURES · SCANNER · CHARTS</span>
      </footer>
    </main>
  );
}
