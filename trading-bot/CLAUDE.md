# Trading bot small caps US (Libertex / MetaTrader 5)

## Objectif
Outils Python de recherche, backtest, puis exécution automatisée à limites strictes sur des
small caps américaines, horizon intraday. Objectif réaliste des premiers mois : **valider le
système**, pas gagner de l'argent (à 10 EUR/jour, 1 % de gain = 0,10 EUR).

## Décisions actées (John)
- Courtier de départ : **Libertex, compte démo MT5** (fonds virtuels). Instruments = **CFD**.
  Le paquet Python `MetaTrader5` n'existe que pour Windows (voir « Environnement de John ») : l'exécution
  passera par un environnement Windows (VM ou serveur) ou un pont, à décider.
- Marché : États-Unis. **Long seulement, sans levier**, ordres **à cours limité**, 5 trades/jour max,
  tout fermé avant la clôture (pas de nuit).
- Mise réelle : 10 EUR/jour, uniquement si les résultats en démo sont concluants.
- Limites : perte max 5 EUR/jour ; 20 EUR (période semaine/mois à confirmer) ; pause après 3 pertes
  consécutives ; en cas de doute, le système s'arrête (fail-closed).
- Passage démo -> réel (proposition) : >= 4 semaines et >= 100 trades, aucune violation de limite,
  résultat positif après coûts réels, positions réconciliées.
- Sorties : alertes par mail, tableau de bord web, rapport quotidien, export des trades pour les impôts.

## À VÉRIFIER avant de coder la partie courtier (ne rien supposer)
1. Des small caps US sont-elles disponibles en CFD sur le MT5 démo de Libertex ?
2. Trade minimum (un comparateur cite 20 EUR) vs mise de 10 EUR.
3. Coûts réels (spread, commission, financement) mesurés sur le démo.
4. Horaires de cotation des CFD US ; historique MT5 disponible (profondeur, granularité).
5. Stop-loss conservé côté serveur du courtier en cas de coupure.
6. Tarifs et limites officiels des fournisseurs de données (voir skill `market-data-sources`).

## Environnement de John (corrigé : macOS 12.7.6, pas Windows)
- Python tourne sur Mac ; données, backtest, alertes, tableau de bord et rapports sont du Python pur, développés sur le Mac.
- Le paquet `MetaTrader5` est publié pour Windows (x86-64) uniquement ; l'application MT5 pour Mac fonctionne via Wine, sans Python intégré.
  La couche `execution/` (`Mt5Broker`) est donc isolée derrière l'interface `Broker` et pourra tourner ailleurs (Windows VM/VPS) ou via un pont. Décision en attente.
- Claude Code exige macOS 13+ selon la documentation : macOS 12.7.6 est trop ancien. Voir `04-decisions` pour les options.
- Inventaire des instruments (jalon 1) : peut se faire à la main dans l'application MT5 pour Mac.

## Phase actuelle
Jalon 1 : données + backtest + inventaire des instruments MT5 (lecture seule).
**Aucun code d'envoi d'ordres tant que le jalon 1 n'est pas validé.**

## Commandes
- Installer : `uv sync` · Tests : `uv run pytest` · Lint : `uv run ruff check .` · Types : `uv run mypy src`

## Structure
`src/trading/` : `data/`, `strategies/`, `risk/`, `execution/`, `backtest/`, `alerts/` (mail),
`dashboard/` (page web), `reports/` (rapport quotidien, export fiscal)

## Règles non négociables
1. Tout ordre passe par `RiskManager` (limites du `.env`, vérifiées AVANT chaque ordre) + kill switch.
2. Progression : backtest -> démo -> réel minimal. `TRADING_MODE=live` jamais par défaut, confirmation explicite.
3. Ordres idempotents (identifiant client unique), gestion des rejets, exécutions partielles, déconnexions.
4. Chaque position porte un stop-loss. Logs UTC de toute décision/ordre/erreur.
5. Secrets uniquement en variables d'environnement ; ne jamais lire ni écrire `.env`.
6. N'invente jamais une fonction ou un endpoint : si incertain, le dire et citer ce qu'il faut vérifier.
7. Ne présente jamais un résultat de démo comme une preuve de rentabilité réelle (Libertex indique
   lui-même que 79 % des comptes particuliers perdent de l'argent en CFD).
8. Appuie chaque affirmation factuelle sur une source documentée ; sinon la marquer « non vérifié ».

## Style
- Réponses en français ; code, identifiants, commentaires en anglais.
- Code complet prêt à lancer + explications courtes. Typage strict, tests pytest (risque d'abord).
- Expliquer chaque terme technique à sa première apparition (voir glossaire du Projet).
- Après une correction de John, proposer une règle à ajouter ici.

## Subagents
`data-engineer`, `backtest-reviewer` (lecture seule), `risk-reviewer` (lecture seule).
Claude n'est pas conseiller financier ; John reste seul responsable de ses décisions.
