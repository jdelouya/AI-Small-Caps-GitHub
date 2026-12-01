---
name: backtest-hygiene
description: Checklist anti-biais et squelette de backtest pour stratégies actions. À utiliser pour écrire, modifier ou relire un backtest, un moteur de simulation ou des métriques de performance.
---
# Backtest hygiene

## Biais à exclure systématiquement
- **Look-ahead** : décaler les signaux (signal à t, exécution à t+1 minimum). Aucune donnée future dans les features.
- **Survivorship** : univers incluant les titres radiés/suspendus.
- **Données non ajustées** : utiliser des prix ajustés des splits/dividendes, ou ajuster explicitement.
- **Horodatage** : tout en UTC, vérifier sessions et jours fériés.
- **Sur-ajustement** : limiter les paramètres, validation hors échantillon, walk-forward.

## Coûts obligatoires
Pour des CFD : spread + commission éventuelle + financement des positions gardées. Tester sur un flux de prix aussi proche que possible de celui de l'exécution (flux MT5 du courtier).
Frais du broker + demi-spread + slippage dépendant de la liquidité. Refuser une exécution au prix mid ou à la clôture sans justification. Tester la sensibilité : la stratégie survit-elle à des coûts x2 ?

## Squelette
1. Charger l'univers (point-in-time) -> 2. features -> 3. signaux décalés -> 4. positions plafonnées par la liquidité -> 5. P&L net de coûts -> 6. métriques.

## Métriques minimales
Rendement net, drawdown max, nombre de trades, taux de réussite, profit factor, turnover, sensibilité aux coûts, résultats in-sample vs out-of-sample.

## Interdits
Affirmer qu'une stratégie sera rentable ; optimiser sur toute la période ; ignorer les trades non exécutables.
