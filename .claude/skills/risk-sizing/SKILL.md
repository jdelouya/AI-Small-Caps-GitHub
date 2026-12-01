---
name: risk-sizing
description: Dimensionnement des positions, limites de risque et kill switch pour exécution automatisée. À utiliser pour tout code RiskManager, calcul de taille d'ordre, limites de perte ou arrêt d'urgence.
---
# Risk sizing et garde-fous

## Limites vérifiées avant CHAQUE ordre
Mise journalière ; taille max par position ; perte max journalière (arrêt du trading si atteinte) ; perte de période ; pause après 3 pertes consécutives ; trades/jour ; ordres/minute ; levier = 1 ; fermeture avant la clôture. Valeurs dans `.env` (décisions de John).

## Dimensionnement
Taille = min(risque autorisé / distance au stop, plafond de position, fraction du volume moyen). Toujours prendre le minimum, jamais le maximum.

## Kill switch
- Fonction unique `halt_all()` : bloque les nouveaux ordres, annule les ordres ouverts, journalise.
- Déclenché par : perte journalière, erreurs API répétées, désynchronisation de position, commande manuelle.
- Testé en pytest ; ne dépend d'aucune stratégie.

## Principes
Fail-closed : en cas de doute (donnée manquante, API muette), ne pas trader. Limites lues depuis la config validée (pydantic) ; valeurs invalides = refus de démarrer. Mode live jamais par défaut.
