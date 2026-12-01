# Renommages à faire (GitHub refuse l'upload web des fichiers cachés)

Ces éléments ont été envoyés sans le point initial. À renommer avec `git mv` puis à committer :

- `dot-claude/`      -> `.claude/`
- `dot-gitignore`    -> `.gitignore`
- `dot-env.example`  -> `.env.example`

Ensuite : vérifier que `.claude/agents/`, `.claude/skills/` et `.claude/settings.json` existent,
supprimer ce fichier, et mettre à jour README.md si une phrase mentionne ces noms.
Ne rien modifier d'autre.
