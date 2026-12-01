---
name: code-conventions
description: Conventions de code Python du projet (structure, typage, tests, logs, secrets). À utiliser pour écrire ou relire tout code du dépôt.
---
# Conventions

- Python 3.11+, gestion via `uv`. Lint `ruff`, types `mypy --strict`, tests `pytest`.
- Code, identifiants, commentaires en anglais ; réponses à l'utilisateur en français.
- Interfaces (Protocol/ABC) pour `DataProvider`, `Broker`, `RiskManager`, `Strategy` ; pas d'import de SDK broker hors `execution/`.
- Config via pydantic + variables d'environnement ; aucun secret dans le code ni les logs.
- Pas d'effets de bord à l'import ; fonctions pures quand possible.
- `logging` structuré, horodatage UTC.
- Tests : risque et ordres d'abord ; petits jeux de données synthétiques ; pas d'appel réseau en test.
- Format de réponse : code complet prêt à lancer, puis 5-6 lignes d'explications (hypothèses, points d'attention).
