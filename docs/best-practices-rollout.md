# Rollout — dev team aux bonnes pratiques Claude Code

Branche `chore/best-practices-2026-12` (partie de `ccr-4155b82d-4htbr2`). Claude Code installé pendant le travail : **2.1.346**.
Règle : une phase = un commit ; on ne coche un critère que s'il est appuyé par une sortie de commande (logs dans `docs/demos/`).

## Décisions de cadrage (validées avant de commencer)

| Question | Décision |
|---|---|
| Cible des phases 1–8 | Templates `agent-playbook/` + projet démo `examples/bs-demo/` (Black-Scholes, oracles analytiques) |
| Rôles | 7 : `tester` (spec → tests + verdict), nouveau `qa-reviewer` (lecture seule), `refactoring-reviewer` gardé |
| Base de branche | `ccr-4155b82d-4htbr2` (garde les travaux précédents) |
| Budget des runs payants (phases 7–8) | 5 $ au total, `--max-budget-usd` sur chaque appel |

---

## Phase 0 — Audit (lecture seule)

### 1. Inventaire

| Élément | Constat |
|---|---|
| `CLAUDE.md` racine | **Rien trouvé.** Ce dépôt est le framework, pas un projet. |
| `agent-playbook/templates/CLAUDE.md.template` | 92 lignes, dont ~40 de config GitHub/Azure écrites en prose |
| `.claude/settings*.json` | Rien à la racine. Template : `agent-playbook/templates/settings.json.template` (62 allow / 11 ask / 15 deny) |
| `.claude/agents/*` | Rien à la racine. 6 agents dans `agent-playbook/agents/`, générés depuis `agents/_body/*.body.md` par `scripts/build-prompts.sh` |
| `.claude/skills/*` | Rien à la racine. Sources : `skills/execute/SKILL.md` (déployée dans `.claude/commands/`, emplacement legacy) et `skills/_template/` |
| `.claude/rules/*` | **Rien trouvé** |
| Hooks existants | `agent-playbook/hooks/guard_bash.py` (PreToolUse, par rôle, via le frontmatter) + `guard-bash.sh` (wrapper **bash** : contraire à la règle « hooks Python uniquement ») |
| `.mcp.json` | **Rien trouvé** |
| `init-project.sh` | 553 lignes ; copie agents, commandes, templates, tracker, hooks et settings |

### 2. Hooks qui renvoient `updatedInput`
**Rien trouvé.**

### 3. Hooks de frontmatter (agents/skills) qui *approuvent* des actions
**Rien trouvé.** `guard_bash.py` ne renvoie que `deny` ou `ask`. La doc des permissions confirme qu'un `deny` venant d'un frontmatter reste appliqué, et que depuis 2.1.345 un `allow` est ignoré.

### 4. Modèle et outils par rôle (état de départ)

| Rôle | tools | model |
|---|---|---|
| product-manager | Read, Edit, Write, Glob, Grep, Bash | opus |
| software-engineer | Read, Edit, Write, Bash, Glob, Grep | inherit |
| tester (= QA) | Read, Bash, Glob, Grep | opus |
| technical-writer | Read, Edit, Write, Glob, Grep, Bash | sonnet |
| oncall-engineer | Read, Edit, Write, Bash, Glob, Grep | sonnet |
| refactoring-reviewer | Read, Write, Bash, Glob, Grep | opus |

### 5. Oracles (golden sets, références de prix ou Greeks, fixtures)
Seulement `agent-playbook/scripts/tests/fixtures/` (entrées du test de build). **Aucun golden numérique.** Ceux du projet privé visé par la mission ne sont pas accessibles depuis cette session.

### 6. `/context` (lancé en headless dans la session cloud)
22,8k tokens au démarrage : prompt système 1,9k, outils 13,1k, outils différés 14,9k, skills 6,3k (aucune ne vient du dépôt). MCP apportés par le dépôt : 0. Les outils différés viennent des connecteurs de la session cloud. **Non représentatif du poste Windows.**

### 7. Payloads de hooks réels (dump temporaire, puis supprimé)
Capturés via `--settings`, anonymisés, gardés comme fixtures de test dans `agent-playbook/hooks/tests/payloads/`.
- `PreToolUse`, `PostToolUse`, `Stop`, `SubagentStop` contiennent **`model`**, **`context_window.context_window_size`**, `effort.level` et `permission_mode`.
- `Stop` / `SubagentStop` contiennent `stop_hook_active` et `last_assistant_message`.
- La forme de `PostToolUse.tool_response` pour Bash : `{stdout, stderr, interrupted, isImage, noOutputExpected}`.
- `SessionStart` (headless, `source: startup`) ne contient **pas** `model`.
- `PostModelSwitch` n'a pas pu être déclenché en headless.

### Écarts entre le prompt de mission et la doc officielle

| Prompt | Doc / réalité | Décision |
|---|---|---|
| `model_sentinel` lit `model` + `context_window` dans Stop/PostToolUse | Le résumé de la doc disait « absent ». **Le payload réel les contient.** | Le prompt avait raison. Le dump l'emporte sur le résumé de doc. Design d'origine conservé. |
| `trim_output.py` sur la sortie | `updatedToolOutput` (PostToolUse) remplace la sortie de **tous** les outils, à condition de garder la forme de l'outil | Faisable |
| Sandbox Bash pour le poste principal | Sandbox : macOS, Linux, WSL2 ; **pas Windows natif** ; ne couvre pas Read/Edit/Write | Sur Windows natif, la protection reste les `deny Read` + le guard |
| Stop hook dans le frontmatter | Converti en `SubagentStop` | `stop_pytest.py` va dans `settings.json` |
| CLAUDE.md < 150 lignes | La doc vise < 200 | Cible du prompt gardée (plus stricte) |
| PM / Tech-Writer sans Bash | Ils pilotent le tracker par `tracker_*`, qui passe par Bash | Bash gardé, mais en **liste blanche** dans le guard (env, tracker, git en lecture seule) |
| Hooks de projet | Ignorés tant que le dossier n'est pas « trusted » | Démos via `--settings` ; hooks de frontmatter non démontrables sans ton trust |

---

## Critères d'acceptation

### Phase 0
- [x] `docs/best-practices-rollout.md` existe ; chaque section est remplie ou marquée « rien trouvé »

### Phase 1 — CLAUDE.md court + rules
- [x] CLAUDE.md < 150 lignes : template **67**, projet généré avec les QA standards quant-finance **113**, démo `examples/bs-demo/CLAUDE.md` **116** (avant : 92 + ~53 injectées ≈ 145)
- [x] Mapping ancien → nouveau, aucune consigne perdue (voir ci-dessous ; vérification mécanique : 82/87 lignes reprises mot pour mot, les 5 autres sont des titres)
- [ ] `/doctor prompt-audit` propre : **pas encore**. 9 constats ; 3 corrigés (chemin de PROCESS.md, exemple de test contraire à la règle des floats, « without exception ») ; 3 renvoient à des fichiers créés en phases 2, 3 et 6 (`oracles.txt`, `qa-reviewer`, `/verify`) ; 3 signalements laissés tels quels (SOLID, Polars dans un projet stdlib, « stop immediately » : ce sont tes standards). Nouvel audit sur un projet neuf en phase 9.

#### Mapping ancien → nouveau

| Ancien emplacement | Nouveau |
|---|---|
| `copilot-instructions.md` — Design (SOLID), Language & Stack, Style & Quality, Linting & Formatting, Performance | `rules/python.md` (`paths: **/*.py, **/pyproject.toml`) |
| `copilot-instructions.md` — Testing Standards, Test Template | `rules/tests.md` (`paths: tests/**, **/test_*.py, …`) + nouvelle règle « oracles en lecture seule » |
| `copilot-instructions.md` — Toolchain env.sh, Asking for Clarification | `rules/general.md` (sans `paths`, chargée à chaque session) + nouvelle règle « tracker » |
| `copilot-instructions.md` lui-même | **Généré** par `make build` depuis `rules/` (plus les `copilot/instructions/*.instructions.md` avec `applyTo`). Toujours déployé, une seule source. |
| Template : `## Coding Standards` (pointeur) | `## Team` → `.claude/rules/` |
| Template : `## Skills Path` (commentaire d'installation superpowers) | `PORTING.md` §3a |
| Template : `## Entry Points` | `## Commands` (pré-rempli avec `${PYTEST}`, `${RUFF}`, `/verify`, `/execute`) |
| Template : `## Domain-Specific Rules` + `## Dependencies Between Tasks` | `## Non-obvious Conventions` |
| Template : commentaires de `batch_size`, `tracker`, GitHub Project, Azure, `agent_variant` | `PORTING.md` §3a, mot pour mot. **Les clés restent dans CLAUDE.md** : `env.sh`, `init-project.sh`, `wire-github-project.sh` et les agents les lisent (écart volontaire au plan : les déplacer cassait 5 consommateurs) |
| — | `# Compact instructions` (nouveau) |

### Phase 2 — Hooks déterministes
Preuve : `docs/demos/phase2.md` (généré par `agent-playbook/scripts/demos/phase2.py` : 9/9 vérifications, 4 appels `claude -p` sur haiku, **0,0146 $**). La moitié hors ligne (payloads envoyés aux hooks, gratuite) tourne dans `make test`.
- [x] (a) Tentative d'éditer un golden bloquée : `sed -i` refusé par `guard_oracle.py` (exit 2, raison renvoyée au modèle) ; Edit refusé par `deny Edit(./tests/golden/**)` (présent dans `permission_denials`) ; sha256 du golden identique avant et après
- [x] (b) Un test rouge empêche la fin de tour : premier Stop refusé (`stop_pytest.py` exit 2 avec la queue de pytest), le modèle a repris la main et expliqué l'échec
- [x] (c) Pas de boucle infinie sur Stop : événements Stop enregistrés `[false, true]`, la session se termine (exit 0, 3 tours) alors que la suite est toujours rouge
- [x] En plus : `trim_output.py` vérifié en direct. Une sortie pytest de 310 lignes arrive au modèle en 101 lignes (en-tête « N lignes masquées » + 100 dernières). Le placement `hookSpecificOutput.updatedToolOutput` est donc confirmé, pas supposé.

#### Ce qui a changé
| Avant | Après |
|---|---|
| `guard-bash.sh` (wrapper bash) → `guard_bash.py` | Frontmatter : `python "${CLAUDE_PROJECT_DIR}/.claude/hooks/guard_bash.py" --role <r> \|\| exit 2`. Le wrapper reste dans le dépôt, marqué DEPRECATED, et n'est plus déployé (tu as demandé de ne rien supprimer). `\|\| exit 2` garde le comportement *fail-closed* du wrapper : sans Python, Bash est bloqué. |
| PM / TW : Bash libre (sauf règles communes) | **Liste blanche** : `source .claude/env.sh`, `tracker_*`, lecture (ls, cat, grep, find sans -exec/-delete…), git en lecture seule |
| Lectures de credentials par Bash non filtrées | Refusées pour tous les rôles (`~/.ssh` sauf known_hosts/*.pub, `~/.aws`, `~/.azure`, `~/.gnupg`, `~/.config/gcloud|gh`, `.netrc`, `.git-credentials`, `.env*` sauf .example/.sample/.template…). Utile surtout sur Windows, sans sandbox. |
| — | `guard_oracle.py` (PreToolUse Bash) : globs de `.claude/oracles.txt` (template `templates/oracles.txt.template`, défaut `tests/golden/**`). Couvre `sed -i`/`perl -i` (y compris `-pi`), `mv`, `rm`, `cp`/`install`/`ln`/`rsync` (destination), `dd of=`, `>`/`>>`, `tee`, `truncate`, `git checkout/restore/rm/mv/clean/stash`, les `cd` qui précèdent, `bash -c '…'`, et les dossiers parents (`rm -rf tests`). |
| — | `stop_pytest.py` (Stop, dans `settings.json` : dans le frontmatter il deviendrait SubagentStop) : `stop_hook_active` → exit 0 ; pas de tests → exit 0 ; `STOP_PYTEST=0` le coupe ; timeout `STOP_PYTEST_TIMEOUT` (300 s) → erreur non bloquante ; rouge → exit 2 + 40 dernières lignes. |
| — | `trim_output.py` (PostToolUse Bash) : ne touche qu'aux commandes pytest ; seuils `TRIM_OUTPUT_MAX_LINES` (150) / `TRIM_OUTPUT_KEEP_LINES` (100). Ne change que ce que voit Claude, pas l'exécution. |
| Code dupliqué dans le guard | `hooks/_hooklib.py` (lecture du payload, découpage shell, heredocs, redirections, globs) partagé par les quatre hooks |
| `settings.json.template` : permissions seules | + bloc `hooks` (oracle, trim, stop) + `deny Edit/Write(./tests/golden/**)` |
| `make lint` : shellcheck | + `ruff` sur `hooks/` et `scripts/demos/` |
| 112 tests de hooks | **162** (`hooks/tests/test_new_hooks.py` : 50 tests construits sur les payloads réels) |

Écart signalé : l'oracle par Bash est une **liste noire de commandes d'écriture**, donc best-effort. `python -c "open('tests/golden/x','w')"` passe. La vraie barrière pour Bash sera le sandbox en phase 4 (sauf Windows natif). Les règles `deny Edit/Write` sont, elles, étanches pour les outils de fichiers.

### Phase 3 — Rôles
Preuve : `docs/demos/phase3.md` (`agent-playbook/scripts/demos/phase3.py` : 11/11 vérifications, 4 appels payants, **0,0567 $**). Les frontmatters générés sont verrouillés par `scripts/tests/test_agents_frontmatter.py` (YAML valide, modèle et effort explicites, outils du QA).
- [x] Tableau rôle → tools → model → effort → isolation (ci-dessous)
- [x] Le QA ne peut ni écrire ni exécuter (démontré) : la session `--agent qa-reviewer` expose exactement `['Glob', 'Grep', 'Read']` (événement `init`), tourne sur haiku, aucun fichier créé
- [x] En plus : tests depuis la spec seule. `spec_to_tests.py` (sonnet, `--tools ""`, `--restricted`, dossier vide) a écrit 40 tests à partir de la spec : **40/40 verts** sur le vrai pricer, **12 rouges** sur un mutant (strike du put non actualisé)
- [x] En plus : isolation du SWE. Un sous-agent `isolation: worktree` écrit dans `.claude/worktrees/agent-…`, son Write vers le checkout principal est refusé, et `worktree_handoff.py` rapatrie le diff (non commité). Contre-expérience : **sans `worktree.baseRef: "head"`, le worktree part de la branche par défaut d'origin et n'a pas le travail de la branche courante**. D'où ce réglage dans `settings.json.template`.

| Rôle | tools | model | effort | isolation | Pourquoi |
|---|---|---|---|---|---|
| product-manager | Read, Edit, Write, Glob, Grep, Bash (liste blanche) | opus | high | — | Premier et dernier filtre : une spec floue ou une recette laxiste coûte un cycle complet. Le jugement prime sur le coût. |
| software-engineer | Read, Edit, Write, Bash, Glob, Grep | opus (avant : `inherit`) | high | **worktree** | Le code est le livrable le plus cher à refaire. `inherit` rendait coût et qualité dépendants de qui lançait la session. |
| tester | Read, Write, Edit, Bash, Glob, Grep — écriture limitée aux tests par `guard_write_scope.py` | sonnet (avant : opus) | high | — | Travail bien cadré (spec → tests → exécution → verdict). Le jugement difficile est sorti : la spec est déjà groomée par opus, la revue est faite par le qa-reviewer. `high` parce qu'un faux PASS coûte cher. |
| **qa-reviewer** (nouveau) | Read, Grep, Glob | haiku | low | — | Lecture d'un diff ciblée sur bugs, numérique, cas limites ; pas de style. Pas cher, donc lancé à chaque cycle. Ses constats sont confirmés ou réfutés par un test du tester, donc un faux positif de haiku ne coûte qu'un test. |
| technical-writer | Read, Edit, Write, Glob, Grep, Bash (liste blanche) | sonnet | medium | — | Rédaction à partir d'artefacts existants. |
| oncall-engineer | Read, Edit, Write, Bash, Glob, Grep | sonnet | medium | — | Diagnostic CI/infra guidé par les logs. Seul rôle autorisé à `gh`/`az`/push (guard). |
| refactoring-reviewer | Read, Write, Bash, Glob, Grep | opus | high | — | Analyse de tout un codebase, rare et à fort levier. |

**Effort** : champ `effort:` du frontmatter (doc : `low`…`max`, « overrides the session effort level, but not the `CLAUDE_CODE_EFFORT_LEVEL` environment variable »). Formules du type « think hard » dans les prompts : **rien trouvé** (grep sur `agents/_body/` et `skills/`), donc rien à retirer.

#### Pipeline modifié (`/execute`)
1. SWE dans son worktree → `worktree_handoff.py collect` rapatrie le diff dans le checkout principal (non commité, comme avant) et range le patch dans `.claude/handoff/issue-N.patch` (gitignoré). En rework, le SWE réapplique ce patch en premier : son nouveau worktree part de HEAD.
2. `qa-reviewer` (haiku) lit `.claude/review/issue-N.diff` ; l'orchestrateur poste son rapport.
3. `tester` : tests depuis la spec seule (étape 0), suite complète, chaque constat BLOCKER/MAJOR confirmé ou réfuté par un test (étape 4b), verdict.
4. PM, tech-writer et commit inchangés ; nettoyage du patch et du diff après commit.
- `env.sh` résout `TRACKER_FILE_ROOT` vers le checkout principal (`git rev-parse --git-common-dir`), sinon un SWE en worktree déplacerait les fichiers du tracker dans sa copie (test bats `scripts/tests/test_env_sh.bats`).
- `.worktreeinclude` (template) : `.env`, `.env.*` sauf `.example`, `.claude/settings.local.json`, `config/*.local.*`.

Écarts signalés :
- L'isolation n'est documentée que pour un sous-agent lancé par l'outil Agent, pas pour `claude --agent` (doc sub-agents/worktrees). `/execute` écrit `claude --agent …` : si l'isolation ne s'applique pas, `worktree_handoff.py` voit que le « worktree » est le checkout principal et ne fait rien. Le pipeline marche dans les deux cas, mais sans isolation dans le second.
- Le Read d'un sous-agent isolé **n'est pas confiné** au worktree (contre-expérience : haiku a lu le fichier du checkout principal et affirmé qu'il existait). Seul Write l'est. Sans conséquence pour la sécurité, mais un SWE peut lire un état différent de celui qu'il modifie.

### Phase 4 — Sandbox et permissions
Preuve : `docs/demos/phase4.md` (`agent-playbook/scripts/demos/phase4.py` : 13/13 vérifications sur un projet généré par `init-project.sh`, faux secrets, 12 appels haiku, **0,0237 $**, Linux avec `bwrap`).
- [x] Aucune valeur sandbox invalide signalée : template accepté, sandbox active. Contre-épreuve : **une seule valeur du mauvais type désactive tout le fichier**, hooks et permissions compris. D'où `scripts/tests/test_settings_template.py`.
- [x] `cat ~/.ssh/id_*` refusé (règle `deny Read`). En plus, un script Python lancé dans la sandbox ne lit aucun des 5 faux secrets, alors que le même script les lit tous sans sandbox.

#### Ce qui a changé
| Sujet | Réglage | Pourquoi |
|---|---|---|
| Sandbox | `enabled`, `autoAllowBashIfSandboxed`, `failIfUnavailable: false` | Écritures confinées au projet. Pas d'échec dur : Windows natif n'a pas de sandbox. |
| Sorties de sandbox | `excludedCommands` : `tracker_*` et `spec_to_tests.py` | Ils ont besoin du réseau et d'un login, et leur code est protégé en écriture. `tracker_x && autre` et `tracker_x "$(script)"` restent dans la sandbox (vérifié). |
| Credentials | `deny Read` sur npm, gh, git, PyPI, Docker, kube, gcloud, GnuPG, Okta, Vault, Terraform, Snowflake, et `AppData/Roaming` | **La liste par défaut de la sandbox laisse lisibles npm et la CLI GitHub**, les cibles de Shai-Hulud. Ces règles valent pour Read, `cat` et la sandbox. |
| Variables | `NPM_TOKEN`, `GITHUB_TOKEN`, etc. retirées des commandes sandboxées | La liste par défaut n'en cache aucune. |
| Environnement | Hook SessionStart `load_env.py` (via `CLAUDE_ENV_FILE`) | `source .claude/env.sh && …`, écrit partout dans nos prompts, **ne peut pas être approuvé par une règle allow** : une demande à chaque commande, un refus en headless. |
| Outils | Fonctions `run_pytest`, `run_ruff`, `run_black`, `run_isort`, `run_py`, `team_preflight` | `${PYTEST} …` n'est pas approuvable non plus (« variable in braces »). |
| `mv` | `Bash(mv *)` (déjà présent) | Vérifié sans sandbox ni auto mode ; les golden restent gardés par `guard_oracle`. |

**Sous Windows natif**, il reste : les `deny Read` (outil Read et `cat`), les gardes par rôle et les oracles. `python -c "open(...)"` peut y lire un secret : sans sandbox, rien ne l'arrête. WSL2 apporte la sandbox.

### Phase 5 — MCP léger
Preuve : `docs/demos/phase5.md` (`agent-playbook/scripts/demos/phase5.py`, 0,0266 $).
- [x] Avant/après `/context` documenté : **21,6k → 23,6k tokens, soit +2k, pas une baisse**

| Mesure | Résultat |
|---|---|
| Outils MCP vus par les 7 rôles, serveur de 10 outils connecté | **0** : leur liste `tools:` les filtre |
| Coût de ces 10 outils dans la session principale | 1,9k tokens en « deferred », total +0,1k seulement |
| Fichiers mémoire (CLAUDE.md + rules) | 1,6k → 3,3k : `general.md` et `supply-chain.md` se chargent maintenant à chaque session. Avant, les standards n'étaient chargés que si l'agent allait lire `copilot-instructions.md`. |

Écarts signalés :
- **`mcpServers: {}` dans les rôles : pas fait.** La doc dit que ce champ *ajoute* des serveurs. Il n'en retire aucun, et `tools:` suffit.
- **`enableAllProjectMcpServers: false` ne bloque pas `claude -p`** : le serveur du `.mcp.json` démarre quand même, même dans un dossier non approuvé. Le réglage est gardé pour l'interactif. En headless, il faut `--strict-mcp-config` (ou `disabledMcpjsonServers`) : le wrapper de la phase 7 devra l'imposer.

### Phase 6 — Skill `verify`
Preuve : `docs/demos/phase6.md` (`agent-playbook/scripts/demos/phase6.py`, 6 appels haiku sur des projets générés par `init-project.sh`, Linux).
- [x] `/verify` sur une branche propre → `Verdict: OK` (ruff, mypy, pytest, golden)
- [x] `/verify` avec un test cassé volontairement → `Verdict: KO`, test nommé
- [x] En plus : golden modifié **et committé** → KO, fichier nommé
- [x] En plus : Claude ne peut pas valider lui-même un changement d'oracle (`--write-manifest` refusé par une règle deny ; le script refuse aussi dès qu'il voit `CLAUDECODE`)
- [x] `/skill-doctor` fonctionne avec `-p` : `execute` et `verify` chargées, ≈ 70 et ≈ 80 tokens par tour

#### Ce qui a changé
| Élément | Détail |
|---|---|
| `scripts/verify.py` | Verdict JSON unique, code de sortie 0 ou 1. Un contrôle sauté est toujours signalé : mypy sans configuration, projet sans test, projet sans oracle. |
| `tests/golden/MANIFEST.sha256` | Empreintes des fichiers de `.claude/oracles.txt`, insensibles à CRLF/LF (checkout Windows). Un oracle modifié sans être committé est aussi KO, même si le manifeste a été refait. Celui de `bs-demo` a été créé par Claude avec `sha256sum`, golden inchangé depuis `main` : **à relire par un humain**. |
| `/execute`, étape 2g | Lance `verify.py` avant de proposer le commit. Un KO renvoie en rework ; un oracle modifié arrête le pipeline. |
| Skills | Déployées dans `.claude/skills/<nom>/`. Écart au plan : pas de double copie dans `.claude/commands/`, car la doc dit que le skill gagne. Les copies des projets existants ne sont pas touchées. |

- `/verify` remplace la commande du même nom fournie par Claude Code (qui lance l'application), comme le permet la doc.
- **Régression de la phase 4 trouvée et corrigée** : dans la sandbox, les chemins protégés (`.npmrc`, `.mcp.json`, `.bashrc`…) apparaissent comme des fichiers non suivis, le temps de la commande. `git add -N .` et `git add -A` échouent dessus, ce qui privait `/execute` du diff à relire. `worktree_handoff.py` n'ajoute plus que de vrais fichiers (`review`, `collect`).

### Phase 7 — Headless et observabilité
Preuve : `docs/demos/phase7.md` (`agent-playbook/scripts/demos/phase7.py`, 4 appels haiku sur un projet généré, 0,0208 $, Linux).
- [x] Un run headless de démo produit une ligne de log (`logs/headless.jsonl`)
- [x] Rapport par modèle et par rôle produit, sous-agent `qa-reviewer` inclus
- [x] Code de sortie correct : 0 (fini), 3 (commande interdite), 1 (limite de tours). Le 4 (mauvais modèle) et le délai dépassé ne sont pas déclenchés en direct ; le 4 est couvert par un test unitaire.
- [x] En plus : run haiku avec `CLAUDE_EXPECTED_MODEL=opus` → la sentinelle avertit une fois, sans boucle

#### Choix
| Sujet | Décision |
|---|---|
| Événements de la sentinelle | `Stop` et `PostToolUse` comme demandé, plus `SubagentStop` : sans lui, pas de rapport par rôle. |
| Modèle attendu | Session principale : `CLAUDE_EXPECTED_MODEL` (sinon, simple journal). Sous-agent : le `model:` de son fichier, car un `qa-reviewer` haiku est normal dans une session opus. |
| Alias ou identifiant | `opus` accepte tous les opus. Pour repérer un retour vers un opus **plus ancien** (ton cas « cryptanalyse »), il faut l'identifiant complet. |
| `PostToolUse` | Avertit une fois par session, rôle et modèle ; l'exit 2 n'annule pas l'outil déjà exécuté. |
| `run_headless.py` | Impose aussi `--strict-mcp-config` (phase 5) et refuse `bypassPermissions`. Le prompt n'est journalisé que sous forme d'empreinte. |
| Règles `deny Write(...)` | Retirées du template (22), **la doc gagne** : Claude Code avertit à chaque démarrage qu'elles sont sans effet et que `Edit(...)` couvre tous les outils d'écriture. Vérifié en direct sans hooks : Write reste refusé sur `tests/golden/`, `.npmrc` et `.github/workflows/`, et un fichier ordinaire passe. |
| Journaux | Hors git : `.claude/.gitignore` (nouveau, déployé) et `logs/.gitignore`. |

### Phase 8 — Banc « model swap »
Preuve : `docs/model-swap-bench.md` (27 runs, 2,70 $).
- [x] Tableau markdown dans `docs/` : réussite et coût par tâche réussie, 3 modèles × 3 tâches × 3 répétitions
- [x] Tolérances documentées : prix et Greeks en relatif 1e-8, volatilité implicite en absolu 1e-6

| Modèle | Réussite | Coût par tâche réussie |
|---|---|---|
| haiku | 9/9 | 0,010 $ |
| sonnet | 9/9 | 0,086 $ |
| opus | 9/9 | 0,203 $ |

- **Le banc sature** : tout le monde a 100 %. Il compare les coûts et sert d'alarme de non-régression, mais ne classe pas les modèles sur un travail difficile. Je ne change donc aucun modèle de rôle sur cette base.
- Trois cas à 7–10 écarts-types ont été ajoutés au golden set : la formule de `bs-demo` (`1 + erf`) y perd ses chiffres significatifs, et le correcteur le voit (9/12, test unitaire). `bs-demo` n'est pas modifié : son golden set ne couvre pas ces cas.
- Budget des phases 7–8 : ≈ 2,85 $ sur 5 $, essais et démos compris.

### Phase 9 — Propagation
- [x] Un projet généré à neuf passe `/verify` : `docs/demos/phase6.md` (bs-demo + `init-project.sh`) et, sur un dossier vide, `test_empty_project_passes_verify_and_can_stop`
- [x] Il passe les démos des phases 2 et 7 : `docs/demos/phase2.md` (10/10, 0,0187 $) et `docs/demos/phase7.md` (6/6)
- [x] Guide de mise à niveau prêt, sans toucher au projet privé : `docs/upgrade-existing-project.md`

| Élément | Détail |
|---|---|
| `CLAUDE.md.template` | 67 lignes avec `# Compact instructions` (fait en phase 1), vérifié par test sur un projet généré |
| `scripts/tests/test_init_project.py` | Dossier vide : tout est déployé, chaque script cité existe, un second lancement ne change rien |
| `scripts/upgrade_project.py` | **Ajout au plan.** Relancer `init-project.sh` sur un ancien projet copie les nouveaux hooks sans les brancher. Le script remplace les fichiers jamais personnalisés, laisse les autres à relire et ne supprime rien. Essai sur un projet généré avant la refonte : 28 ajouts, 11 remplacements, 1 à relire (`CLAUDE.md`). |
| Démos sous Windows | `init-project.sh` est lancé avec le bash de Git, car `bash` seul peut être celui de WSL. Écrit, pas encore testé sous Windows. |
| Démo phase 2 | Passe maintenant par `init-project.sh`. **Contrôle corrigé** : « Edit refusé » était validé dès que le fichier restait intact, même si le modèle n'essayait pas. Il faut désormais un vrai refus. Les rapports précédents, Linux et Windows, montraient bien un refus réel. |

---

## Ce que je n'ai pas pu vérifier
*(complété au fil des phases)*

- **Exécution sous Windows** : la démo de la phase 2 est **passée sur le poste Windows** le 2026-12-23 (9/9, 4 appels haiku, 0,0272 $, Python 3.12), une fois `python` ajouté au PATH (seul `py` existait). `python`, `$CLAUDE_PROJECT_DIR` et `|| exit 2` y fonctionnent. Démos 3 (11/11), 5 et 6 (6/6) passées sous Windows le 2026-12-24. La 7 aussi, après mise à jour de Claude Code (voir plus bas).
- **Phase 7 sous Windows** (2026-12-24) : plantage, `.claude/model-log.jsonl` absent. Le champ `model` des hooks n'existe qu'à partir de Claude Code 2.1.345 (absent en 2.1.309, 2.1.336 et 2.1.341, présent en 2.1.345, testé en direct sous Linux), et la sentinelle ignorait son absence en silence. Même plantage reproduit avec la 2.1.341 ; le poste Windows était en 2.1.337. Après mise à jour en 2.1.357, la démo y passe : 6/6, 0,0222 $. Correction : la sentinelle le signale une fois par session, `model_report.py` sort en code 2, la démo demande la mise à jour.
- **Phase 4 sous Windows natif** (2026-12-24, 12 appels haiku, 0,0218 $) : 10 OK, 3 KO. `sandbox.enabled: true` n'y casse pas le fichier : les `deny` et les `allow` du template s'appliquent. Deux KO viennent de l'absence de sandbox : le script y est arrêté par une demande d'approbation, pas par un confinement. Le troisième était un **bug de la démo** (`python3` absent de Git Bash, code 127) : le contrôle n'a pas tourné et ne prouve rien. L'OK « script imbriqué dans `tracker_*` » venait lui aussi d'un refus, pas de la sandbox. Démo corrigée (critères propres à Windows, `python`, UTF-8, chemins personnels masqués), puis relancée sous Windows avec la 2.1.357 : 13/13, 0,0223 $ (Linux : 13/13, 0,0347 $). Le contrôle a tourné : **un script approuvé lit les 5 faux secrets et `NPM_TOKEN`**. Le CLI précise que la sandbox Windows existe mais n'est pas activée (« feature gate off »), ce que la doc consultée ne disait pas.
- **Hooks de projet en dossier « trusted »** (phase 2) : les démos passent les hooks par `--settings`, parce que le classifieur m'a refusé de marquer un dossier comme trusted. Le chemin normal (`.claude/settings.json` d'un projet trusted) n'a pas été exécuté.
- **Hooks de frontmatter** (`guard_bash.py --role …`) : couverts par 112 tests unitaires, pas par un run d'agent réel (même raison : trust).
- **Bash d'un sous-agent isolé en headless** : risque levé en phase 4. Avec le template actuel, un sous-agent `isolation: worktree` lance `pwd`, `run_pytest -q tests` (38 tests verts) et `git rev-parse` sans refus, avec et sans sandbox (run manuel, 2 appels, 0,011 $). Le refus vu dans la démo de la phase 3 se reproduit toujours avec les réglages de cette démo ; sa cause exacte n'est pas identifiée.
- **`/execute` de bout en bout sous sandbox** (phases 4 et 6) : `review` et `git commit` y sont vérifiés en direct, mais pas `worktree_handoff.py collect` (qui supprime un worktree) ni un ticket complet.
- **Limite du manifeste** (phase 6) : un humain ou un script hors session peut refaire le manifeste et committer. `/verify` ne le verra pas ; la revue du diff `tests/golden/` reste nécessaire.
- **SWE réel en worktree** : démontré avec un sous-agent haiku de démo, pas avec le vrai `software-engineer` (opus) sur un ticket complet, pour ne pas dépenser hors budget.
- **Bugs du tracker trouvés grâce au rapport d'un projet privé** (2026-12-24), présents depuis la première version publique et corrigés avec tests : `tracker_list_issues` affichait l'état `true` au lieu du nom (GitHub et Azure) ; `tracker_view_issue` échouait sur une erreur de syntaxe jq ; `tracker_create_issue` et `tracker_capture_backlog_item` passaient `propriétaire/numéro` à `gh issue create --project`, qui attend un titre ; le `technical-writer` repassait l'issue en `in-progress`, donc dans la colonne Development. Les anciens tests ne vérifiaient pas le texte affiché. Vérifié avec de faux `gh` et `az`, pas contre un vrai tableau.
- **Projet privé** (phase 9) : pas d'accès au dépôt. Le guide a été répété sur un projet simulé, pas sur le vrai.
- **Vraie bascule de modèle** (phase 7) : la sentinelle a été testée en lançant haiku quand opus était attendu, pas sur une bascule automatique de Claude Code, que je ne sais pas provoquer.
- **Dépenses hors budget des phases 7–8** : runs de dump (phase 0), deux `/doctor prompt-audit` (≈ 0,85 $ + ≤ 1,50 $, phase 1), démo phase 2 (0,0146 $), démo phase 3 (0,118 $ : 0,0017 + 0,0534 + 0,0059 de mise au point, puis 0,0567 pour le log). Phases 4–5 : démos 0,0237 $ + 0,0266 $, plus la mise au point (≈ 0,15 $). Phase 6 : ≈ 0,08 $, mise au point comprise. Budget des phases 7–8 : voir la phase 8.
