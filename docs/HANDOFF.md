# Passation : dev team, au 2026-12-31

À lire en premier dans une nouvelle session. Le détail et les preuves sont dans `docs/best-practices-rollout.md`.

## État
- La mission « bonnes pratiques Claude Code » (phases 0 à 9), le durcissement Shai-Hulud et les corrections Windows et tracker sont dans `main`, via les anciennes PR 1 à 5 (`2281003`). Les démos 2 à 7 passent sous Windows natif.
- Les branches `chore/*` sont conservées. Aucune n'a été supprimée.

| Sujet | Où regarder |
|---|---|
| Décisions, critères, écarts avec la doc | `docs/best-practices-rollout.md` |
| Preuves par phase | `docs/demos/phase2.md` à `phase7.md` |
| Comparatif haiku / sonnet / opus | `docs/model-swap-bench.md` |
| Sécurité, liste d'actions | `docs/security/shai-hulud.md` |
| Démarrer un nouveau projet, pas à pas | `docs/demarrer-un-projet.md` |
| Mise à niveau d'un projet existant | `docs/upgrade-existing-project.md` |

## Prochaines étapes, dans l'ordre
1. ~~**Windows, phase 4**~~ : fait le 2026-12-24, 13/13 avec Claude Code 2.1.357.
2. ~~**Windows, phases 3, 5, 6 et 7**~~ : fait le 2026-12-24.
3. ~~**Ancienne PR 5**~~ : fusionnée le 2026-12-24.
4. **Mise à niveau d'un projet privé** : en cours, faite par le propriétaire sur une branche locale de ce projet. Les détails ne vont pas dans ce dépôt public : demander l'état au propriétaire.
5. **Lancement des agents (ancienne issue 7)** : `/execute` passe par `run_headless.py --agent <rôle>`. Le chemin `.claude/agents/X.md` était refusé par Claude Code. Reste à valider avec de vrais agents (issue #1).
6. **Limites par rôle (ancienne issue 8)** : les gardes sont déclarées une seule fois dans `settings.json` et lisent `agent_type`. Ce que chaque rôle peut écrire est dans `.claude/write-scopes.json`. On-call ne modifie toujours pas `.github/workflows/` : il donne le patch à un humain.
7. **Preuve à chaque relais (ancienne issue 9)** : `run_headless.py` refuse (code 5) un `SWE COMPLETE` ou un `QA PASS` sans test vert sur le code final. Le hook `evidence_log.py` note chaque run de pytest, rouge compris (`PostToolUseFailure`). `/execute` bloque alors le ticket.
8. **Disjoncteur par tâche (ancienne issue 10)** : après 3 retours, ou 2 runs ratés d'affilée du même rôle, `run_headless.py` ne lance plus rien pour ce ticket (code 6). Seul un humain le réarme : `breaker.py reset --label issue-N`.
9. **Moins de fausses alertes du QA (ancienne issue 11)** : un `QA FAIL` demande une preuve, le reste est une observation. `verify.py` ne bloque que sur les erreurs de lint ajoutées par le changement. Le QA écrit `tests/acceptance/issue_N.py` avant le code; le commit vaut approbation humaine. Le PM répond d'abord aux questions du SWE et du QA. mypy et pytest restent jugés sur tout le projet.
10. **Essai avec de vrais agents (issue #1, Linux)** : gardes, preuves et disjoncteur fonctionnent. Appris en route :
    - Claude Code refuse un texte entre guillemets dont une ligne commence par `#`, et `|| { echo "…"; exit 1; }`. Les consignes postent les rapports par heredoc et disent quoi répondre si une commande échoue.
    - Lancé par `--agent`, le SWE travaille dans le checkout principal, pas dans un worktree.
    - Dans un dossier non approuvé, les règles « allow » du projet sont ignorées. Le lanceur le dit.
    - En suivi par fichiers, `ready-for-qa` se lisait `in-progress`. L'état est maintenant noté dans une dernière ligne `<!-- tracker:state=… -->`.
11. **Plugin (issue #2)** : le playbook est aussi un plugin, `dev-team`, version 0.9.0, avec sa marketplace à la racine. La copie de fichiers reste possible et sert à Copilot.
    - Les scripts s'appellent par leur nom, `dev_team verify.py`, dans les deux modes. `${CLAUDE_PLUGIN_ROOT}` n'existe pas dans l'outil Bash et change à chaque version : aucune règle « allow » ne peut le citer.
    - Un plugin ne livre ni règles de permission ni `.claude/rules/`. `init-project.sh --plugin` les écrit dans le projet, avec `project.env`, `CLAUDE.md` et `tracker/`.
    - `migrate_to_plugin.py` déplace les anciennes copies vers un dossier de sauvegarde, et refuse si l'une d'elles est personnalisée.
    - Essayé avec Haiku, Linux, `--plugin-dir` : les hooks tournent en `-p`, `agent_type` vaut `dev-team:tester`, un sous-agent du plugin est reconnu, son modèle suivi, et il travaille dans son propre worktree.
    - Reste : pilote sous Windows, puis version 1.0.0 et étiquette `dev-team--v1.0.0` (`claude plugin tag`).
12. **superpowers (issue #3)** : dépendance du plugin, prise dans `claude-plugins-official`. Les agents appellent `superpowers:<nom>` avec l'outil `Skill`; `SUPERPOWERS_SKILLS_DIR` n'existe plus.
    - Pas de plage de versions : superpowers publie des étiquettes `v7.1.0`, une plage exige `superpowers--v7.1.0`. La marketplace officielle fixe un commit (7.0.2 le 2026-12-28).
    - Coût mesuré par `claude plugin details` : environ 760 tokens par session pour dev-team et 850 pour superpowers, puis 850 à 6 300 par compétence chargée.
    - Sans superpowers, Claude Code désactive aussi dev-team, gardes comprises. Le lanceur échoue alors sans rien lancer.
13. **Plusieurs tâches à la fois (issue #4)** : `max_parallel` dans `CLAUDE.md`, 1 par défaut, donc rien ne change sans ce réglage.
    - Au-dessus de 1, chaque tâche a son worktree et sa branche `task/issue-N`. Le lanceur fait attendre un deuxième agent dans le même dossier.
    - `task_worktrees.py integrate` fusionne la tâche avec les autres, lance `verify.py`, puis avance le checkout principal. En cas de conflit ou de test rouge, rien ne bouge.
    - `execute_budget_usd` (40 par défaut) plafonne tout un `/execute`, même en séquence. Chaque run réserve son propre plafond avant de partir.
    - Essayé avec Haiku : la sandbox garde `.git/worktrees` en lecture seule. Les écritures git passent donc par `task_worktrees.py`, seul autorisé à en sortir. Un agent dans le worktree d'une tâche ne peut pas écrire dans le checkout principal.
14. **Tracker, commandes réelles** : 2026-12-28, issue nº 5, partie faisable sans compte.
    - Comparé au vrai `gh` 2.45 et à la source de l'extension Azure. Ne marchaient jamais : débloquer (GitHub), et toute lecture ou modification d'un ticket (Azure). Les faux `gh` et `az` des tests acceptaient n'importe quelle option; les nouveaux (`fake_boards.py`) refusent ce que les vrais refusent.
    - Corrigé aussi : liste coupée à 30 tickets (GitHub), ticket bloqué encore dans sa file (fichiers et GitHub), priorité toujours « medium » (fichiers), colonne du tableau vide à la création (GitHub).
    - `scripts/tracker-trial.sh` fait passer un ticket de test par tous les états, sur le tracker configuré, et relit chaque étape.
    - `make coverage-tracker` mesure les lignes exécutées par les tests, minimum 80 %.
    - Essai réel sur un dépôt et un tableau GitHub privés, 2026-12-28 : tous les états relus, colonnes justes. Défaut trouvé : `gh issue list --label` passe par l'index de recherche, en retard de 1 à 6 s; un ticket manquait dans sa file juste après avoir avancé. On lit maintenant la liste complète et on filtre nous-mêmes.
    - Reste : un ticket complet avec `/execute` et de vrais agents, et tout l'essai Azure. Le champ `Status` du tableau n'est pas écrit par le tracker, malgré ce que dit le guide.
15. **Consignes nettoyées** : 2026-12-28, ancienne issue 17.
    - `agent_variant` retiré : rien ne le lisait et il pouvait contredire `tracker:`. `upgrade_project.py` et `migrate_to_plugin.py` l'enlèvent des anciens projets.
    - Le bloc sur les commandes `tracker_*`, répété dans quatre agents, est dans `rules/general.md`. Un plugin ne peut pas mettre à jour les règles d'un projet : relancer `migrate_to_plugin.py --apply` après une mise à jour.
    - Les agents ne relisent plus `CLAUDE.md` : Claude Code le charge déjà pour eux (doc officielle des subagents).
      Vérifié avec deux vrais agents lancés avec `-p --agent`. Les règles limitées à certains fichiers (`python.md`, `tests.md`) ne sont pas chargées au départ : la consigne de les lire reste.
      Piège : Claude Code ignore `CLAUDE.md` et `.claude/rules/` dans le dossier temporaire (scratchpad) d'une session. Faire les essais ailleurs.
    - « NEVER », « STOP » et « MUST » remplacés par des phrases normales, avec leur raison.
    - `PROCESS.md` décrit les trois modes de suivi, et le technical-writer dans tous les modes.
16. ~~**GitHub**~~ : fait le 2026-12-29. Les actions de la CI sont épinglées par SHA. La règle `protect-main` impose une PR et le contrôle `playbook`, et interdit la suppression et le force-push de `main`.
    - Ne pas exiger la relecture des Code Owners tant qu'il n'y a qu'un propriétaire : GitHub interdit d'approuver ses propres PR, plus rien ne pourrait être fusionné. À activer avec un deuxième relecteur.
17. **Essai d'un `/execute` complet (issue #1)** : fait le 2026-12-28 au soir sur Linux (Sonnet, suivi par fichiers). Un ticket mené jusqu'au commit, `verify.py` OK, tests passés de 38 à 92, environ 3,84 $ dont 1,76 $ pour les rôles. `scripts/demos/execute_trial.py prepare` crée un projet jetable avec un ticket, `report` résume l'essai. Budget : 3,75 $ pour les rôles, imposés par `batch.py`, et environ 1,25 $ pour la session, à surveiller avec `/cost`.
    - Constat : avec les plafonds par défaut, un `execute_budget_usd` sous 10 $ ne lance jamais le software-engineer (code 7). Corrigé : `role_budget_usd` dans `CLAUDE.md` règle les plafonds, et `batch.py start` nomme un rôle qui ne pourrait jamais partir.
    - Trouvé et corrigé avant la première ligne de code : `batch.py start` échouait dans la sandbox (elle pose un faux fichier sur `.claude/batch`, protégé par une règle `Edit`); les réponses aux questions du QA n'arrivaient jamais à `spec_to_tests.py`, qui reposait les mêmes; son coût n'entrait pas dans le budget; le PM ne donnait pas la signature des types existants.
    - En suivi par fichiers, les tickets s'écrivent `#001`. Lancé avec `issue-001`, le lanceur cherchait `issue_001.py` : il refusait les tests écrits, et un `QA PASS` n'aurait plus exigé les tests d'acceptation. `issue-001` et `issue-1` sont maintenant la même tâche.
    - Le testeur a validé un gamma sans racine de T, parce que le ticket ne donnait que T = 1 : relire les tests d'acceptation avec un code faux en tête.
    - Un seul refus arrêtait le ticket, même quand le travail était fini : 2 fois sur 9 runs. Corrigé : une commande shell refusée devient une ligne « to check » si le rôle a fini et que ses preuves tiennent. Une modification refusée, un push, une suppression, une installation ou un changement d'état du ticket arrêtent toujours.
    - Le relecteur, lancé avec `$(cat <<EOF …)`, restait dans la sandbox et le lanceur ne pouvait pas écrire son verrou. Corrigé : le ticket arrive par un pipe (`--with-stdin`). Pas encore rejoué avec un vrai agent.
    - `execute_trial.py refresh` met à jour l'équipe du projet d'essai sans toucher au ticket ni au budget.
18. **Installation depuis GitHub** : 2026-12-28, issue nº 3, Linux, `claude plugin install` (2.1.358).
    - superpowers 7.0.2 s'installe tout seul, si la marketplace `claude-plugins-official` est connue. Claude Code ne l'ajoute qu'à sa première ouverture dans un terminal : le README l'ajoute donc d'abord. La nommer dans `enabledPlugins` du projet n'a pas suffi.
    - Les hooks appelaient `python`, absent d'Ubuntu, Debian et macOS : les gardes refusaient alors toute commande. Ils prennent maintenant `python`, sinon `python3`. Un projet en mode copie doit reprendre ces lignes dans son `settings.json`.
19. **Audit du dépôt public** : 2026-12-29. Aucun secret ni chemin personnel dans les fichiers ou dans tout l'historique. Ajoutés : `README.md` à la racine, guide débutant testé sur un projet vide, `.claude/settings.json` partagé. Noms de projets privés retirés.
    - Licence MIT, choisie par le propriétaire.
20. **Reste à faire, par issue** (au 2026-12-29) :
    - nº 1 et 2, Windows : dans PowerShell, `git switch test/roles-on-windows`, puis `python agent-playbook/scripts/demos/phase12.py` (environ 0,05 $, plafond 0,70 $). Relire `docs/demos/phase12.md` avant de le committer. Cette branche est partie d'un `main` plus ancien. Vérifier aussi si Claude Code propose un outil PowerShell : les gardes ne regardent que Bash.
    - nº 2 : après le pilote Windows, version 1.0.0 et son étiquette.
    - nº 3 : mettre à jour un plugin déjà installé, puis lancer un vrai agent avec cette copie.
    - nº 4 : un lot de plusieurs tâches avec de vrais agents.
    - nº 5 : l'essai Azure, et un ticket `/execute` complet en suivi GitHub.
21. **Décompte des tests au relais** : 2026-12-30. Deux refus à tort (code 5) vus avec de vrais agents, tests tous verts.
    - Au-delà de 30 000 caractères, le hook ne reçoit que le début de la sortie, sans le résumé de pytest. `evidence_log.py` et `trim_output.py` lisent maintenant le fichier complet (`persistedOutputPath`). S'il est illisible, le relais reste refusé.
    - L'agent annonçait le total de la suite, puis relançait les tests d'acceptation. Les deux totaux sont acceptés, si la suite est verte sur le code final.
    - Trouvé en route : `pytest tests tests/acceptance/issue_N.py` ne lance pas le deuxième (pytest 9 le croit déjà couvert). Ce run compte comme suite complète, plus comme test d'acceptation.
    - Reste : un run rouge très long arrive coupé, sans fichier. Un `QA FAIL` dont c'est le seul run est encore refusé.
    - Un projet en mode copie doit reprendre les hooks et `handoff_gate.py` : `upgrade_project.py`.
22. **Commandes refusées sans conséquence** : 2026-12-30. Six runs finis avaient été arrêtés, ou l'auraient été, pour une commande refusée.
    - N'arrêtent plus un rôle qui a fini : une commande qui ne fait que lire, même dans `.claude/` ou avec `gh issue view`, et un rapport refusé puis publié pendant le même run. `evidence_log.py` note chaque rapport publié. Elles restent affichées, en « to check ».
    - Arrêtent toujours : une écriture, un secret, une commande que l'on ne sait pas lire, un rapport jamais publié.
    - `QA FAIL` et `REJECTED` comptent maintenant comme un travail fini : le ticket part en rework au lieu de s'arrêter.
    - Disjoncteur : un travail fini avec une commande refusée n'est plus un échec. Le code 3 reste, et le résultat compte (retour, acceptation).
    - Vérifié en rejouant les refus de vrais agents, pas encore dans un `/execute` complet.
23. **Moins d'arrêts inutiles** : 2026-12-31. Tiré des journaux de vrais runs, où une commande refusée ou une étape oubliée arrêtait un travail fini.
    - `allow_report.py` (PermissionRequest) répond oui quand Claude Code demande une permission pour un seul appel `tracker_*` qui publie un texte littéral. Muet pour tout le reste. Il n'agit pas en mode `dontAsk` (doc officielle).
    - `dev_team spec_to_tests.py --issue N` lit le ticket lui-même : plus de pipe. L'ancienne forme marche encore.
    - `rules/general.md` donne la liste des commandes `tracker_*` et demande Edit ou Write pour changer un fichier, jamais un script.
    - `QA PASS` avec la suite verte, mais sans les tests d'acceptation sur le code final : le lanceur les lance lui-même, hors sandbox et sans les jetons de la session. Rouges ou illisibles, le relais reste refusé. S'ils étaient déjà rouges, il ne les relance pas.
    - `ANSWERED` (réponse du PM) compte comme un travail fini.
    - Un projet en mode copie : `upgrade_project.py`, puis fusionner `settings.json` pour brancher le nouveau hook. En mode plugin : `migrate_to_plugin.py --apply` pour les règles.
    - Reste : aucun essai avec un vrai agent.
24. **Dépôt recréé** : 2026-12-31. Nouveau dépôt, nouvel historique. Les fichiers de `main` n'ont pas changé, mais tous les SHA oui.
    - Seules les issues ouvertes ont été reprises : 12 à 16 sont devenues 1 à 5. « Ancienne issue » et « ancienne PR » désignent le dépôt d'avant. Les messages de commit citent toujours les anciens numéros.
    - Ne jamais pousser depuis un clone fait avant le 2026-12-31 : les deux historiques sont incompatibles. En faire un neuf.
    - Commits et PR : adresse noreply de GitHub, et pas de lien de session Claude.

## Pas vérifié

- `allow_report.py` dans un vrai `claude -p` : la doc dit que ce hook y répond, les tests lui envoient seulement des demandes simulées.
- `/execute` dans l'onglet Code de l'application Claude. `env.sh` y trouve le `.venv` du projet sans activation, vérifié seulement par simulation.
- La mise à jour du plugin installé depuis GitHub, et un agent réel lancé avec cette copie.
- `/execute` avec plusieurs tâches et de vrais agents : tests automatiques avec un faux Claude seulement.
- L'appel d'une compétence par un agent dans le mode copie : même outil, non essayé.
- La migration d'un vrai projet : tests sur des projets créés pour l'occasion.
- Les hooks chargés par le chemin normal (dossier approuvé) : les démos les passent par `--settings`.
- `/execute` complet : essayé une seule fois, sur un ticket simple, avec l'aide du propriétaire à chaque arrêt. Pas rejoué depuis les corrections de l'étape 17.
- Les gardes par rôle sous Windows avec de vrais agents.
- Les plafonds par rôle (`ROLE_LIMITS`) : les tours viennent d'une version voisine du framework, les dollars sont une estimation.
- La liste des commandes refusées qui arrêtent encore un ticket (`SENSITIVE` dans `run_headless.py`) : écrite à partir de deux cas réels.
- Ce que reçoit le hook pour un test lancé en arrière-plan (la doc ne le dit pas; le relais est alors refusé).
- Une vraie bascule automatique de modèle.
- Le tracker Azure contre un vrai tableau : faux `az` seulement. GitHub a été essayé pour de vrai (étape 14). À regarder sur Azure : les retours à la ligne et les `<...>` d'un texte, car ses champs sont en HTML.
- Le banc de modèles sature (27/27) : il compare les coûts, pas la qualité.

## Règles à garder
- Hooks en Python uniquement. Si la doc officielle contredit une consigne, la doc gagne et l'écart est signalé.
- Ne rien supprimer, ne pas réécrire l'historique git.
- Ne pas toucher aux projets privés du propriétaire, ni écrire leur nom ici : guide ou patch à relire seulement.
- PR et fusion uniquement sur demande explicite. Un manifeste de golden n'est accepté que par un humain.
- Runs payants : `--max-budget-usd` sur chaque appel. Environ 2,85 $ sur les 5 $ des phases 7 et 8 ont été dépensés.
- Snowflake, prévu plus tard : SQL simple, Python/Snowpark possible, jamais d'agent en production.

## Pièges connus
- Mise à niveau d'un projet : `settings.local.json` s'ajoute à `settings.json`. Des règles larges (`python`, `bash`) y annulent les nouvelles protections. Le relire à chaque mise à niveau.
- `stop_pytest.py` lance toute la suite à chaque fin de tour. Avant de l'activer, vérifier que les tests ne peuvent pas atteindre une vraie base (une suite d'intégration peut supprimer les tables).
- Les agents générés n'ont plus de garde dans leur frontmatter. Fusionner `settings.json` avant de remplacer les agents : `upgrade_project.py` les retient tant que ce n'est pas fait.
- Une seule valeur invalide dans `settings.json` désactive tout le fichier, hooks et permissions compris.
- Relancer `init-project.sh` sur un ancien projet ne branche pas les nouveaux hooks : utiliser `upgrade_project.py`.
- Sous sandbox, `git add -A` échoue sur les fichiers protégés : passer par `worktree_handoff.py`.
- Les rapports de démo sont publics. Un rapport Windows produit avant la correction du 2026-12-24 peut contenir le nom d'utilisateur : ne pas le committer.
- Une sandbox Windows native semble en préparation : 2.1.357 annonce « the Windows sandbox is not active on this session (feature gate off) ». Le jour où elle s'active, les critères Windows de `phase4.py` sont à revoir.
- Avant Claude Code 2.1.345, les hooks ne reçoivent pas le nom du modèle : la sentinelle est aveugle. Elle le dit maintenant une fois par session.
- Sous Windows, Git Bash n'a pas forcément `python3`, et Python lit les sorties en cp1252 sans `encoding="utf-8"`.
- Sous Windows, `python` doit être dans le PATH (`py` seul ne suffit pas).
