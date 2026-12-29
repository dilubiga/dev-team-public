# dev-team-public

Framework multi-agents pour Claude Code et Copilot (`agent-playbook/`), avec un projet démo (`examples/bs-demo/`). Ce dépôt est le framework, pas un projet qui l'utilise.

**Au début d'une session, lis `docs/HANDOFF.md`** : état, prochaines étapes, règles à garder, points non vérifiés. Mets-le à jour quand une étape est finie.

## Commandes (depuis `agent-playbook/`)
- `make test` : toutes les suites, sans appel payant
- `make lint` : shellcheck et ruff
- Un seul fichier de tests : `python -m pytest scripts/tests/test_breaker.py -q`
- `make check` : les prompts générés sont à jour, à lancer après le commit

## À savoir
- Les prompts se modifient dans `agents/_body/`, `rules/` et `skills/`, puis `bash scripts/build-prompts.sh`. Les fichiers générés (`agents/*.md`, `chatmodes/`, `copilot/`) ne se modifient pas à la main : `.claude/settings.json` le refuse.
- `main` est protégée : une branche, une PR, et la CI verte. PR et fusion seulement quand le propriétaire le demande.
- Dépôt public : jamais de nom de projet privé, de chemin personnel, d'adresse courriel ni de donnée réelle, commits et PR compris.
- `scripts/demos/phase*.py` appelle `claude -p` et coûte quelques centimes. Seul `phase2.py --offline` est gratuit.

# Compact instructions
Garde : décisions et leurs raisons, état des PR et des branches, étapes restantes, points non vérifiés, tests rouges avec leur erreur. Jette : sorties de commandes brutes et exploration sans suite.
