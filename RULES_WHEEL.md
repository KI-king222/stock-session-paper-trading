# Version 5 – Wheel-light (Paper)

## Idee
Klassischer **Wheel**-Zyklus als **Lohn-Maschine**:
1. **Cash-Secured Put** verkaufen (Prämie kassieren)
2. Bei Assignment: Aktien halten
3. **Covered Call** verkaufen (weitere Prämie)
4. Bei Call-away: zurück zu Schritt 1

Kein echtes Options-API – Prämie wird aus **20-Tage-Volatilität** geschätzt (Paper).

## Parameter (Standard)
| | |
|--|--|
| Universe | SPY, QQQ |
| Put ~4 % OTM | Call ~3 % OTM |
| Laufzeit | ~30 Tage |
| Kapital / Wheel | 45 % |
| Lohn | 50 % jeder **Nettoprämie** → external_profit |
| Monat | optional Rest-Lohn-Buchung markieren |

## Risiko
Paper-Näherung. Echte Optionen haben Bid/Ask, Assignment-Timing, Margin. Nur Lern-/Vergleichszweck.
