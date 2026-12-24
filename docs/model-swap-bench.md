# Banc « model swap »

Généré par `agent-playbook/scripts/model_swap_bench.py` le 2026-12-23, 2.1.356 (Claude Code). 27 runs, 3 par tâche et par modèle, coût total **2.70 $** (plafonds : 0.40 $ par run, 4.50 $ au total).

| Modèle | Tâches réussies | Cas dans la tolérance | Coût total | Coût par tâche réussie | Durée médiane |
|---|---|---|---|---|---|
| haiku | 9/9 | 144/144 | 0.094 $ | 0.010 $ | 59 s |
| sonnet | 9/9 | 144/144 | 0.778 $ | 0.086 $ | 41 s |
| opus | 9/9 | 144/144 | 1.827 $ | 0.203 $ | 72 s |

## Par tâche (réussies / lancées)

| Modèle | price | greeks | implied_vol |
|---|---|---|---|
| haiku | 3/3 | 3/3 | 3/3 |
| sonnet | 3/3 | 3/3 | 3/3 |
| opus | 3/3 | 3/3 | 3/3 |

## Échecs

Aucun.

## Lecture

Tous les modèles réussissent tout : **le banc sature**. Il montre que ces tâches ne justifient pas un modèle plus cher, et il détecterait une régression nette. Il ne dit pas quel modèle est le meilleur sur un travail plus dur, et trois répétitions ne révèlent pas un échec rare.

## Tolérances

| Grandeur | Tolérance | Pourquoi |
|---|---|---|
| Prix | relative 1e-8 | Une erreur absolue masquerait tout sur un prix de 1e-12. |
| Delta, vega | relative 1e-8 | Idem pour un delta de queue. |
| Volatilité implicite | absolue 1e-6 | 0,0001 point de vol, bien sous tout écart bid-ask. |

Références : 9 cas du golden set de `bs-demo` et 3 cas à 7 et 10 écarts-types environ (`scripts/bench/tails.json`), calculés avec 50 chiffres par mpmath. Le modèle ne voit pas les tests et ne peut rien exécuter.
