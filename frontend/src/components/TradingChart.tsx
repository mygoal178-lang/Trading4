import { useEffect, useRef } from "react";
import {
  createChart,
  type IChartApi,
  type ISeriesApi,
  type CandlestickData,
  type Time,
  ColorType,
  CrosshairMode,
} from "lightweight-charts";
import type { Candle, ScannerResult } from "../api";

type Props = {
  candles: Candle[];
  analysis: ScannerResult | null;
  height?: number;
};

export default function TradingChart({ candles, analysis, height = 420 }: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi<"Histogram"> | null>(null);

  useEffect(() => {
    if (!containerRef.current) return;
    const chart = createChart(containerRef.current, {
      height,
      layout: {
        background: { type: ColorType.Solid, color: "#0b0f14" },
        textColor: "#9aa4b2",
      },
      grid: {
        vertLines: { color: "#1a2230" },
        horzLines: { color: "#1a2230" },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: "#1a2230" },
      timeScale: { borderColor: "#1a2230", timeVisible: true, secondsVisible: false },
    });
    const candleSeries = chart.addCandlestickSeries({
      upColor: "#35d49a",
      downColor: "#ff647c",
      borderUpColor: "#35d49a",
      borderDownColor: "#ff647c",
      wickUpColor: "#35d49a",
      wickDownColor: "#ff647c",
    });
    const volumeSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "vol",
    });
    chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });

    chartRef.current = chart;
    candleSeriesRef.current = candleSeries;
    volumeSeriesRef.current = volumeSeries;

    const ro = new ResizeObserver(() => {
      if (containerRef.current) {
        chart.applyOptions({ width: containerRef.current.clientWidth });
      }
    });
    ro.observe(containerRef.current);

    return () => {
      ro.disconnect();
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      volumeSeriesRef.current = null;
    };
  }, [height]);

  useEffect(() => {
    if (!candleSeriesRef.current || !volumeSeriesRef.current || !candles.length) return;
    const data: CandlestickData[] = candles.map((c) => ({
      time: Math.floor(c.open_time / 1000) as Time,
      open: c.open,
      high: c.high,
      low: c.low,
      close: c.close,
    }));
    const vol = candles.map((c) => ({
      time: Math.floor(c.open_time / 1000) as Time,
      value: c.volume,
      color: c.close >= c.open ? "rgba(53,212,154,0.35)" : "rgba(255,100,124,0.35)",
    }));
    candleSeriesRef.current.setData(data);
    volumeSeriesRef.current.setData(vol as any);
    chartRef.current?.timeScale().fitContent();
  }, [candles]);

  useEffect(() => {
    if (!candleSeriesRef.current || !analysis) return;
    const series = candleSeriesRef.current;
    const lines: ReturnType<typeof series.createPriceLine>[] = [];

    const add = (price: number | null | undefined, color: string, title: string, style = 0) => {
      if (price == null || !Number.isFinite(price)) return;
      lines.push(
        series.createPriceLine({
          price,
          color,
          lineWidth: 2,
          lineStyle: style as any,
          axisLabelVisible: true,
          title,
        })
      );
    };

    add(analysis.entry, "#3b82f6", "ENTRY");
    if (analysis.entry != null && analysis.atr != null && analysis.atr > 0) {
      const zoneHalfWidth = analysis.atr * 0.15;
      add(analysis.entry - zoneHalfWidth, "rgba(59,130,246,0.75)", "ENTRY ZONE LOW", 2);
      add(analysis.entry + zoneHalfWidth, "rgba(59,130,246,0.75)", "ENTRY ZONE HIGH", 2);
    }
    add(analysis.stop_loss, "#ff647c", "SL");
    add(analysis.take_profit_1, "#35d49a", "TP1");
    add(analysis.take_profit_2, "#22c55e", "TP2");
    add(analysis.take_profit_3, "#16a34a", "TP3");
    add(analysis.support, "#a78bfa", "S", 2);
    add(analysis.resistance, "#fbbf24", "R", 2);
    add(analysis.ema9 ?? undefined, "#60a5fa", "EMA9", 2);
    add(analysis.ema21 ?? undefined, "#818cf8", "EMA21", 2);
    add(analysis.ema50 ?? undefined, "#c084fc", "EMA50", 2);

    return () => {
      lines.forEach((l) => {
        try {
          series.removePriceLine(l);
        } catch {
          /* ignore */
        }
      });
    };
  }, [analysis, candles]);

  return (
    <div className="chart-wrap">
      <div ref={containerRef} className="chart-canvas" style={{ width: "100%", height }} />
      {!candles.length ? <div className="chart-empty">Loading candles…</div> : null}
    </div>
  );
}
