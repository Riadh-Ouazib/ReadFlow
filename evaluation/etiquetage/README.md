# Étiqueter 50 phrases

**But :** vérifier que les règles qui analysent le texte ([server/text_analysis.py](../../server/text_analysis.py)) trouvent les mêmes choses qu'un lecteur humain. Les étiquettes sont le corrigé, les règles sont la copie.

| Fichier | Contenu |
|---|---|
| `a_remplir.csv` | les 50 phrases, colonnes vides. À copier sous `etiquettes_<prenom>.csv` |
| `etiquettes_claude.csv` | première proposition, faite par un agent (Claude) **avant** d'écrire les règles |

Les phrases sont tirées au hasard dans les trois textes de `documents/` (graine 2027).

## Consignes

Remplissez votre fichier **sans ouvrir celui des autres**. Pour chaque phrase :

1. **`termes_debutant`** : mots à expliquer à un étudiant qui débute dans la matière, mais connus d'un étudiant avancé. Séparez-les par une espace.
2. **`termes_tous`** : mots à expliquer à presque tout le monde, même à un étudiant avancé.
3. **`complexe`** : 1 si la *construction* de la phrase oblige à la relire (propositions emboîtées, exception, inversion), sinon 0. Un mot difficile ne suffit pas.
4. **`lien`** : 1 si on ne peut pas bien la comprendre sans la phrase d'avant (« Il », « Cette limite », « les deux effets »), sinon 0.
5. **`formule`** : 1 s'il y a une équation ou un symbole à décoder, sinon 0.

Les noms de personnes ne sont pas des termes à expliquer. En cas d'hésitation, suivez votre première impression.

## Mesurer

```bash
.venv/bin/python tools/check_text_rules.py                                   # règles contre etiquettes_claude.csv
.venv/bin/python tools/check_text_rules.py evaluation/etiquetage/etiquettes_riadh.csv
.venv/bin/python tools/check_text_rules.py --accord etiquettes_riadh.csv etiquettes_claude.csv
```

La dernière commande donne l'accord entre deux personnes (kappa de Cohen). Commencez par elle : si deux humains ne sont pas d'accord entre eux, on ne peut pas demander mieux aux règles.

> **À savoir pour le rapport.** Tant que personne d'autre n'a étiqueté, le score des règles ne prouve pas grand-chose : le même agent a écrit les étiquettes et les règles.
