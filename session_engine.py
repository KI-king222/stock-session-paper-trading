"""Version 4.2 – Session-Bias, soft SMA-Filter, Teil-Lohn."""
from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yfinance as yf

ROOT = Path(__file__).resolve().parent
STATE_DIR = ROOT / "state"
CFG_PATH = ROOT / "config.json"
PORTFOLIO = STATE_DIR / "portfolio_state.json"
STATUS = STATE_DIR / "last_run_status.json"


def load_json(path: Path, default=None):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def now_berlin() -> datetime:
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("Europe/Berlin"))
    except Exception:
        return datetime.now()


def in_window(cfg: dict, kind: str) -> bool:
    n = now_berlin()
    hhmm = n.strftime("%H:%M")
    if kind == "signal":
        w = cfg.get("signal_window_cet") or {}
        return w.get("start", "15:10") <= hhmm <= w.get("end", "15:25")
    if kind == "force_close":
        return hhmm >= (cfg.get("force_close_cet") or "21:55")
    return False


def futures_bias_pct(tickers: List[str]) -> Tuple[float, Dict[str, float]]:
    details: Dict[str, float] = {}
    vals: List[float] = []
    for t in tickers:
        try:
            h = yf.Ticker(t).history(period="5d", interval="1d", auto_adjust=True)
            if h is None or len(h) < 2:
                h = yf.Ticker(t).history(period="2d", interval="15m", auto_adjust=True)
            if h is None or h.empty:
                continue
            closes = h["Close"].dropna()
            if len(closes) < 2:
                continue
            prev, last = float(closes.iloc[-2]), float(closes.iloc[-1])
            if prev <= 0:
                continue
            pct = (last / prev - 1.0) * 100.0
            details[t] = round(pct, 4)
            vals.append(pct)
        except Exception as e:
            print(f"futures {t}: {e}")
    if not vals:
        return 0.0, details
    return sum(vals) / len(vals), details


def spy_gap_pct() -> Optional[float]:
    try:
        h = yf.Ticker("SPY").history(period="5d", interval="1d", auto_adjust=True)
        if h is None or len(h) < 2:
            return None
        prev_c = float(h["Close"].iloc[-2])
        o = float(h["Open"].iloc[-1])
        if prev_c <= 0:
            return None
        return (o / prev_c - 1.0) * 100.0
    except Exception as e:
        print(f"gap: {e}")
        return None


def market_above_sma200() -> Tuple[bool, Optional[float], Optional[float]]:
    try:
        h = yf.Ticker("SPY").history(period="1y", interval="1d", auto_adjust=True)
        if h is None or len(h) < 200:
            return True, None, None
        closes = h["Close"].dropna()
        sma = float(closes.tail(200).mean())
        last = float(closes.iloc[-1])
        return last >= sma, last, sma
    except Exception as e:
        print(f"sma200: {e}")
        return True, None, None


def is_nr7() -> bool:
    try:
        h = yf.Ticker("SPY").history(period="15d", interval="1d", auto_adjust=True)
        if h is None or len(h) < 8:
            return False
        rng = (h["High"] - h["Low"]).dropna()
        if len(rng) < 8:
            return False
        prior = float(rng.iloc[-2])
        window = rng.iloc[-8:-1]
        return prior <= float(window.min()) + 1e-9
    except Exception as e:
        print(f"nr7: {e}")
        return False


def eur_price(ticker: str) -> Optional[float]:
    try:
        t = yf.Ticker(ticker)
        raw = None
        try:
            fi = t.fast_info
            for a in ("last_price", "lastPrice", "regular_market_price", "regularMarketPrice"):
                v = getattr(fi, a, None)
                if v is None and isinstance(fi, dict):
                    v = fi.get(a)
                if v is not None and float(v) > 0:
                    raw = float(v)
                    break
        except Exception:
            pass
        if raw is None:
            h = t.history(period="1d", interval="5m", auto_adjust=True)
            if h is not None and not h.empty:
                raw = float(h["Close"].dropna().iloc[-1])
        if raw is None or raw <= 0:
            return None
        fx = yf.Ticker("EURUSD=X").history(period="5d")
        quote = float(fx["Close"].dropna().iloc[-1]) if fx is not None and not fx.empty else 1.1
        rate = 1.0 / quote if quote > 0 else 0.9
        return round(raw * rate, 4)
    except Exception as e:
        print(f"price {ticker}: {e}")
        return None


def default_portfolio(cfg: dict) -> dict:
    return {
        "starting_cash": float(cfg.get("starting_cash", 10000)),
        "cash": float(cfg.get("starting_cash", 10000)),
        "fee_per_trade": float(cfg.get("fee_per_trade", 1)),
        "external_profit": 0.0,
        "base_currency": "EUR",
        "positions": {},
        "trades": [],
        "session_date": None,
        "last_bias": None,
    }


def lock_profit(pf: dict, pnl: float, cfg: dict) -> float:
    if pnl <= 0:
        return 0.0
    if not cfg.get("lohn_on_take_profit", True):
        return 0.0
    frac = max(0.0, min(1.0, float(cfg.get("lohn_fraction", 0.25))))
    locked = pnl * frac
    pf["cash"] = float(pf["cash"]) - locked
    pf["external_profit"] = float(pf.get("external_profit") or 0) + locked
    return locked


def effective_threshold(cfg: dict, above_sma: bool) -> float:
    """soft: unter SMA200 höhere Schwelle; hard: unter SMA block (via caller)."""
    th_up = float(cfg.get("long_threshold_pct", 0.35))
    th_dn = float(cfg.get("long_threshold_below_sma_pct", 0.55))
    mode = (cfg.get("market_filter_mode") or "soft").lower()
    if not cfg.get("market_filter_sma200", True):
        return th_up
    if mode == "hard":
        return th_up  # block handled separately
    if mode == "off":
        return th_up
    # soft
    return th_up if above_sma else th_dn


def run(mode: str = "auto") -> dict:
    cfg = load_json(CFG_PATH, {}) or {}
    pf = load_json(PORTFOLIO) or default_portfolio(cfg)
    status: Dict[str, Any] = {
        "updated_at": now_berlin().isoformat(timespec="seconds"),
        "ok": True,
        "mode": mode,
        "headline": "",
        "bias_pct": None,
        "bias_details": {},
        "actions": [],
        "filters": {},
    }

    n = now_berlin()
    today = n.strftime("%Y-%m-%d")
    futures = list(cfg.get("futures") or ["ES=F", "NQ=F"])
    universe = list(cfg.get("universe") or ["SPY", "QQQ"])
    fee = float(cfg.get("fee_per_trade", 1))
    tp = float(cfg.get("take_profit_pct", 1.5))
    sl = float(cfg.get("stop_loss_pct", 0.9))
    deploy = float(cfg.get("cash_deploy_pct", 0.90))
    max_pos = int(cfg.get("max_positions", 2))
    signal_mode = (cfg.get("signal_mode") or "combo").lower()
    strong_gap = float(cfg.get("strong_gap_pct", 0.50))
    filter_mode = (cfg.get("market_filter_mode") or "soft").lower()

    do_signal = mode == "signal" or (mode == "auto" and in_window(cfg, "signal"))
    do_close = mode == "close" or (mode == "auto" and in_window(cfg, "force_close"))
    do_manage = mode in ("manage", "auto") and not do_signal

    fut_pct, bias_details = futures_bias_pct(futures)
    gap_pct = spy_gap_pct()
    if signal_mode == "gap" and gap_pct is not None:
        bias_pct = gap_pct
    elif signal_mode == "combo" and gap_pct is not None:
        bias_pct = 0.5 * fut_pct + 0.5 * gap_pct
        bias_details["SPY_gap"] = round(gap_pct, 4)
        bias_details["combo"] = round(bias_pct, 4)
    else:
        bias_pct = fut_pct

    status["bias_pct"] = round(bias_pct, 4)
    status["bias_details"] = bias_details
    pf["last_bias"] = {
        "pct": round(bias_pct, 4),
        "details": bias_details,
        "at": status["updated_at"],
        "mode": signal_mode,
    }

    above_sma, spy_px, sma200 = market_above_sma200()
    nr7 = is_nr7()
    long_th = effective_threshold(cfg, above_sma)
    status["filters"] = {
        "sma200_ok": above_sma,
        "spy": spy_px,
        "sma200": sma200,
        "nr7": nr7,
        "gap_pct": gap_pct,
        "filter_mode": filter_mode,
        "effective_th": long_th,
    }

    actions: List[str] = []

    if do_close and pf.get("positions"):
        for ticker in list(pf["positions"].keys()):
            pos = pf["positions"][ticker]
            px = eur_price(ticker) or float(pos.get("avg_cost") or 0)
            sh = float(pos["shares"])
            avg = float(pos["avg_cost"])
            proceeds = sh * px - fee
            pnl = proceeds - sh * avg
            pf["cash"] = float(pf["cash"]) + proceeds
            locked = lock_profit(pf, pnl, cfg)
            pf["trades"].append(
                {
                    "date": status["updated_at"],
                    "ticker": ticker,
                    "action": "sell",
                    "shares": sh,
                    "price": px,
                    "fee": fee,
                    "reason": f"Session-Ende · P&L {pnl:+.2f}€",
                    "locked_profit": round(locked, 2),
                }
            )
            actions.append(f"CLOSE {ticker} @ {px:.2f}€ P&L {pnl:+.2f}")
            del pf["positions"][ticker]
        pf["session_date"] = None
        status["headline"] = "Session zu · " + ("; ".join(actions) if actions else "leer")

    elif do_manage and pf.get("positions"):
        trend_hold = bool(cfg.get("trend_day_hold_eod")) and any(
            float(p.get("trend_day") or 0) for p in pf["positions"].values()
        )
        for ticker in list(pf["positions"].keys()):
            pos = pf["positions"][ticker]
            px = eur_price(ticker)
            if px is None:
                continue
            pos["current_price"] = px
            avg = float(pos["avg_cost"])
            if avg <= 0:
                continue
            pct = (px / avg - 1.0) * 100.0
            sh = float(pos["shares"])
            hit_sl = pct <= -sl
            hit_tp = pct >= tp and not (trend_hold and float(pos.get("trend_day") or 0))
            if hit_tp or hit_sl:
                proceeds = sh * px - fee
                pnl = proceeds - sh * avg
                pf["cash"] = float(pf["cash"]) + proceeds
                locked = lock_profit(pf, pnl, cfg) if hit_tp else 0.0
                reason = f"TP +{pct:.2f}%" if hit_tp else f"SL {pct:.2f}%"
                pf["trades"].append(
                    {
                        "date": status["updated_at"],
                        "ticker": ticker,
                        "action": "sell",
                        "shares": sh,
                        "price": px,
                        "fee": fee,
                        "reason": reason,
                        "locked_profit": round(locked, 2),
                    }
                )
                actions.append(f"SELL {ticker} {reason}")
                del pf["positions"][ticker]
        status["headline"] = f"Manage bias {bias_pct:+.2f}% · " + (
            "; ".join(actions) if actions else ("Trendtag halten" if trend_hold else "halten")
        )

    elif do_signal:
        if pf.get("session_date") == today and pf.get("positions"):
            status["headline"] = f"Schon Session {today} · Bias {bias_pct:+.2f}%"
        else:
            reasons_block = []
            # hard block only in hard mode
            if (
                cfg.get("market_filter_sma200", True)
                and filter_mode == "hard"
                and not above_sma
            ):
                reasons_block.append("SPY unter SMA200 (hard)")
            if bias_pct < long_th:
                tag = "über SMA" if above_sma else "unter SMA→höhere Schwelle"
                reasons_block.append(f"Bias {bias_pct:+.2f}% < +{long_th}% ({tag})")

            if reasons_block:
                status["headline"] = "Cash · " + " · ".join(reasons_block)
                actions.append("CASH")
            else:
                is_trend = (gap_pct is not None and abs(gap_pct) >= strong_gap) or bias_pct >= strong_gap
                nr7_note = " NR7" if nr7 and cfg.get("prefer_nr7") else ""
                cash = float(pf.get("cash") or 0)
                budget = cash * deploy
                per = budget / max(min(max_pos, len(universe)), 1)
                opened = 0
                for ticker in universe:
                    if opened >= max_pos:
                        break
                    if ticker in pf.get("positions", {}):
                        continue
                    px = eur_price(ticker)
                    if px is None or px <= 0 or per < px + fee:
                        continue
                    shares = math.floor(per / px)
                    if shares < 1:
                        continue
                    cost = shares * px + fee
                    if cost > cash:
                        continue
                    pf["cash"] = cash - cost
                    cash = pf["cash"]
                    pf.setdefault("positions", {})[ticker] = {
                        "ticker": ticker,
                        "shares": float(shares),
                        "avg_cost": px,
                        "current_price": px,
                        "opened_at": status["updated_at"],
                        "session_date": today,
                        "trend_day": 1 if is_trend else 0,
                    }
                    pf["trades"].append(
                        {
                            "date": status["updated_at"],
                            "ticker": ticker,
                            "action": "buy",
                            "shares": shares,
                            "price": px,
                            "fee": fee,
                            "reason": (
                                f"Long {bias_pct:+.2f}% th={long_th}"
                                f"{' Trendtag' if is_trend else ''}"
                                f"{nr7_note} | {bias_details}"
                            ),
                            "locked_profit": 0.0,
                        }
                    )
                    actions.append(f"BUY {shares}×{ticker} @ {px:.2f}€")
                    opened += 1
                pf["session_date"] = today if opened else pf.get("session_date")
                status["headline"] = (
                    f"Long {bias_pct:+.2f}% th={long_th}"
                    f"{' Trendtag' if is_trend else ''}{nr7_note} · "
                    + ("; ".join(actions) if actions else "kein Kauf")
                )
    else:
        status["headline"] = (
            f"Außerhalb Fenster · Bias {bias_pct:+.2f}% · th={long_th} · "
            f"SMA={'OK' if above_sma else 'unter'} · Pos {list((pf.get('positions') or {}).keys())}"
        )

    status["actions"] = actions
    status["cash"] = round(float(pf.get("cash") or 0), 2)
    status["external_profit"] = round(float(pf.get("external_profit") or 0), 2)
    status["positions"] = list((pf.get("positions") or {}).keys())

    save_json(PORTFOLIO, pf)
    save_json(STATUS, status)
    print(status["headline"])
    return status


if __name__ == "__main__":
    import sys

    m = sys.argv[1] if len(sys.argv) > 1 else "auto"
    run(m)
