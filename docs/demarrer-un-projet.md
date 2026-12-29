# Démarrer un projet avec l'équipe d'agents

Ce guide part d'un dossier vide et va jusqu'au premier commit fait par l'équipe. Il suppose que tu n'as jamais utilisé Claude Code. Compte environ une heure.

**L'idée :** pense à une petite équipe de développement. Tu es le client. Tu écris ce que tu veux dans un ticket, l'équipe fait le travail, et tu donnes ton accord à deux moments : sur les tests, puis sur le résultat.

| Rôle | Ce qu'il fait |
|---|---|
| `product-manager` | Transforme ton ticket en spécification précise, puis accepte ou refuse le résultat |
| `tester` | Écrit les tests avant le code, puis donne le verdict |
| `software-engineer` | Écrit le code |
| `qa-reviewer` | Relit le code, sans pouvoir le modifier |
| `technical-writer` | Écrit la documentation |
| `oncall-engineer`, `refactoring-reviewer` | Seulement sur demande : dépannage, relecture de vieux code |

**Mots utiles**
- **Terminal** : la fenêtre où tu tapes des commandes. Sous Windows, utilise **Git Bash**, pas PowerShell.
- **Dépôt** : un dossier dont `git` garde l'historique.
- **Commit** : une photo du projet que tu peux retrouver plus tard.
- **Environnement virtuel** (`.venv`) : les outils Python de ce projet, séparés du reste de ton ordinateur.

> **Ce qui a été essayé :** un ticket complet sous Linux. Les commandes Windows ci-dessous n'ont pas encore été essayées avec un ticket complet.

---

## Étape 1. Installer les outils (une seule fois par ordinateur)

| Outil | Ubuntu, Debian | Windows |
|---|---|---|
| Git | `sudo apt install git` | [git-scm.com](https://git-scm.com/downloads), qui installe aussi Git Bash |
| Python 3.10 ou plus | `sudo apt install python3 python3-venv` | [python.org](https://www.python.org/downloads/), en cochant « Add python.exe to PATH » |
| Claude Code | voir la [page d'installation](https://code.claude.com/docs/en/setup) | même page |

L'application Claude pour ordinateur ne suffit pas : il faut la commande `claude`. Il te faut aussi un compte Claude qui donne accès à Claude Code.

Vérifie dans un **nouveau** terminal :

```bash
git --version
python3 --version    # Windows : python --version
claude --version     # 2.1.345 ou plus
```

Si `git` ne te connaît pas encore, dis-lui qui signe tes commits. Cette adresse sera visible si tu publies le projet : GitHub en fournit une anonyme, dans Settings → Emails.

```bash
git config --global user.name "Ton nom"
git config --global user.email "ton-adresse"
```

Installe ensuite **superpowers**, un complément dont l'équipe a besoin. Tape `claude`, connecte-toi si on te le demande, puis :

```
/plugin install superpowers@claude-plugins-official
```

Choisis l'installation pour toi (« user »). Tape `/exit` pour sortir.

## Étape 2. Récupérer l'équipe (une seule fois)

```bash
cd ~
git clone https://github.com/dilubiga/dev-team-public.git
```

Ce dossier est la boîte à outils. Ton projet sera **ailleurs**, dans son propre dossier.

## Étape 3. Créer le projet

La commande a besoin de **deux informations**, séparées par une espace :

| | Exemple | Ce que c'est |
|---|---|---|
| 1 | `~/mon-projet` | Le dossier à créer. **Tu inventes le nom**, sans espace ni accent |
| 2 | `quant-finance` | Le genre de projet. **Tu choisis un mot dans la liste ci-dessous.** Il ne fait pas partie du nom |

Le genre dit à l'équipe quoi vérifier. Le script copie ces exigences dans la section `## QA Standards` de `CLAUDE.md`.

| Mot | Pour quel projet | Ce que l'équipe vérifie, par exemple |
|---|---|---|
| `quant-finance` | Calculs financiers | Précision des nombres, valeurs de référence |
| `web-app` | Site web, API | Réponses HTTP, données saisies, sécurité |
| `cli-tool` | Outil en ligne de commande | Aide, messages d'erreur, codes de sortie |
| `data-pipeline` | Traitement de données | Schémas, lignes perdues, valeurs manquantes |

Ce guide crée un petit projet de calcul financier :

```bash
bash ~/dev-team-public/agent-playbook/scripts/init-project.sh ~/mon-projet quant-finance
cd ~/mon-projet
```

Pour un site de recettes, ce serait `~/mes-recettes web-app`, puis `cd ~/mes-recettes`.

Précise toujours le genre : sans lui, le script prend `quant-finance`. Si tu t'es trompé, remplace la section `## QA Standards` de `CLAUDE.md` par celle du bon fichier, dans `.claude/templates/qa-standards/`. Relancer le script ne la change pas.

**Tu dois voir** `Done. Your agent team is ready.` à la fin. Vérifie avec `ls -A` : il y a `.claude`, `CLAUDE.md`, `_docs` et `tracker`.

## Étape 4. Préparer Python

```bash
cp ~/dev-team-public/agent-playbook/templates/python-starter/pyproject.toml pyproject.toml
cp ~/dev-team-public/agent-playbook/templates/python-starter/gitignore .gitignore

python3 -m venv .venv            # Windows : python -m venv .venv
source .venv/bin/activate        # Windows : source .venv/Scripts/activate
python -m pip install pytest ruff black isort mypy
```

Ton terminal affiche maintenant `(.venv)` au début de la ligne. L'équipe trouve `.venv` toute seule. Pour **tes propres** commandes Python, refais `source …/activate` dans chaque nouveau terminal.

Ouvre `pyproject.toml` et remplace `my-project` par le nom de ton projet. Crée ensuite deux petits fichiers, avec ton éditeur. Dans les noms de dossiers Python, on écrit `_` au lieu de `-`.

`src/mon_projet/__init__.py` :

<!-- file: src/mon_projet/__init__.py -->
```python
"""Mon projet."""
```

`tests/test_depart.py` :

<!-- file: tests/test_depart.py -->
```python
"""Le projet démarre avec un test vert."""

import mon_projet


def test_package__import__works() -> None:
    assert mon_projet.__doc__
```

## Étape 5. Décrire le projet à l'équipe

Ouvre `CLAUDE.md`. Tous les agents le lisent : c'est leur dossier d'accueil. Remplis surtout :

- **Le titre et `Overview`** : ce que fait le projet, pour qui, en deux ou trois phrases.
- **`Tech Stack`** : par exemple « Python 3.12, polars ».
- **`Architecture`** : par exemple « `src/mon_projet/` : le code; `tests/` : les tests ».
- **`Non-obvious Conventions`** : ce qu'on ne devine pas en lisant le code. « Les taux sont continus », « les montants sont en dollars canadiens ».

**N'y mets jamais** de mot de passe, de clé ni de donnée personnelle.

Dans `## Agent Configuration`, remplace les lignes `batch_size` et `execute_budget_usd`, et ajoute la dernière. C'est un réglage prudent pour commencer :

```
batch_size: 1
execute_budget_usd: 10
role_budget_usd: product-manager=2, software-engineer=4, tester=2, technical-writer=1
```

- `batch_size` : combien de tickets l'équipe prend à la fois.
- `execute_budget_usd` : le maximum qu'un lancement peut dépenser pour les agents.
- `role_budget_usd` : le maximum par agent. Un agent ne démarre que si son maximum tient dans ce qui reste.

Avec un abonnement Claude, ces dollars sont une estimation de ton quota, pas une facture. La conversation principale n'est pas comptée dans ce budget : surveille-la avec `/cost`.

## Étape 6. Vérifier, puis faire le premier commit

```bash
source .claude/env.sh
team_preflight
dev_team verify.py
```

**Tu dois voir** `Toolchain OK`, puis `"verdict": "OK"`. Sinon, va à la section [Problèmes courants](#problèmes-courants).

```bash
git init -b main
git add -A
git status --short
```

Lis la liste : pas de `.venv/` ni de `.env`. Puis :

```bash
git commit -m "Projet et équipe d'agents"
```

## Étape 7. Écrire le premier ticket

```bash
cp .claude/templates/task.todo.md tracker/001-addition.todo.md
```

Ouvre `tracker/001-addition.todo.md` et remplis le haut. **Commence petit** : une seule fonction. Un bon ticket dit ce qu'on veut, comment on saura que c'est réussi, et ce qui n'est pas demandé.

```markdown
# Task: Calculer un intérêt composé

## Raw Description
Ajouter une fonction publique `interet_compose(capital: float, taux: float, annees: float) -> float`
dans `src/mon_projet/interets.py`. Elle rend `capital * (1 + taux) ** annees`.

C'est réussi si :
- 1000 à 5 % pendant 2 ans donne 1102.50 (tolérance 1e-9);
- 0 année rend le capital;
- un capital négatif lève une `ValueError`.

Pas demandé : l'interface, les versements réguliers.

## Priority
high
```

> **Astuce :** donne des exemples **variés**. Lors de notre essai, tous les exemples utilisaient une durée de 1 an, et une formule fausse passait les tests.

## Étape 8. Lancer l'équipe

Dans le dossier du projet :

```bash
claude
```

La première fois, Claude demande si tu fais confiance à ce dossier. **Accepte** : c'est ton projet. Sans cela, les protections de l'équipe ne démarrent pas. Tape ensuite :

```
/execute
```

**Avec l'application Claude :** ouvre l'onglet **Code**, choisis le dossier de ton projet, puis tape `/execute`. L'onglet de discussion ordinaire ne convient pas. La commande `claude` de l'étape 1 reste nécessaire : elle lance les agents. L'essai complet a été fait dans le terminal; l'application n'a pas encore été essayée. Pour un premier projet, préfère le terminal.

### Ce qui va se passer

| Moment | Ce que tu vois | Ce que tu fais |
|---|---|---|
| Ouverture du budget | `dev_team batch.py start` | Vérifie le montant, puis accepte |
| Chaque agent | `dev_team run_headless.py --agent …` | Accepte. Il travaille quelques minutes, parfois sans rien afficher |
| Question sur le ticket | Des questions numérotées | Réponds simplement |
| **Accord nº 1 : les tests** | `EXECUTE WAITING: acceptance tests…` | Lis `tests/acceptance/issue_1.py`. Réponds `yes`, ou dis ce qui manque |
| Code, relecture, verdict | `SWE COMPLETE`, puis `QA PASS` | Rien. Après un `QA FAIL`, le développeur corrige |
| **Accord nº 2 : le résultat** | Le verdict et tous les changements | Lis-les. Réponds `yes` pour faire le commit |

**Pour lire les tests sans être expert :** retrouves-tu chaque exemple de ton ticket? Demande-toi ensuite : « si la formule était fausse, un de ces tests le verrait-il? »

**Quand Claude demande une permission**, lis la commande. Refuse si elle supprime des fichiers, envoie du code (`git push`) ou installe quelque chose que tu n'as pas demandé. Un refus ne casse rien.

**Où va ton code?** L'équipe ne publie rien : elle s'arrête au commit, sur ton ordinateur. Mais ce que les agents lisent est envoyé à Claude pour être traité. Garde donc les données confidentielles hors du dossier.

## Étape 9. Vérifier et continuer

```bash
git log --oneline
python -m pytest -q
```

Pour la suite, écris `tracker/002-….todo.md` et relance `/execute`. L'état d'un ticket se lit dans le nom de son fichier :

| Nom | État |
|---|---|
| `.todo.md` | À préparer |
| `.groomed.md` | Spécification prête |
| `.in-progress.md` | En cours |
| dans `tracker/done/` | Terminé |

Pour arrêter en cours de route, tape `/exit`. Les tickets gardent leur état : `/execute` reprend où il en était.

## Étape 10. Mettre le projet sur GitHub (facultatif)

Crée sur [github.com/new](https://github.com/new) un dépôt **privé**, vide, sans README. Puis, avec ton nom d'utilisateur :

```bash
git remote add origin https://github.com/<ton-compte>/mon-projet.git
git push -u origin main
```

Avant de rendre un dépôt public, cherche les mots de passe, les données réelles et les noms de personnes, **aussi dans l'historique** : supprimer un fichier ne le retire pas des anciens commits.

---

## Problèmes courants

| Message | Cause | Solution |
|---|---|---|
| `claude: command not found` | Seule l'application est installée, ou le terminal est ancien | Installe Claude Code (étape 1), puis ouvre un nouveau terminal |
| `ensurepip is not available` | Il manque un paquet sous Ubuntu | `sudo apt install python3-venv`, supprime `.venv`, refais l'étape 4 |
| `Python toolchain incomplete` | Les outils ne sont pas dans `.venv` | Refais l'étape 4, puis relance `claude` |
| `team_preflight: command not found` dans Claude | Le dossier n'est pas approuvé | Quitte, relance `claude` dans le projet, accepte la confiance |
| `EXECUTE BLOCKED: install superpowers` | Le complément manque | Étape 1, dernière partie |
| `EXECUTE BLOCKED: the project is already red` | Un test échouait déjà | Lance `dev_team verify.py` et corrige d'abord |
| `WARNING: the … will never start` | Le maximum d'un agent dépasse le budget | Baisse-le dans `role_budget_usd`, ou augmente `execute_budget_usd` |
| Un agent est `blocked` | Il a une question, ou une commande a été refusée | Lis la raison affichée. Réponds à la question, ou demande à Claude de t'expliquer |
| Un ticket est arrêté (code 6) | Trois retours, ou deux échecs de suite | Le ticket est souvent trop vague. Précise-le, puis dans ton terminal : `dev_team breaker.py reset --label issue-1` et `tracker_unblock_issue --id 1` |
| Budget épuisé (code 7) | Le maximum est atteint | Relis ce qui a été fait avant d'ouvrir un nouveau budget |

Hors de Claude, `dev_team` et `team_preflight` n'existent qu'après `source .claude/env.sh`.

## Garder l'équipe à jour

```bash
cd ~/dev-team-public && git pull
cd ~/mon-projet
python ~/dev-team-public/agent-playbook/scripts/upgrade_project.py .
```

Cette commande ne change rien : elle montre ce qui changerait. La suite est dans [upgrade-existing-project.md](upgrade-existing-project.md).

## Pour aller plus loin

- [Tickets sur GitHub ou Azure, installation comme plugin](../agent-playbook/README.md#quick-start)
- [Tout ce qui se règle](../agent-playbook/USER-INPUTS.md)
- [Le déroulement complet](../agent-playbook/process/PROCESS.md)
- [Ce qui n'est pas encore vérifié](HANDOFF.md#pas-vérifié)
