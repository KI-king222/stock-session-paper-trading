# Stock Session Paper Trading (Version 4)

**US Session-Bias** – **eine Dose pro Tag**.

| Zeit (CET) | Aktion |
|------------|--------|
| **15:10 – 15:25** | Futures-Signal (ES + NQ) |
| **Plus ≥ +0,15 %** | Long SPY/QQQ |
| **Minus / Flat** | Cash |
| **+1,2 % TP** | Verkauf → **Lohn** |
| **−1,0 % SL** oder **~21:55** | Session zu |

Kein Übernacht-Halten. Nur USA (Open ~15:30 CET).

## Warum Futures statt investing.com im Bot?
investing.com ist gut zum **Hinschauen**. Automation nutzt **ES=F / NQ=F** (yfinance) – stabiler als HTML.

## Dateien
- `RULES.md` – Regeln
- `config.json` – Schwellen, Universe, Zeiten
- `session_engine.py` – Signal / Manage / Close
- `state/` – Portfolio + Status

## Lokal testen
```bash
pip install yfinance
python session_engine.py signal   # Einstieg-Fenster simulieren
python session_engine.py manage
python session_engine.py close
```

## Cron-Idee (Wochentags)
- **15:15 CET** → `python session_engine.py signal`
- **stündlich 16–21** → `manage`
- **21:55 CET** → `close`

Paper only. Keine Anlageberatung.
