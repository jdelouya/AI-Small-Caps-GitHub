---
name: mt5-libertex-execution
description: Exécution via MetaTrader 5 (paquet Python MetaTrader5) sur le compte démo Libertex. À utiliser pour tout code de connexion MT5, lecture de prix, inventaire d'instruments ou envoi d'ordres.
---
# MT5 / Libertex

## Contraintes de plateforme (sources : forums MQL5, projet de pont tiers)
- Le paquet Python MetaTrader5 n'est publié que pour Windows x86-64 (Python <= 3.13) ; `pip install` échoue sous macOS.
- L'application MT5 pour Mac fonctionne via Wine mais n'inclut pas Python.
- Pistes : Python Windows dans le même environnement que MT5 (VM, serveur Windows, Wine) ou pont tiers. À valider par un test avant d'écrire du code d'exécution.
- Ne jamais supposer que `import MetaTrader5` fonctionne sur la machine de développement : isoler l'import.

## Faits documentés
- Libertex propose MT5 avec un compte démo (fonds virtuels) ; le démo couvre forex et CFD, pas l'offre d'actions réelles.
- Les instruments tradés sont des CFD, pas des actions détenues.

## À vérifier AVANT d'écrire du code (ne rien supposer)
Disponibilité de small caps US, trade minimum, coûts réels, horaires, profondeur d'historique, comportement du stop-loss côté serveur.
Vérifier chaque fonction et chaque champ dans la documentation officielle MQL5 du paquet Python MetaTrader5.

## Principes de conception
- Isoler tout appel MT5 derrière l'interface `Broker` (dossier `execution/`) ; aucune autre partie du code n'importe `MetaTrader5`.
- Le terminal MT5 doit tourner sur la machine ; gérer l'échec d'initialisation et les déconnexions.
- Vérifier le code de retour de chaque envoi d'ordre ; ne jamais supposer qu'un ordre est exécuté.
- Utiliser un identifiant d'ordre unique (champ prévu par MT5, à confirmer dans la doc) pour l'idempotence.
- Stop-loss sur chaque ordre ; ordres à cours limité ; mode de remplissage à lire sur l'instrument (varie selon le courtier).
- Inventaire d'abord : script en lecture seule qui liste les symboles disponibles, leurs spécifications (taille de contrat, pas de prix, volume min) et enregistre un fichier d'inventaire.
- Comparer les coûts réels sur le démo (spread observé, commission, financement) avant toute conclusion de backtest.

## Interdits
Envoyer un ordre depuis un notebook ou un script hors `Broker` ; passer en réel sans les vérifications de CLAUDE.md.
