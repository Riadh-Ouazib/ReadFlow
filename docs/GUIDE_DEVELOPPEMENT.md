# Guide de développement

Pour modifier ReadFlow sans rien casser. Pour savoir **où** est chaque chose : [ARCHITECTURE.md](ARCHITECTURE.md).

## 1. Démarrer

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env                                  # sans clé : aides factices, tout le reste marche
.venv/bin/python -m pytest -q                         # quelques secondes, sans réseau ni matériel
.venv/bin/uvicorn server.main:app --reload            # http://localhost:8000
```

**Voir ce que fait le système**, avec la souris à la place du regard :

| Quoi | Comment |
|---|---|
| Le raisonnement en direct (P, situation, B, C) | touche **M** |
| Le point de regard et le mot attribué | touche **G** |
| Des aides sans attendre | `http://localhost:8000/?demo=1` |
| Un panneau de réglages ; forcer une difficulté | `?debug=1`, puis **D** ; **W** |
| Pourquoi une aide a été proposée hier | `.venv/bin/python tools/replay.py logs/<fichier>.jsonl` |

Pour provoquer une aide : lire normalement 5 phrases (ReadFlow apprend votre vitesse), relire une phrase deux ou trois fois, passer à la suivante.

## 2. Règles communes

1. **Le LLM rédige, il ne décide jamais.**
2. **Des faits, pas des états mentaux** : ni « attention », ni « émotion », ni « stress » attribués au lecteur, dans le code, les journaux ou l'interface.
3. **Aucune donnée personnelle sur GitHub** : `logs/`, `profiles/`, `data/`, `results/`, `documents/uploads/` restent locaux. La clé d'API reste dans `.env`.
4. **Aucun support de cours des enseignants** dans le dépôt, ni dans une capture d'écran.
5. **Un test d'abord** pour tout changement de comportement. Les tests n'appellent jamais le réseau.
6. **Un chiffre dans un document vient d'une commande** que l'on peut relancer.
7. L'interface vouvoie le lecteur et reste en français simple.

## 3. Travailler à plusieurs

```bash
git switch -c ma-tache                    # une branche par tâche
.venv/bin/python -m pytest -q             # avant chaque commit
git push -u origin ma-tache               # puis une pull request, relue par quelqu'un d'autre
```

`tests/test_docs.py` échoue si un lien est mort, ou si un message ou un événement ajouté au code n'est pas décrit dans [ARCHITECTURE.md](ARCHITECTURE.md).

## 4. Recettes

### Changer un seuil

Les constantes sont en tête de chaque fichier, avec leur unité. Les principales :

| Réglage | Fichier | Nom |
|---|---|---|
| Poids de P | `server/profile.py` | `default_detector` |
| Coût d'interruption et ses bornes | `server/profile.py` | `START_COST`, `COST_RANGE` |
| Échauffement, attente avant l'offre | `server/session.py` | `WARMUP_S`, `PENDING_MAX_S` |
| Mot « rare » selon le niveau | `server/text_analysis.py` | `RARE` |
| Passage lu vite | `server/pacing.py` | `MAX_SEEN`, `MAX_TIME`, `SKIM_COST` |
| Point « su », questions par séance | `server/review.py` | `KNOWN`, `MAX_QUESTIONS` |
| Confiance minimale sur la ligne | `web/app.js` | `LINE_CONF_MIN` |

Avant d'en changer un, **mesurer** : `tools/replay.py … --set w_time=1.0 --score` sur des séances enregistrées, ou `tools/simulate.py`. Un poids changé ne touche que les nouveaux profils.

### Ajouter un type d'aide

1. `KIND_LABELS` dans `server/profile.py` : son nom affiché.
2. `HELPS` et `HOME` dans `server/situation.py` : dans quelles situations elle sert, avec quel B de départ.
3. `TASKS` et `TASKS_ECO` dans `server/llm.py` : la consigne, version complète et version courte.
4. `KIND_NAMES` dans `web/app.js` : son nom dans les préférences.
5. Un test dans `tests/test_situation.py`, puis un essai avec le vrai LLM : relire cinq réponses.

### Ajouter un indice à P

1. Calculer `f_xxx` dans `ReaderState.features` (`server/difficulty.py`).
2. Ajouter `"xxx"` à `WEIGHTS`, et `"w_xxx"` dans `default_detector` (`server/profile.py`). Les anciens profils reçoivent le poids de départ.
3. Vérifier qu'il apporte quelque chose sur des lecteurs jamais vus : `experiences/hmm/comparer.py` montre comment faire. **Un indice qui n'améliore rien ne reste pas.**

### Ajouter une situation

1. Sa règle dans `diagnose`, son explication dans `explain`, ses aides dans `HELPS` (`server/situation.py`).
2. Son nom dans `LABELS` (profil), et son nom court dans `SITUATION_SHORT` de `web/app.js` (bandeau).
3. Des lecteurs simulés qui bloquent pour cette raison dans `tools/simulate.py`.

### Ajouter un message entre le navigateur et le serveur

- Navigateur → serveur : `send({type: "xxx"})` dans `web/app.js`, et `async def on_xxx(self, msg)` dans `server/session.py`.
- Serveur → navigateur : `await self.send({"type": "xxx"})`, et un `case "xxx"` dans `onServerMessage`.
- Le décrire dans [ARCHITECTURE.md](ARCHITECTURE.md).

### Ajouter une interruption

Elle passe par `Pacing._ask` (`server/pacing.py`), jamais directement : c'est ce qui garantit **une seule interruption à la fois**.

### Ajouter un texte

`documents/mon_texte.md`, et si possible `documents/mon_texte.quiz.json` : une liste de `{"q": …, "choices": […], "answer": rang}`. Format dans [UTILISATION.md](UTILISATION.md#ajouter-un-texte-au-projet).

### Ajouter une expérience

Un dossier dans `experiences/`, avec un README qui donne **la question, le protocole et le critère de décision avant les résultats**, puis les résultats écrits par le script, puis les limites. Un résultat négatif se garde aussi.

### Modifier un dossier à rendre

Modifier le `.md`, jamais le PDF, puis :

```bash
.venv/bin/pip install markdown
.venv/bin/python tools/build_docs.py docs/DOSSIER_CONCEPTION.md
```

## 5. Vérifier un changement

| Changement | Vérification |
|---|---|
| Tout | `.venv/bin/python -m pytest -q` |
| `web/gaze.js` | `tests/test_gaze_js.py`, puis `python -m experiences.robustesse.bruit` : les alertes justes ne doivent pas baisser |
| Décision ou profil | `tools/simulate.py --readers 120 --sessions 6` : comparer à [experiences/simulation](../experiences/simulation/README.md) |
| Analyse du texte | `tools/check_text_rules.py` |
| Interface | Dans le navigateur : un texte de démonstration jusqu'au résumé, puis un cours avec un PDF |
| LLM | Quelques vraies aides, relues |

## 6. Ce qu'il reste à faire

| Pour le | Quoi |
|---|---|
| 8 janvier | Essayer le vrai Tobii : [installation](UTILISATION.md#eye-tracker-tobii), `tools/check_tobii.py`, erreur de calibration sous 0,5 interligne. Sinon, l'étude se fait à la souris |
| 8 janvier | Demander si la licence de l'appareil permet d'enregistrer le regard pour une étude |
| 10 janvier | Relire les trois textes `documents/etude_*.md` et leurs quiz |
| 10 janvier | Une personne étiquette `evaluation/etiquetage/a_remplir.csv` sans regarder l'autre fichier |
| 13 janvier | Rendre le [dossier de conception](DOSSIER_CONCEPTION.md) |
| 15 janvier | Choisir le modèle du LLM (`READFLOW_ECO=0`), répéter le protocole entre nous, **geler le code** |
| 18 – 22 janvier | Étude : [protocole](../evaluation/etude_pilote/PROTOCOLE.md) |
| 24 janvier | Remplir les **[à compléter]** du [dossier d'évaluation](DOSSIER_EVALUATION.md), monter la [vidéo](VIDEO_ET_SOUTENANCE.md) |
| 25 janvier | Rendus et soutenance |

Des idées pour aller plus loin : [IDEES.md](IDEES.md).
