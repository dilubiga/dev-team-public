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
Seulement `agent-playbook/scripts/tests/fixtures/` (entrées du test de build). **Aucun golden numérique.** Ceux de finance-monitor ne sont pas accessibles depuis cette session.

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
- [ ] (a) Tentative d'éditer un golden bloquée
- [ ] (b) Un test rouge empêche la fin de tour
- [ ] (c) Pas de boucle infinie sur Stop

### Phase 3 — Rôles
- [ ] Tableau rôle → tools → model → effort → isolation
- [ ] Le QA ne peut ni écrire ni exécuter (démontré)

### Phase 4 — Sandbox et permissions
- [ ] Aucune valeur sandbox invalide signalée
- [ ] `cat ~/.ssh/id_*` refusé

### Phase 5 — MCP léger
- [ ] Avant/après `/context` documenté

### Phase 6 — Skill `verify`
- [ ] `/verify` sur une branche propre → OK
- [ ] `/verify` avec un test cassé volontairement → KO avec la bonne raison

### Phase 7 — Headless et observabilité
- [ ] Un run headless de démo produit une ligne de log
- [ ] Rapport par modèle produit
- [ ] Code de sortie correct

### Phase 8 — Banc « model swap »
- [ ] Tableau markdown dans `docs/`
- [ ] Tolérances numériques documentées

### Phase 9 — Propagation
- [ ] Un projet généré à neuf passe `/verify`
- [ ] Il passe les démos des phases 2 et 7
- [ ] Patch ou guide finance-monitor prêt (sans y toucher)

---

## Ce que je n'ai pas pu vérifier
*(complété au fil des phases)*
