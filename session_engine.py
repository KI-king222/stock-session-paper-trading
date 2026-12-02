"""Version 4 – US Session-Bias Engine (eine Dose pro Tag)."""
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
    """kind: signal | force_close – grobe CET-Uhrzeit-Prüfung."""
    n = now_berlin()
    hhmm = n.strftime("%H:%M")
    if kind == "signal":
        w = cfg.get("signal_window_cet") or {}
        return w.get("start", "15:10") <= hhmm <= w.get("end", "15:25")
    if kind == "force_close":
        return hhmm >= (cfg.get("force_close_cet") or "21:55")
    return False


def futures_bias_pct(tickers: List[str]) -> Tuple[float, Dict[str, float]]:
    """
    Mittlere %-Veränderung der Futures vs. Vortag-Close.
    Positiv = Long-Bias, negativ = eher Cash.
    """
    details: Dict[str, float] = {}
    vals: List[float] = []
    for t in tickers:
        try:
            h = yf.Ticker(t).history(period="5d", interval="1d", auto_adjust=True)
            if h is None or len(h) < 2:
                # Intraday-Fallback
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


def eur_price(ticker: str) -> Optional[float]:
    """US-ETF/Aktie → EUR (über EURUSD)."""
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


def run(mode: str = "auto") -> dict:
    """
    mode:
      signal – Einstieg wenn Fenster + Bias long
      manage – TP/SL auf offenen Positionen
      close  – Force-Close Session
      auto   – je nach Uhrzeit das Richtige
    """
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
    }

    n = now_berlin()
    today = n.strftime("%Y-%m-%d")
    long_th = float(cfg.get("long_threshold_pct", 0.15))
    futures = list(cfg.get("futures") or ["ES=F", "NQ=F"])
    universe = list(cfg.get("universe") or ["SPY", "QQQ"])
    fee = float(cfg.get("fee_per_trade", 1))
    tp = float(cfg.get("take_profit_pct", 1.2))
    sl = float(cfg.get("stop_loss_pct", 1.0))
    deploy = float(cfg.get("cash_deploy_pct", 0.40))
    max_pos = int(cfg.get("max_positions", 2))

    do_signal = mode == "signal" or (mode == "auto" and in_window(cfg, "signal"))
    do_close = mode == "close" or (mode == "auto" and in_window(cfg, "force_close"))
    do_manage = mode in ("manage", "auto") and not do_signal

    bias_pct, bias_details = futures_bias_pct(futures)
    status["bias_pct"] = round(bias_pct, 4)
    status["bias_details"] = bias_details
    pf["last_bias"] = {"pct": round(bias_pct, 4), "details": bias_details, "at": status["updated_at"]}

    actions: List[str] = []

    # --- Force close / Session-Ende ---
    if do_close and pf.get("positions"):
        for ticker in list(pf["positions"].keys()):
            pos = pf["positions"][ticker]
            px = eur_price(ticker) or float(pos.get("avg_cost") or 0)
            sh = float(pos["shares"])
            avg = float(pos["avg_cost"])
            proceeds = sh * px - fee
            cost = sh * avg
            pnl = proceeds - cost
            pf["cash"] = float(pf["cash"]) + proceeds
            locked = max(0.0, pnl) if cfg.get("lohn_on_take_profit") else 0.0
            # Session-Close: nur echten Gewinn als Lohn wenn positiv
            if pnl > 0:
                pf["external_profit"] = float(pf.get("external_profit") or 0) + pnl
                # Einstand bleibt im Cash (proceeds enthält alles); Lohn separat
                # Korrektur: proceeds = voller Verkaufserlös → Cash hat Einstand+Gewinn.
                # Lohn = Gewinn raus aus investierbarem Kreislauf:
                pf["cash"] -= pnl
                locked = pnl
            pf["trades"].append(
                {
                    "date": status["updated_at"],
                    "ticker": ticker,
                    "action": "sell",
                    "shares": sh,
                    "price": px,
                    "fee": fee,
                    "reason": f"Session-Ende Force-Close · P&L {pnl:+.2f} €",
                    "locked_profit": round(locked, 2),
                }
            )
            actions.append(f"CLOSE {ticker} @ {px:.2f} € P&L {pnl:+.2f}")
            del pf["positions"][ticker]
        pf["session_date"] = None
        status["headline"] = "Session geschlossen · " + "; ".join(actions) if actions else "Keine Positionen"

    # --- Manage TP/SL ---
    elif do_manage and pf.get("positions"):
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
            hit_tp = pct >= tp
            hit_sl = pct <= -sl
            if hit_tp or hit_sl:
                proceeds = sh * px - fee
                cost = sh * avg
                pnl = proceeds - cost
                pf["cash"] = float(pf["cash"]) + proceeds
                locked = 0.0
                reason = f"Take-Profit +{pct:.2f}%" if hit_tp else f"Stop −{abs(pct):.2f}%"
                if hit_tp and pnl > 0 and cfg.get("lohn_on_take_profit"):
                    pf["cash"] -= pnl
                    pf["external_profit"] = float(pf.get("external_profit") or 0) + pnl
                    locked = pnl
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
        status["headline"] = (
            f"Manage Bias {bias_pct:+.2f}% · " + ("; ".join(actions) if actions else "halten")
        )

    # --- Signal + Einstieg ---
    elif do_signal:
        # schon heute positioniert?
        if pf.get("session_date") == today and pf.get("positions"):
            status["headline"] = f"Bereits Session {today} aktiv · Bias {bias_pct:+.2f}%"
        elif bias_pct >= long_th:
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
                }
                pf["trades"].append(
                    {
                        "date": status["updated_at"],
                        "ticker": ticker,
                        "action": "buy",
                        "shares": shares,
                        "price": px,
                        "fee": fee,
                        "reason": f"Session-Long Bias {bias_pct:+.2f}% ({bias_details})",
                        "locked_profit": 0.0,
                    }
                )
                actions.append(f"BUY {shares}× {ticker} @ {px:.2f} €")
                opened += 1
            pf["session_date"] = today if opened else pf.get("session_date")
            status["headline"] = (
                f"Long-Signal {bias_pct:+.2f}% · " + ("; ".join(actions) if actions else "kein Kauf möglich")
            )
        else:
            status["headline"] = (
                f"Kein Long · Bias {bias_pct:+.2f}% (Schwelle +{long_th}%) · Cash"
            )
            actions.append("CASH")
    else:
        status["headline"] = (
            f"Außerhalb Fenster · Bias {bias_pct:+.2f}% · "
            f"Positionen: {list((pf.get('positions') or {}).keys())}"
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
