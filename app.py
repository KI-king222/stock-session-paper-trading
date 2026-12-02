"""Version 4 – Session-Bias Dashboard (schlank)."""
from __future__ import annotations

import json
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state"
CFG = ROOT / "config.json"

st.set_page_config(page_title="Session Bias V4", page_icon="⚡", layout="wide")
st.markdown(
    """
<style>
    .block-container { padding-top: 1.2rem; padding-bottom: 1rem; }
</style>
""",
    unsafe_allow_html=True,
)


def load(path: Path):
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


cfg = load(CFG) or {}
pf = load(STATE / "portfolio_state.json") or {}
status = load(STATE / "last_run_status.json") or {}

st.title("⚡ Session Bias – Version 4")
st.caption(
    "US · eine Dose pro Tag · Signal 15:10–15:25 CET · Close ~21:55 · "
    f"Config: {cfg.get('version', '–')}"
)

cash = float(pf.get("cash") or 0)
ext_p = float(pf.get("external_profit") or 0)
start = float(pf.get("starting_cash") or cfg.get("starting_cash") or 10_000)
positions = pf.get("positions") or {}
trades = pf.get("trades") or []
bias = pf.get("last_bias") or status.get("bias_pct")
if isinstance(bias, dict):
    bias_pct = bias.get("pct")
    bias_details = bias.get("details") or {}
    bias_at = bias.get("at") or "–"
else:
    bias_pct = status.get("bias_pct")
    bias_details = status.get("bias_details") or {}
    bias_at = status.get("updated_at") or "–"

pos_mv = 0.0
for p in positions.values():
    sh = float(p.get("shares") or 0)
    px = float(p.get("current_price") or p.get("avg_cost") or 0)
    pos_mv += sh * px

laufend = cash + pos_mv
gesamt = laufend + ext_p

c1, c2, c3, c4 = st.columns(4)
c1.metric("Gesamtvermögen", f"{gesamt:,.2f} €", f"{gesamt - start:+.2f} €")
c2.metric("Laufendes Depot", f"{laufend:,.2f} €")
c3.metric("Cash", f"{cash:,.2f} €")
c4.metric("Lohn (gesperrt)", f"{ext_p:,.2f} €")

st.divider()

# Bias-Box
st.subheader("Futures-Bias")
th = float(cfg.get("long_threshold_pct") or 0.15)
if bias_pct is None:
    st.info("Noch kein Signal gelaufen. Wochentags ~15:15 CET oder Actions → Run workflow.")
else:
    bp = float(bias_pct)
    if bp >= th:
        st.success(f"**Long-Signal** · Bias **{bp:+.2f} %** (Schwelle +{th} %)")
    elif bp <= -th:
        st.warning(f"**Cash / kein Long** · Bias **{bp:+.2f} %** (unter −{th} %)")
    else:
        st.info(f"**Flat** · Bias **{bp:+.2f} %** (Band ±{th} %)")
    if bias_details:
        st.caption(" · ".join(f"{k}: {v:+.2f}%" for k, v in bias_details.items()))
    st.caption(f"Stand Bias: {str(bias_at)[:19]}")

st.caption(
    f"Fenster Signal: {cfg.get('signal_window_cet', {}).get('start', '15:10')}–"
    f"{cfg.get('signal_window_cet', {}).get('end', '15:25')} CET · "
    f"Force-Close: {cfg.get('force_close_cet', '21:55')} CET · Universe: "
    f"{', '.join(cfg.get('universe') or [])}"
)

st.divider()
st.subheader("Offene Dose (heute)")
if positions:
    rows = []
    for t, p in positions.items():
        sh = float(p.get("shares") or 0)
        avg = float(p.get("avg_cost") or 0)
        px = float(p.get("current_price") or avg)
        pnl = sh * (px - avg)
        pct = (px / avg - 1) * 100 if avg else 0
        rows.append(
            {
                "Ticker": t,
                "Stück": sh,
                "Einstand €": round(avg, 2),
                "Kurs €": round(px, 2),
                "P&L €": round(pnl, 2),
                "P&L %": round(pct, 2),
                "Session": p.get("session_date") or pf.get("session_date") or "–",
            }
        )
    st.dataframe(rows, use_container_width=True, hide_index=True)
else:
    st.write("Keine offene Position – Cash oder noch kein Long-Tag.")

st.divider()
st.subheader("Letzter Lauf")
if status:
    st.write(status.get("headline") or "–")
    st.caption(f"Mode: {status.get('mode', '–')} · {str(status.get('updated_at', ''))[:19]}")
else:
    st.caption("Noch kein last_run_status.json – Engine noch nicht gelaufen.")

st.divider()
st.subheader("Trades")
if trades:
    st.dataframe(
        [
            {
                "Datum": str(t.get("date", ""))[:19],
                "Aktion": str(t.get("action", "")).upper(),
                "Ticker": t.get("ticker"),
                "Stück": t.get("shares"),
                "Kurs €": t.get("price"),
                "Grund": t.get("reason"),
                "Lohn": t.get("locked_profit"),
            }
            for t in trades[-30:]
        ],
        use_container_width=True,
        hide_index=True,
    )
else:
    st.write("Noch keine Trades.")

st.caption("Paper-Trading · keine Anlageberatung · Repo: stock-session-paper-trading")
