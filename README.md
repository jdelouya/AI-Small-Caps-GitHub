# trading-bot (squelette, version Libertex / MT5, développement sous macOS)

## Démarrage
1. `git init && uv sync` (le paquet MetaTrader5 ne s'installe que sous Windows)
2. `cp .env.example .env` et renseigner uniquement les identifiants du compte DÉMO
3. Installer MetaTrader 5 pour Mac (depuis Libertex) et ouvrir un compte démo MT5 ; inventorier à la main les symboles disponibles
4. Claude Code exige macOS 13+ (vérifier la mise à jour de macOS, ou utiliser une autre option : voir knowledge/04-decisions.md)
5. Côté claude.ai : Projet + instructions + documents de `knowledge/` + skills

## Jalon 1
Données + backtest + inventaire des instruments MT5 (lecture seule). Pas d'ordres.

## Premières vérifications (voir CLAUDE.md, section « À VÉRIFIER »)
Small caps US disponibles ? trade minimum ? coûts réels ? historique MT5 ?
