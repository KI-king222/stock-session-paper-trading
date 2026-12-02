# Version 4 – US Session-Bias (eine Dose)

## Idee
Kurz **vor dem US-Open** (ca. 15:30 CET) prüfen, ob Index-Futures im **Plus** oder **Minus** stehen.
Daraus folgt die Richtung **nur für denselben Handelstag** – eine „Dose“, die am Session-Ende abläuft.

## Zeitfenster (CET)
| Wann | Was |
|------|-----|
| **15:10 – 15:25** | Signal holen (nicht zu früh) |
| **~15:30** | US-Open – Einstieg nur wenn Signal klar |
| **Session** | Position halten |
| **~21:55 – 22:00** oder TP/SL | **Alles schließen** (Dose endet) |

Kein Übernacht-Halten. Kein Mehr-Tage-Trade.

## Signal (Futures, stabiler als Website-Scraping)
- **ES=F** (S&P 500 Futures) und **NQ=F** (Nasdaq Futures)
- Veränderung vs. letzter Settlement / Vortag-Close in %
- **Long-Bias**, wenn Mittelwert ≥ **+0,15 %**
- **Cash** (kein neuer Trade), wenn Mittelwert ≤ **−0,15 %** oder dazwischen (Flat)

> Short in V4.0 bewusst **nicht** – erst Long/Cash, damit Lohn-Logik einfach bleibt. Short kann später dazu.

investing.com / Pre-Market-Seiten sind zum manuellen Gegenprüfen ok; der Bot nutzt **yfinance Futures**, damit Automation nicht an HTML hängt.

## Universe (US, liquide)
Standard: **SPY**, **QQQ** (Markt-Proxies). Optional erweiterbar um Mega-Caps.

## Positionsregeln
- Startkapital: **10 000 €** (Paper)
- Pro Signal-Tag: max. **~40 % Cash** in 1–2 Namen (gleichgewichtet)
- **Take-Profit:** +**1,2 %** → voller Verkauf, Netto-Gewinn → **Lohn** (external_profit, nicht reinvestiert)
- **Stop / Session-Ende:** −**1,0 %** oder Zwangsverkauf vor US-Close
- Gebühr: 1 € pro Trade (wie die anderen Versionen)

## Lohn
Wie V1–V3: bei Take-Profit geht der **Gewinn** in gesperrten Lohn, **Einstand** zurück ins Cash für die nächste Dose.

## Was V4 nicht macht
- Keine Finanzbericht-Analyse
- Kein Tiefkauf über Wochen
- Kein Halten über Nacht
- Kein DE/EU-Open (nur US, weil Timing für dich passt)
