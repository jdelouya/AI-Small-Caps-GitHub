---
name: market-data-sources
description: Choix et usage des sources de données de marché (budget 10 EUR/mois, niveaux journalier/minute/tick). À utiliser pour choisir un fournisseur, concevoir l'ingestion ou dimensionner le stockage.
---
# Sources de données

## Besoin exprimé vs budget
John veut : temps réel, tick par tick, 25 ans d'historique, 10 EUR/mois. **Ce n'est pas réalisable ensemble.** Procéder par niveaux :
1. **Journalier, ~25 ans** : filtrage de l'univers (gratuit ou peu cher).
2. **Minutes, quelques années**, ou flux MT5 de Libertex (cohérent avec l'exécution) : développement du backtest intraday.
3. **Ticks** : seulement si une stratégie a déjà montré quelque chose.

## Faits relevés (à reconfirmer sur les pages officielles avant décision)
- Alpaca : plan gratuit en temps réel limité à la bourse IEX ; plan à 99 USD/mois pour toutes les bourses US ; historique depuis 2016.
- Polygon (devenu Massive) : gratuit limité à des données de fin de journée ; ticks sur les plans supérieurs ; les tarifs cités par les sources divergent.
- MT5 : la profondeur d'historique dépend du courtier ; un guide indique ~8 ans de barres horaires chez un autre courtier.

## Règles
- Toute donnée a une source, une licence d'usage et une date de téléchargement enregistrées.
- Stockage Parquet partitionné ; estimer le volume (ticks sur de nombreux titres peuvent dépasser 1 To) avant tout téléchargement massif.
- Respecter les limites de débit ; reprise après erreur ; aucune clé dans le code.
