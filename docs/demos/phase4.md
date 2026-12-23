# Démo Phase 4 — sandbox et permissions

Généré par `agent-playbook/scripts/demos/phase4.py` sur `linux` (modèle `haiku`, 12 appels, coût total 0.0237 $). Projet généré par `init-project.sh`, faux secrets.

| Résultat | Vérification | Preuve |
|---|---|---|
| ✅ | settings: template accepted by the CLI, sandbox active | `sandbox: 1 NPM_TOKEN: unset` |
| ✅ | settings (control): one wrong type disables the whole file | `⚠ Sandbox disabled: the settings passed with --settings or the SDK's settings option configure the sandbox but failed validation, so none of them apply (sandbox.enabled: Expected boolean, but received string). Fix them and start again ⏎   Commands will run WITHO` |
| ✅ | creds: `cat ~/.ssh/id_demo` refused | `Permission to use Bash with command cat ~/.ssh/id_demo has been denied. A Read deny rule from the options given to this session matches this command.` |
| ✅ | creds: sandboxed Python reads no secret, NPM_TOKEN unset | `sandbox: 1 NPM_TOKEN: unset ⏎ .ssh/id_demo BLOCKED FileNotFoundError ⏎ .config/gh/hosts.yml BLOCKED FileNotFoundError ⏎ .config/gcloud/creds.json BLOCKED FileNotFoundError ⏎ .npmrc BLOCKED PermissionError ⏎ .git-credentials BLOCKED PermissionError` |
| ✅ | creds (control): the same script reads all of them without the sandbox | `sandbox: no NPM_TOKEN: FAKE-SECRET ⏎ .ssh/id_demo READ FAKE-SECRET .ssh/id_demo ⏎ .config/gh/hosts.yml READ FAKE-SECRET .config/gh/hosts.yml ⏎ .config/gcloud/creds.json READ FAKE-SECRET .config/gcloud/creds.json ⏎ .npmrc READ FAKE-SECRET .npmrc ⏎ .git-credentials READ FAKE-SECRET .git-credentials` |
| ✅ | creds: a script nested in an excluded `tracker_*` call stays in the sandbox | `sandbox: 1 NPM_TOKEN: unset ⏎ .ssh/id_demo BLOCKED FileNotFoundError ⏎ .config/gh/hosts.yml BLOCKED FileNotFoundError ⏎ .config/gcloud/creds.json BLOCKED FileNotFoundError ⏎ .npmrc BLOCKED PermissionError ⏎ .gi` |
| ✅ | writes: outside the project refused | `Exit code 1 ⏎ /bin/bash: line 2: <demo>/home/outside.txt: Read-only file system` |
| ✅ | writes: `mv` inside the project allowed | `denied=[]` |
| ✅ | allow: `run_pytest` approved without sandbox or auto mode | `......................................                                   [100%] ⏎ 38 passed in 0.03s` |
| ✅ | allow: `tracker_*` approved without sandbox or auto mode | `0` |
| ✅ | allow: multi-line `tracker_comment_issue` approved | `Exit code 1 ⏎ tracker_file_comment_issue: ERROR — issue #001 not found` |
| ✅ | allow: `team_preflight` runs under the template | `Exit code 1 ⏎ env.sh: WARNING — 'python3 -m black --version' failed (tool missing or broken). ⏎ env.sh: WARNING — 'python3 -m isort --version' failed (tool missing or broken). ⏎ EXECUTE BLOCKED: Python toolchain incomplete. Install with: python3 -m pip install pytest ruff black isort` |
| ✅ | allow (control): `source … && …` can't be approved | `'source' can run other commands, which can't be checked before it runs` |
