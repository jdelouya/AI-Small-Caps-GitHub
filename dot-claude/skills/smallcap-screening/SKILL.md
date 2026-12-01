---
name: smallcap-screening
description: Filtres de liquidité et règles d'exclusion pour small caps (volume, spread, flottant, suspensions). À utiliser pour construire un screener, un univers de titres ou des contrôles de tradabilité.
---
# Screening small caps

## Définition de départ (convention courante, à calibrer)
Capitalisation d'environ 300 M$ à 2 Md$ (les définitions varient selon les sources) + filtre de volume minimum en dollars.
**Disponibilité** : n'inclure que des titres réellement disponibles en CFD sur le MT5 Libertex (voir inventaire).

## Filtres de liquidité (valeurs de départ, à calibrer)
- Volume moyen quotidien en valeur (EUR/USD) au-dessus d'un seuil, sur 20 jours.
- Spread relatif moyen sous un seuil ; exclure les titres à spread erratique.
- Capitalisation et flottant minimaux ; méfiance envers les très faibles flottants.
- Taille d'ordre plafonnée à une petite fraction du volume (ex. quelques % du volume de la période).

## Exclusions
Jours de publication de résultats ; Titres suspendus, en procédure, avec opérations en cours (OPA/OPE) non modélisées, volumes nuls fréquents, cotation sur marchés non accessibles via le broker choisi.

## Conception
- Fonction pure `build_universe(date, data) -> list[Ticker]` point-in-time.
- Seuils en configuration, jamais en dur.
- Journaliser pourquoi chaque titre est retenu ou exclu.

## Rappel
Intraday sur small caps : le spread et le slippage dominent souvent l'edge. Mesurer avant de conclure.
