"""V5 Wheel-light – Paper CSP/CC Zyklus mit geschätzter Prämie + Lohn."""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import yfinance as yf

ROOT = Path(__file__).resolve().parent
CFG = ROOT / "wheel_config.json"
STATE = ROOT / "state" / "wheel_state.json"
STATUS = ROOT / "state" / "wheel_status.json"


def load(path: Path, default=None):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def save(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def now_iso() -> str:
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("Europe/Berlin")).isoformat(timespec="seconds")
    except Exception:
        return datetime.now().isoformat(timespec="seconds")


def eur_usd() -> float:
    try:
        h = yf.Ticker("EURUSD=X").history(period="5d")
        q = float(h["Close"].dropna().iloc[-1])
        return 1.0 / q if q > 0 else 0.92
    except Exception:
        return 0.92


def spot_usd(ticker: str) -> Optional[float]:
    try:
        t = yf.Ticker(ticker)
        h = t.history(period="5d", interval="1d", auto_adjust=True)
        if h is None or h.empty:
            return None
        return float(h["Close"].dropna().iloc[-1])
    except Exception as e:
        print(f"spot {ticker}: {e}")
        return None


def hv20(ticker: str) -> float:
    try:
        h = yf.Ticker(ticker).history(period="3mo", interval="1d", auto_adjust=True)
        if h is None or len(h) < 25:
            return 0.18
        rets = h["Close"].pct_change().dropna().tail(20)
        return float(rets.std() * math.sqrt(252))
    except Exception:
        return 0.18


def estimate_premium_usd(spot: float, strike: float, hv: float, dte: int, cfg: dict) -> float:
    """Grobe Prämie in USD pro Aktie (nicht pro Kontrakt)."""
    mult = float(cfg.get("premium_hv_mult", 0.22))
    t = max(dte, 1) / 365.0
    raw = spot * hv * mult * math.sqrt(t)
    # OTM-Abschlag
    otm = abs(spot - strike) / spot
    raw *= max(0.35, 1.0 - otm * 4.0)
    lo = float(cfg.get("min_premium_pct", 0.008)) * spot
    hi = float(cfg.get("max_premium_pct", 0.035)) * spot
    return max(lo, min(hi, raw))


def default_state(cfg: dict) -> dict:
    return {
        "starting_cash": float(cfg.get("starting_cash", 10000)),
        "cash": float(cfg.get("starting_cash", 10000)),
        "external_profit": 0.0,
        "reserved": 0.0,
        "wheels": {},
        "trades": [],
        "last_run": None,
        "last_lohn_month": None,
    }


def lock_lohn(st: dict, amount_eur: float, frac: float) -> float:
    if amount_eur <= 0:
        return 0.0
    locked = amount_eur * max(0.0, min(1.0, frac))
    st["cash"] = float(st["cash"]) - locked
    st["external_profit"] = float(st.get("external_profit") or 0) + locked
    return locked


def run(mode: str = "auto") -> dict:
    cfg = load(CFG, {}) or {}
    st = load(STATE) or default_state(cfg)
    fx = eur_usd()
    fee = float(cfg.get("fee_per_contract", 1.0))
    dte = int(cfg.get("dte_days", 30))
    put_otm = float(cfg.get("put_otm_pct", 0.04))
    call_otm = float(cfg.get("call_otm_pct", 0.03))
    cap_pct = float(cfg.get("capital_per_wheel_pct", 0.45))
    lohn_frac = float(cfg.get("lohn_fraction_of_premium", 0.50))
    universe = list(cfg.get("universe") or ["SPY", "QQQ"])
    max_w = int(cfg.get("max_wheels", 2))
    actions: List[str] = []
    now = now_iso()
    today = now[:10]

    # --- 1) offene Wheels prüfen (Expiry / Assignment / Call-away) ---
    for ticker in list(st.get("wheels") or {}).keys():
        w = st["wheels"][ticker]
        phase = w.get("phase")
        expiry = w.get("expiry")
        if not expiry or today < expiry:
            continue
        spot_u = spot_usd(ticker)
        if spot_u is None:
            continue
        strike = float(w["strike"])
        shares = int(w.get("shares") or 100)

        if phase == "csp":
            # Put expired
            if spot_u >= strike:
                # verfällt wertlos – Reserve frei
                reserved = float(w.get("reserved_eur") or 0)
                st["cash"] = float(st["cash"]) + reserved
                st["reserved"] = max(0.0, float(st.get("reserved") or 0) - reserved)
                actions.append(f"{ticker} CSP expired OTM · Reserve frei")
                st["trades"].append(
                    {
                        "date": now,
                        "ticker": ticker,
                        "action": "csp_expire",
                        "detail": f"spot {spot_u:.2f} >= strike {strike:.2f}",
                    }
                )
                del st["wheels"][ticker]
            else:
                # Assignment: Aktien zum Strike (USD→EUR)
                cost_eur = shares * strike * fx
                reserved = float(w.get("reserved_eur") or 0)
                # Reserve deckt Kauf; Differenz anpassen
                st["reserved"] = max(0.0, float(st.get("reserved") or 0) - reserved)
                extra = cost_eur - reserved
                if extra > 0:
                    st["cash"] = float(st["cash"]) - extra
                else:
                    st["cash"] = float(st["cash"]) + (-extra)
                avg = cost_eur / shares
                w["phase"] = "shares"
                w["shares"] = shares
                w["avg_cost_eur"] = round(avg, 4)
                w["strike"] = None
                w["expiry"] = None
                w["reserved_eur"] = 0.0
                actions.append(f"{ticker} ASSIGNED {shares} @ {strike:.2f}$ → avg {avg:.2f}€")
                st["trades"].append(
                    {
                        "date": now,
                        "ticker": ticker,
                        "action": "assign",
                        "shares": shares,
                        "strike_usd": strike,
                        "avg_eur": round(avg, 4),
                    }
                )

        elif phase == "cc":
            if spot_u <= strike:
                # Call OTM – behalte Shares, Zyklus neu CC möglich
                w["phase"] = "shares"
                w["strike"] = None
                w["expiry"] = None
                actions.append(f"{ticker} CC expired OTM · Shares behalten")
                st["trades"].append({"date": now, "ticker": ticker, "action": "cc_expire"})
            else:
                # Called away
                proceeds = shares * strike * fx - fee
                avg = float(w.get("avg_cost_eur") or 0)
                pnl = proceeds - shares * avg
                st["cash"] = float(st["cash"]) + proceeds
                locked = 0.0
                if pnl > 0:
                    locked = lock_lohn(st, pnl, lohn_frac)
                actions.append(f"{ticker} CALLED AWAY @ {strike:.2f}$ · P&L {pnl:+.0f}€")
                st["trades"].append(
                    {
                        "date": now,
                        "ticker": ticker,
                        "action": "called_away",
                        "pnl_eur": round(pnl, 2),
                        "locked": round(locked, 2),
                    }
                )
                del st["wheels"][ticker]

    # --- 2) Covered Calls auf Shares ---
    for ticker, w in list(st.get("wheels") or {}).items():
        if w.get("phase") != "shares":
            continue
        spot_u = spot_usd(ticker)
        if spot_u is None:
            continue
        hv = hv20(ticker)
        strike = round(spot_u * (1.0 + call_otm), 2)
        prem_u = estimate_premium_usd(spot_u, strike, hv, dte, cfg)
        shares = int(w.get("shares") or 100)
        prem_eur = prem_u * shares * fx - fee
        if prem_eur <= 0:
            continue
        st["cash"] = float(st["cash"]) + prem_eur
        locked = lock_lohn(st, prem_eur, lohn_frac)
        exp = (datetime.strptime(today, "%Y-%m-%d") + timedelta(days=dte)).strftime("%Y-%m-%d")
        w["phase"] = "cc"
        w["strike"] = strike
        w["expiry"] = exp
        w["last_premium_eur"] = round(prem_eur, 2)
        actions.append(f"SELL CC {ticker} strike {strike}$ prem ~{prem_eur:.0f}€")
        st["trades"].append(
            {
                "date": now,
                "ticker": ticker,
                "action": "sell_cc",
                "strike_usd": strike,
                "premium_eur": round(prem_eur, 2),
                "locked": round(locked, 2),
                "expiry": exp,
            }
        )

    # --- 3) Neue CSPs wenn Slots frei ---
    open_n = len(st.get("wheels") or {})
    for ticker in universe:
        if open_n >= max_w:
            break
        if ticker in (st.get("wheels") or {}):
            continue
        spot_u = spot_usd(ticker)
        if spot_u is None:
            continue
        shares = 100  # 1 Kontrakt
        strike = round(spot_u * (1.0 - put_otm), 2)
        collateral_eur = shares * strike * fx
        budget = float(st["cash"]) * cap_pct
        if collateral_eur > budget or collateral_eur > float(st["cash"]):
            # ggf. kleinere Stückzahl (Mini nicht – skip)
            continue
        hv = hv20(ticker)
        prem_u = estimate_premium_usd(spot_u, strike, hv, dte, cfg)
        prem_eur = prem_u * shares * fx - fee
        if prem_eur <= 0:
            continue
        # Reserve Collateral, Prämie sofort
        st["cash"] = float(st["cash"]) - collateral_eur + prem_eur
        st["reserved"] = float(st.get("reserved") or 0) + collateral_eur
        locked = lock_lohn(st, prem_eur, lohn_frac)
        exp = (datetime.strptime(today, "%Y-%m-%d") + timedelta(days=dte)).strftime("%Y-%m-%d")
        st.setdefault("wheels", {})[ticker] = {
            "phase": "csp",
            "shares": shares,
            "strike": strike,
            "expiry": exp,
            "reserved_eur": round(collateral_eur, 2),
            "opened": today,
            "last_premium_eur": round(prem_eur, 2),
        }
        open_n += 1
        actions.append(f"SELL CSP {ticker} strike {strike}$ prem ~{prem_eur:.0f}€")
        st["trades"].append(
            {
                "date": now,
                "ticker": ticker,
                "action": "sell_csp",
                "strike_usd": strike,
                "premium_eur": round(prem_eur, 2),
                "locked": round(locked, 2),
                "collateral_eur": round(collateral_eur, 2),
                "expiry": exp,
            }
        )

    st["last_run"] = now
    headline = "; ".join(actions) if actions else "Keine neuen Wheel-Aktionen"
    status = {
        "updated_at": now,
        "ok": True,
        "mode": mode,
        "headline": headline,
        "actions": actions,
        "cash": round(float(st["cash"]), 2),
        "reserved": round(float(st.get("reserved") or 0), 2),
        "external_profit": round(float(st.get("external_profit") or 0), 2),
        "wheels": {k: v.get("phase") for k, v in (st.get("wheels") or {}).items()},
        "fx_eur_per_usd": round(fx, 4),
    }
    save(STATE, st)
    save(STATUS, status)
    print(headline)
    return status


if __name__ == "__main__":
    import sys

    run(sys.argv[1] if len(sys.argv) > 1 else "auto")
