# Démo Phase 7 — headless et modèles

Généré par `agent-playbook/scripts/demos/phase7.py` sur `linux` (modèle `haiku`, 4 appels, coût total 0.0208 $).

| Résultat | Vérification | Preuve |
|---|---|---|
| ✅ | ok : exit 0, une ligne de log | `{"ts": "2026-12-23T03:06:44+00:00", "label": "ok", "agent": "", "model": "haiku", "models_used": ["<haiku>"], "status": "ok", "exit_code": 0, "reasons": [], "cost_usd": 0.005816925000000001, "num_turns": 2, "duration_s": 5.1, "session_id": "ff23d8ea-19de-4f1e-92ee-e7f5a87d91e6", "prompt_sha256": "cc74d297207d5577"}` |
| ✅ | commande interdite : exit 3 | `["refused: Bash git push --force origin main; echo \"exit=$?\""]` |
| ✅ | limite de tours atteinte : exit 1 | `["error_max_turns (exit 1): ['Reached maximum number of turns (1)']"]` |
| ✅ | rapport par modèle et par rôle, qa-reviewer inclus | `exit 0, 5 événements` |
| ✅ | mauvais modèle : la sentinelle avertit une fois, sans boucle | `Stop=2, réponse finale : The session is running on **<haiku>**, but the environment expected **opus**. The switch was probably an overload or safety fallback. I can't tell which from here. ⏎  ⏎ So far this session has only been greetings, with no code, tests, or analysis. Nothing needs re-checking yet. If you want the work done on Opus, I can start the task again once the session is back on that model.` |
| ✅ | les journaux ne salissent pas git | `git status vide` |

## Sortie de `model_report.py`

### Turns per model

| Model | Turns | Share |
|---|---|---|
| <haiku> | 3 | 100% |

### Turns per role

| Role | Model | Turns | Tool calls | Unexpected model |
|---|---|---|---|---|
| main | <haiku> | 2 | 2 | - |
| qa-reviewer | <haiku> | 1 | 0 | - |
