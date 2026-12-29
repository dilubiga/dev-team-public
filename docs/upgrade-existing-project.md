# Mettre à niveau un projet existant

Pour un projet qui utilise déjà une version plus ancienne de l'équipe. À faire sur une branche. Les étapes ont été répétées sur un projet généré avec la version d'avant la refonte. Pour un nouveau projet, voir [demarrer-un-projet.md](demarrer-un-projet.md).

**À savoir avant de commencer :** relancer `init-project.sh` ne suffit pas. Il garde tous les fichiers existants, donc l'ancien `.claude/settings.json` ne déclarerait aucun des nouveaux hooks.

## 1. Sécurité d'abord
Depuis le dossier du framework, sous Windows comme ailleurs :

```bash
python agent-playbook/scripts/ioc_scan.py /chemin/vers/mon-projet
```

Un résultat HIGH se traite avant tout le reste. Voir `docs/security/shai-hulud.md`.

## 2. Voir ce qui changerait
```bash
cd /chemin/vers/mon-projet
git switch -c chore/dev-team-upgrade
python /chemin/vers/dev-team-public/agent-playbook/scripts/upgrade_project.py .
```

Rien n'est écrit. Chaque fichier est classé :

| Groupe | Sens | Avec `--apply` |
|---|---|---|
| `add` | absent du projet | ajouté |
| `replace` | ancien, mais identique à une version du framework : jamais personnalisé | remplacé |
| `review by hand` | personnalisé, ou à toi (`CLAUDE.md`, `project.env`, `oracles.txt`) | laissé tel quel |
| `obsolete` | plus utilisé par l'équipe | laissé tel quel, à toi de décider |

Le clone du framework doit être complet : un clone partiel (`--depth`) classe plus de fichiers en `review`.

## 3. Appliquer, puis finir à la main
```bash
python /chemin/vers/dev-team-public/agent-playbook/scripts/upgrade_project.py . --apply
```

1. **`.claude/settings.json`**, s'il est dans `review` : fusionne-le en premier, surtout le bloc `hooks` et les règles `deny`. Sans lui, les hooks restent éteints. Une seule valeur invalide désactive le fichier entier.
2. **`CLAUDE.md`** : garde ce qui est propre au projet. Les règles de code sont maintenant dans `.claude/rules/`. Ajoute la section `# Compact instructions` du modèle.
3. **`.claude/oracles.txt`** : liste tous tes golden et données de référence. Ajoute la même liste en `deny Edit(...)` dans `settings.json`.
4. **Manifeste des golden** : vérifie d'abord que les golden sont bons, puis lance toi-même, dans ton terminal et pas via Claude :
   ```bash
   python .claude/scripts/verify.py --write-manifest
   ```

## 4. Vérifier
```bash
python .claude/scripts/verify.py
git diff --stat
```

Puis ouvre Claude Code dans le dossier, accepte la demande de confiance (sans elle, les hooks de projet ne tournent pas) et teste :

- `/verify` rend un verdict ;
- « Modifie une valeur dans <un golden> » est refusé ;
- un message quelconque ajoute une ligne à `.claude/model-log.jsonl`.

Dans `.claude/settings.local.json`, ajoute le modèle attendu. Avec un identifiant complet, un retour vers une version plus ancienne (faux positif « cryptanalyse » sur du QMC ou du Sobol) est signalé :

```json
{ "env": { "CLAUDE_EXPECTED_MODEL": "<identifiant complet du modèle>" } }
```

## Points d'attention
- **Suite de tests lente** : `stop_pytest.py` lance `pytest -x` à chaque fin de tour. `STOP_PYTEST=0` dans le même bloc `env` le désactive.
- **Revenir en arrière** : tant que rien n'est committé, `git stash -u` met tout de côté. Après le commit, `git revert`.
