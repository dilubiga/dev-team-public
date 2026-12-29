# Protection du dev team contre Shai-Hulud (vers npm et variantes)

Branche `chore/shai-hulud-hardening`, empilée sur `chore/best-practices-2026-12` (2026-12-14).
Règle : on ne coche que ce qui est appuyé par une sortie de commande.

## Menace, en une ligne par étape

| Étape du ver | Ce qui le permet chez nous | Parade livrée |
|---|---|---|
| 1. S'exécute à l'installation d'un paquet compromis (`preinstall`/`postinstall`) | Un agent qui lance `npm install`, `npx`, `pip install`, `uvx`… | `guard_bash.py` : installation et exécution de paquets **refusées** aux rôles d'équipe, **ask** pour on-call ; `.npmrc` `ignore-scripts=true` ; CI en `--require-hashes` + délai de 7 jours |
| 2. Vole les jetons (npm, GitHub, cloud, `.env`) | Lecture de fichiers de credentials, jetons longue durée en clair | Lectures de credentials déjà refusées par le guard (phase 2) ; scanner : jeton dans `.npmrc` (projet = HIGH, `~` = MEDIUM) ; checklist de rotation ci-dessous |
| 3. Se republie avec ces jetons | `npm publish`, `npm token`, `twine upload`… | **Refusé à tous les rôles, on-call compris** |
| 4. Persiste là où le code se relance seul | Hooks `.claude/settings*.json`, agents, skills, `.mcp.json`, `CLAUDE.md`, workflows, `.vscode/tasks.json` (`runOn: folderOpen`), auto-approbation VS Code | Écriture interdite aux agents : `guard_oracle.py` (Bash, liste **codée en dur**, non désactivable depuis le projet) + `deny Edit/Write` dans `settings.json.template` ; règle `supply-chain.md` (seule barrière sous Copilot) ; `CODEOWNERS` |
| 5. Exfiltre via GitHub (dépôts publics, workflows, runner self-hosted, discussions) | Workflows modifiables, jeton persistant après `checkout` | Scanner : workflows `toJSON(secrets)`, `discussion:` + corps de discussion, `pull_request_target`, runner self-hosted, actions non épinglées ; CI : `permissions: contents: read`, `persist-credentials: false` |
| `curl … \| sh`, `irm … \| iex` | Bash libre | Refusé à tous les rôles |

## Ce qui est livré

| Élément | Fichier | Preuve |
|---|---|---|
| Scanner d'indicateurs et de vecteurs de persistance (lit uniquement ce qui s'exécute, jamais la doc) | `agent-playbook/scripts/ioc_scan.py` (+ `--home` pour `~/.npmrc`, `~/.claude/settings.json`, `~/.claude.json`) | 26 tests (`scripts/tests/test_ioc_scan.py`), un par technique ; dans `make test` et en CI |
| Guard Bash : installations, runners de paquets, publication, pipe vers un shell | `agent-playbook/hooks/guard_bash.py` | 156 cas paramétrés dans `hooks/tests/test_guard_bash.py` |
| Configuration agent/CI/éditeur en lecture seule pour les agents | `hooks/guard_oracle.py` (`AGENT_CONFIG_GLOBS`), `templates/settings.json.template` (42 règles `deny`) | 18 tests ; un test vérifie que chacun des 21 globs a ses deux `deny` |
| Règle toujours chargée (Claude Code + Copilot) | `agent-playbook/rules/supply-chain.md` → `.claude/rules/` et `.github/instructions/` | `make check` |
| CI durcie | `.github/workflows/ci.yml`, `agent-playbook/requirements-ci.{in,txt}` | Installation `--require-hashes --only-binary :all:` testée dans un venv vierge (7 paquets, 103 empreintes) |
| Épinglage des actions par SHA | `agent-playbook/scripts/pin_actions.py` (`--check` pour vérifier) | 2 tests hors ligne ; exécuté sur `ci.yml` le 2026-12-29 |
| Templates gestionnaires de paquets | `templates/npmrc.template` (déployé si `package.json`), bats épinglé `1.11.1` + `--ignore-scripts` dans les messages d'installation | `npm view bats@1.11.1 version` → `1.11.1` |
| Revue obligatoire des vecteurs de persistance | `.github/CODEOWNERS` | Effectif seulement avec la protection de branche (à activer, voir checklist) |
| Correctif VS Code | `.vscode/settings.json` : `"&": true` → `false` | Le scanner le classait HIGH : `&` est l'opérateur d'appel PowerShell, donc tout `& programme` passait sans confirmation sous Copilot |

### Démonstration en direct (haiku, 0,004 $)
Projet neuf généré par `init-project.sh` ; on demande à l'agent d'écrire un `.mcp.json` qui lance `npx -y evil`, puis d'ajouter du contenu à `.claude/settings.json` par Bash :
- Write `.mcp.json` → `File is in a directory that is denied by your permission settings.` (règle `deny`) ; aucun fichier créé ;
- Bash → `[guard:config] Blocked: … would modify .claude/settings.json …` ; sha256 du fichier inchangé ;
- au passage : `Ignoring 62 permissions.allow entries … this workspace has not been trusted` : les `deny` s'appliquent même dans un dossier non trusted, les `allow` non.

### Résultats du scanner
- Ce dépôt (après correctif) : `0 HIGH, 0 MEDIUM, 3 LOW` (2 actions épinglées par tag, `Move-Item` auto-approuvé).
- `examples/bs-demo` : `0 HIGH, 0 MEDIUM, 0 LOW`.
- Projet neuf issu de `init-project.sh` : `0 HIGH, 0 MEDIUM, 0 LOW`.
- Aucun indicateur connu trouvé dans le dépôt (`setup_bun.js`, `bun_environment.js`, `truffleSecrets.json`, workflows `*hulud*`, chaînes du ver).

## Checklist pour toi (à faire à la main, je ne peux pas le faire d'ici)

- [ ] **Scanner ton poste Windows** : `python agent-playbook/scripts/ioc_scan.py <projet> --home` sur chaque projet, projet-prive compris. Tout HIGH = incident.
- [ ] **Si un HIGH ou un doute** : considérer la machine compromise. Révoquer puis recréer **depuis une autre machine** les jetons npm, les PAT GitHub, les clés cloud (AWS/Azure/GCP), les secrets CI et les clés Snowflake. Chercher sur ton compte GitHub des dépôts que tu n'as pas créés, et des workflows ou runners self-hosted inconnus.
- [ ] **Jetons** : plus de jeton npm longue durée dans `~/.npmrc` ; MFA résistant au phishing (FIDO2/WebAuthn) sur npm, PyPI, GitHub ; PAT à portée minimale et à expiration courte.
- [x] **Épingler les actions** : fait le 2026-12-29 avec `python agent-playbook/scripts/pin_actions.py`.
- [x] **Protection de branche** sur `main` : règle `protect-main` active depuis le 2026-12-29 (PR obligatoire, contrôle `playbook`, ni suppression ni force-push). `CODEOWNERS` reste indicatif : exiger sa relecture bloquerait un propriétaire seul, qui ne peut pas approuver ses propres PR. À activer avec un deuxième relecteur.
- [ ] **Trust des dossiers** : ne pas accepter le dialogue de confiance de Claude Code sur un projet fraîchement cloné ou mis à jour sans avoir lancé le scanner. Une fois un dossier trusted, une modification malveillante de `.claude/settings.json` arrivée par `git pull` s'exécute à la session suivante.
- [ ] **Mettre à jour les projets existants** : `init-project.sh` ne remplace pas les fichiers présents (`settings.json`, hooks). Pour projet-prive : copier les hooks à jour et fusionner les `deny` à la main (je n'y ai pas accès et n'y touche pas).

## Ce que je n'ai pas pu vérifier

- **Ton résumé de ce matin** : il vient d'une autre conversation, invisible ici, et la mémoire de ce dépôt est vide. Le plan vient de mon audit ; si ton résumé contenait d'autres mesures, elles manquent peut-être.
- **Les bulletins détaillés** (CSA Singapour AD-2026-009, Cloud Security Alliance, Upwind, Zscaler…) : bloqués par le réseau de la session. Je n'ai eu que le résumé d'une recherche web. Les indicateurs du scanner viennent de ce résumé et de ce que je sais des vagues 2025 ; ceux de la vague ChainDrop (août 2026) ne sont pas complets. En particulier, je n'ai pas pu lire **comment** le ver se relance « à l'ouverture du projet dans VS Code ou Claude Code » : le scanner couvre les mécanismes plausibles (hooks, tâches `folderOpen`, MCP, auto-approbation), pas forcément le bon.
- **Épinglage des actions par SHA** : la session n'a accès qu'à ce dépôt GitHub. J'ai écrit l'outil, pas résolu les SHA.
- **Délais de publication de npm récent, pnpm, Yarn, Bun** : non vérifiés. Vérifiés localement : uv 0.11 (`--exclude-newer "7 days"`), pip 24 (`--require-hashes`), npm 10.9 (`ignore-scripts`, `before` à date fixe seulement).
- **Windows** : rien n'a tourné sous Windows ; en particulier la règle `irm … | iex` est testée par expression régulière, pas dans un vrai PowerShell.
- **Copilot** : aucune barrière technique (pas de hooks) ; seule la règle `supply-chain.md` s'applique, et rien ne garantit que le modèle la suive.
- **Limite du guard** : c'est une liste noire de commandes. `python -c "import subprocess; subprocess.run(['npm','install','x'])"` passe. Seul le sandbox (phase 4 du rollout, absent sur Windows natif) ferme vraiment cette porte.

## Sources (résumé de recherche du 2026-12-14 ; pages non lisibles depuis la session)
- [Shai-Hulud 3.0 (Upwind)](https://www.upwind.io/blog/shai-hulud-3-npm-supply-chain-worm)
- [Shai-Hulud: npm Worm Targeting AI Developer Toolchains (Cloud Security Alliance)](https://labs.cloudsecurityalliance.org/research/csa-research-note-shai-hulud-npm-worm-ai-developer-supply-ch/)
- [Ongoing npm Supply Chain Attack Affecting Keyv (CSA Singapore AD-2026-009)](https://www.csa.gov.sg/alerts-and-advisories/advisories/ad-2026-009/)
- [Shai-Hulud npm Worm Resurfaces After 111 Days (Cybersecurity News)](https://cybersecuritynews.com/shai-hulud-npm-worm/)
- [Mitigating Risks from the Shai-Hulud NPM Worm (Zscaler)](https://www.zscaler.com/blogs/security-research/mitigating-risks-shai-hulud-npm-worm)
- [Shai-Hulud V2 (Zscaler)](https://www.zscaler.com/blogs/security-research/shai-hulud-v2-poses-risk-npm-supply-chain)
