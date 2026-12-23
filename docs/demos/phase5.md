# Démo Phase 5 — MCP léger

Généré par `agent-playbook/scripts/demos/phase5.py` sur `linux` (modèle `haiku`, coût total 0.0266 $).

## Outils MCP vus par chaque rôle (serveur démo connecté, 10 outils)

| Session | Serveur | Outils MCP visibles |
|---|---|---|
| `oncall-engineer` | connected | 0 |
| `product-manager` | connected | 0 |
| `qa-reviewer` | connected | 0 |
| `refactoring-reviewer` | connected | 0 |
| `software-engineer` | connected | 0 |
| `technical-writer` | connected | 0 |
| `tester` | connected | 0 |

## Ce qui bloque un serveur de `.mcp.json` avec `claude -p` (dossier non approuvé)

| Réglage | Serveur | Outils MCP visibles |
|---|---|---|
| `enableAllProjectMcpServers: false` (template) | connected | 10 |
| `disabledMcpjsonServers: ["demo"]` | absent | 0 |
| `--strict-mcp-config` | absent | 0 |

## `/context` au démarrage de la session principale (tokens)

| Catégorie | Avant le rollout | Projet actuel | Projet actuel + `.mcp.json` de 10 outils |
|---|---|---|---|
| Total | 21.6k | 23.6k | 23.7k |
| System prompt | 2.6k | 2.6k | 2.6k |
| System tools | 13k | 13.3k | 13.3k |
| System tools (deferred) | 13.3k | 13.6k | 13.6k |
| Custom agents | 494 | 582 | 582 |
| Memory files | 1.6k | 3.3k | 3.3k |
| Skills | 2.2k | 2.2k | 2.2k |
| Messages | 1.6k | 1.6k | 1.8k |
| Free space | 945.4k | 943.4k | 943.3k |
| Autocompact buffer | 33k | 33k | 33k |
| MCP tools (deferred) | – | – | 1.9k |
