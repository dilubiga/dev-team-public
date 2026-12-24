# Passation : dev team, au 2026-12-24

À lire en premier dans une nouvelle session. Le détail et les preuves sont dans `docs/best-practices-rollout.md`.

## État
- La mission « bonnes pratiques Claude Code » (phases 0 à 9) et le durcissement Shai-Hulud sont dans `main` (`af109cb`), via les PR #1, #2 et #3. CI verte, aucune PR ouverte.
- Les branches `chore/*` sont conservées. Aucune n'a été supprimée.

| Sujet | Où regarder |
|---|---|
| Décisions, critères, écarts avec la doc | `docs/best-practices-rollout.md` |
| Preuves par phase | `docs/demos/phase2.md` à `phase7.md` |
| Comparatif haiku / sonnet / opus | `docs/model-swap-bench.md` |
| Sécurité, liste d'actions | `docs/security/shai-hulud.md` |
| Mise à niveau de finance-monitor | `docs/finance-monitor-migration.md` |

## Prochaines étapes, dans l'ordre
1. ~~**Windows, phase 4**~~ : fait le 2026-12-24, 13/13 avec Claude Code 2.1.357.
2. ~~**Windows, phases 3, 5, 6 et 7**~~ : fait le 2026-12-24.
3. **Fusionner la PR #5** (corrections Windows et tracker), sur demande.
4. **finance-monitor, mise à niveau** : rapport lancé le 2026-12-24 sans rien écrire (28 `add`, 11 `replace`, 6 à revoir). Après la PR #5, relancer le rapport : les scripts `tracker_*` locaux doivent rester, `technical-writer.md` peut prendre la version du framework. Le `settings.json` fusionné est remis au propriétaire hors dépôt. `--apply` est fait par le propriétaire, sur une branche.
5. **GitHub** : épingler les actions par SHA (`python agent-playbook/scripts/pin_actions.py`) et exiger la relecture des Code Owners sur `main`.

## Pas vérifié
- Les hooks chargés par le chemin normal (dossier approuvé) : les démos les passent par `--settings`.
- Les gardes par rôle dans un vrai run d'agent (tests unitaires seulement).
- `/execute` sur un ticket complet, sous sandbox ou avec le vrai `software-engineer`.
- Une vraie bascule automatique de modèle.
- Le banc de modèles sature (27/27) : il compare les coûts, pas la qualité.

## Règles à garder
- Hooks en Python uniquement. Si la doc officielle contredit une consigne, la doc gagne et l'écart est signalé.
- Ne rien supprimer, ne pas réécrire l'historique git.
- Ne pas toucher à finance-monitor : guide ou patch à relire seulement.
- PR et fusion uniquement sur demande explicite. Un manifeste de golden n'est accepté que par un humain.
- Runs payants : `--max-budget-usd` sur chaque appel. Environ 2,85 $ sur les 5 $ des phases 7 et 8 ont été dépensés.
- Snowflake, prévu plus tard : SQL simple, Python/Snowpark possible, jamais d'agent en production.

## Pièges connus
- Une seule valeur invalide dans `settings.json` désactive tout le fichier, hooks et permissions compris.
- Relancer `init-project.sh` sur un ancien projet ne branche pas les nouveaux hooks : utiliser `upgrade_project.py`.
- Sous sandbox, `git add -A` échoue sur les fichiers protégés : passer par `worktree_handoff.py`.
- Les rapports de démo sont publics. Un rapport Windows produit avant la correction du 2026-12-24 peut contenir le nom d'utilisateur : ne pas le committer.
- Une sandbox Windows native semble en préparation : 2.1.357 annonce « the Windows sandbox is not active on this session (feature gate off) ». Le jour où elle s'active, les critères Windows de `phase4.py` sont à revoir.
- Avant Claude Code 2.1.345, les hooks ne reçoivent pas le nom du modèle : la sentinelle est aveugle. Elle le dit maintenant une fois par session.
- Sous Windows, Git Bash n'a pas forcément `python3`, et Python lit les sorties en cp1252 sans `encoding="utf-8"`.
- Sous Windows, `python` doit être dans le PATH (`py` seul ne suffit pas).
