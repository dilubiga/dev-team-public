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
1. **Windows, phase 4** : lancée le 2026-12-24, le template fonctionne (détail dans le rollout). Reste à relancer `python agent-playbook/scripts/demos/phase4.py` (≈ 0,02 $) avec la démo corrigée : aucun KO n'est attendu, le contrôle « le même script lit tout » n'avait pas pu tourner.
2. **Windows, phase 7** : mettre Claude Code à jour (`claude update`, 2.1.345 au minimum), puis `python agent-playbook/scripts/demos/phase7.py`. Les phases 3, 5 et 6 sont passées sous Windows le 2026-12-24. Ensuite, une seule PR vers `main` pour toutes les corrections Windows (branche `ccr-4155b82d-4htbr2`), sur demande.
3. **finance-monitor, lecture seule** : `ioc_scan.py <projet> --home`, puis `upgrade_project.py <projet>` sans `--apply`. Un HIGH du scanner se traite avant tout le reste.
4. **finance-monitor, mise à niveau** : seulement après l'étape 1, en suivant le guide. Elle est faite par le propriétaire, sur une branche.
5. **GitHub** : épingler les actions par SHA (`python agent-playbook/scripts/pin_actions.py`) et exiger la relecture des Code Owners sur `main`.

## Pas vérifié
- La démo 7 sous Windows, et la version corrigée de la 4.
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
- Avant Claude Code 2.1.345, les hooks ne reçoivent pas le nom du modèle : la sentinelle est aveugle. Elle le dit maintenant une fois par session.
- Sous Windows, Git Bash n'a pas forcément `python3`, et Python lit les sorties en cp1252 sans `encoding="utf-8"`.
- Sous Windows, `python` doit être dans le PATH (`py` seul ne suffit pas).
