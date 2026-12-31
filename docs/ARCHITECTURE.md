# Architecture de ReadFlow

Pour retrouver vite **quel fichier fait quoi**, ce qui circule entre le navigateur et le serveur, et ce qui est enregistré. Pour ajouter quelque chose : [GUIDE_DEVELOPPEMENT.md](GUIDE_DEVELOPPEMENT.md). Pour le pourquoi des choix : [DOSSIER_CONCEPTION.md](DOSSIER_CONCEPTION.md).

## 1. Le chemin d'un regard

```
 Tobii (serveur) ou souris (navigateur)
        │  points (x, y)
        ▼
 web/app.js      lissage, fixations (I-DT)
 web/gaze.js     fixation → ligne (avec une confiance) → mot → type de mouvement
        │  WebSocket : {"type": "fixation", word_id, dur, move, conf}
        ▼
 server/session.py ── chef d'orchestre d'une séance
        ├─ difficulty.py       1. le lecteur bloque-t-il ici ?   → P
        ├─ situation.py        2. pourquoi ?                     → terme, phrase, lien, idée, passage
        │    └─ text_analysis.py   (ce que le texte a de difficile, calculé à l'ouverture)
        ├─ profile.py          3. quelle aide, et vaut-elle l'interruption ?   → B, C, règle P × B ≥ C
        ├─ llm.py              4. contenu de l'aide, seulement si le lecteur l'accepte
        ├─ pacing.py           passage lu vite, repère de reprise, pause
        └─ logs/*.jsonl        tout est enregistré
        │  WebSocket : indice, puis offre, puis contenu
        ▼
 web/app.js      affichage dans la marge et le panneau

 Entre deux séances : server/review.py (points à revoir, BKT, QCM) et profiles/*.json
```

## 2. Où trouver quoi

### Je cherche…

| … | Fichier | Endroit |
|---|---|---|
| la formule de P et ses poids | `server/difficulty.py`, `server/profile.py` | `logit`, `ReaderState.features`, `default_detector` |
| le temps attendu d'un mot | `server/document.py` | `word_cost` |
| les règles des 5 situations | `server/situation.py` | `diagnose` |
| les aides possibles par situation et leur B de départ | `server/situation.py` | `HELPS` |
| comment B et C évoluent | `server/profile.py` | `on_outcome`, `on_resolution`, `_adapt_frequency` |
| la règle P × B ≥ C et les délais | `server/session.py` | `_decide`, `_blocked_reason` |
| l'indice, l'offre, les deux boutons | `server/session.py` ; `web/app.js` | `_offer` ; `showHint`, `showOffer` |
| les consignes envoyées au LLM | `server/llm.py` | `build_prompt`, et `build_prompt_eco` pour les tests |
| les termes rares, phrases complexes, liens | `server/text_analysis.py` | seuils en tête de fichier |
| le passage lu vite, le repère, la pause | `server/pacing.py` | constantes en tête de fichier |
| le BKT et les questions | `server/review.py` | `bkt`, `Points` |
| l'attribution du regard à une ligne | `web/gaze.js` | `pickWord`, `linePrior` |
| les seuils des fixations | `web/app.js` | constantes en tête de fichier |
| l'import de PDF, les diapos | `server/pdf_import.py`, `server/slides.py` | |
| les cours | `server/courses.py`, `web/home.js` | |
| les questionnaires | `web/app.js` | `TLX`, `SUS`, `renderTLX` |

### Tous les fichiers

| Dossier | Fichier | Rôle |
|---|---|---|
| `server/` | `main.py` | Routes HTTP, WebSocket, ouverture des documents |
| | `session.py` | Une séance : reçoit chaque message, décide, enregistre |
| | `difficulty.py`, `situation.py`, `text_analysis.py` | Boucle courte : P, situation, indices du texte |
| | `profile.py`, `review.py` | Boucle longue : profil, points à revoir |
| | `pacing.py` | Rythme de la séance. Une seule interruption à la fois |
| | `request_model.py` | Prédicteur de demandes d'aide. **Calculé et enregistré, mais sans effet** tant qu'il n'est pas entraîné sur de vraies séances |
| | `llm.py` | NVIDIA, Claude ou réponses factices. Cache, mode économe |
| | `document.py`, `pdf_import.py`, `slides.py`, `courses.py` | Textes, PDF, diapos, cours |
| | `gaze_tobii.py`, `gaze_tobii5.py` | Eye trackers Tobii Pro et Tobii Eye Tracker 5 |
| `web/` | `home.js`, `app.js`, `gaze.js`, `index.html`, `style.css` | Accueil et cours ; séance ; regard → mot |
| `tools/` | `analyze.py` | Résultats par séance, par condition, chaque participant comparé à lui-même |
| | `replay.py`, `metrics.py` | Rejouer une séance avec d'autres réglages ; précision, rappel, AUC, calibration |
| | `simulate.py`, `latency.py`, `check_text_rules.py` | Lecteurs simulés ; temps de calcul ; règles du texte |
| | `check_tobii.py`, `install_tobii5.sh` | Vérifier et installer l'eye tracker |
| | `train_request_model.py`, `build_docs.py` | Entraîner le prédicteur ; fabriquer les PDF et DOCX des dossiers |
| `experiences/` | `hmm/`, `robustesse/`, `simulation/` | Expériences, avec leur protocole et leurs résultats |
| `evaluation/` | `etude_pilote/`, `etiquetage/` | Matériel de l'étude ; 50 phrases à étiqueter |
| `documents/` | `*.md`, `*.quiz.json` | Textes de démonstration (3) et de l'étude (3, `etude_*`) |
| `tests/` | `test_*.py` | Un fichier par sujet, décrit à sa première ligne |

**Restent sur le PC, jamais dans Git :** `.env`, `logs/`, `profiles/`, `results/`, `data/`, `documents/uploads/`.

## 3. Une décision, pas à pas

`Session.on_fixation` est appelée à chaque fixation. En condition adaptative, elle appelle `_decide` :

1. Une offre attend-elle déjà la fin de la phrase ? Si le lecteur l'a quittée, ou après 5 s : `_offer`.
2. Y a-t-il une raison de se taire ? `_blocked_reason` : échauffement (20 s), vitesse du lecteur inconnue, aide déjà proposée ici, bloc trop court, offre affichée, délai de 40 s.
3. `ReaderState.score` donne P. `_plan` appelle `diagnose` (situation), puis `Profile.best_help` (aide).
4. Si P × B < C : silence.
5. Si la phrase est survolée, ou si le regard n'avance plus : silence, événement `filtered`.
6. Sinon : indice dans la marge (`help_hint`), et l'offre attend la fin de la phrase.
7. Avant d'afficher l'offre, la règle est **revérifiée** : le lecteur a pu comprendre seul (`pending_dropped`).

Après une aide acceptée, `_check_resolution` regarde si le lecteur repart (deux phrases plus loin, au plus un retour) ou bute encore. B est corrigé dans les deux cas.

**La touche M** affiche tout ce calcul en direct. `?debug=1` ajoute un panneau de réglages (touche D).

## 4. Messages WebSocket (`/ws`)

Le premier message envoyé par le navigateur ouvre la séance (lecteur, document, condition, source du regard). Ensuite, un message `{"type": "xxx"}` arrive dans la méthode `Session.on_xxx`, chacun dans sa propre tâche : attendre le LLM ne bloque pas le regard.

| Navigateur → serveur | Quand |
|---|---|
| `reading_start`, `reading_end`, `finish` | Début et fin de lecture (hors calibration et questionnaires) ; réponses aux questionnaires |
| `calibration` | Erreur mesurée sur 5 points |
| `fixation`, `gaze_gap` | Chaque fixation ; regard perdu plus de 0,5 s |
| `page` | Changement de diapo |
| `hint_shown`, `hint_click` | L'indice est affiché (mesure le délai) ; cliqué |
| `help_response`, `help_rating` | Offre acceptée, refusée ou ignorée ; aide utile ou non |
| `manual_help`, `ask` | Aide demandée ; question à l'assistant |
| `mark`, `save_points` | « À revoir » ; liste de fin de séance |
| `prompt_response`, `resume` | Réponse à « lue vite » ou à la pause ; reprise |
| `onboarding`, `profile_edit`, `get_profile`, `settings` | Préférences, profil ouvert, réglages |
| `watch_model`, `force_difficulty` | Bandeau du modèle (M) ; magicien d'Oz (W, avec `?debug=1`) |
| `mouse_sample` | Source « Souris via le serveur » : teste le chemin du Tobii sans l'appareil |

| Serveur → navigateur | Contenu |
|---|---|
| `gaze` | Point de regard du Tobii |
| `help_hint`, `hint_clear` | Montrer ou retirer l'indice |
| `help_offer` | Type d'aide, terme, cible, raison, et `other` s'il y a deux boutons |
| `help_loading`, `help_content`, `help_error` | Contenu de l'aide |
| `answer` | Réponse de l'assistant |
| `prompt`, `prompt_close`, `resume_marker` | « Lue vite ? », pause ; repère de reprise |
| `marked`, `points_saved`, `summary` | Marques, points gardés, résumé de fin |
| `profile`, `settings`, `model`, `notice` | Profil, réglages, état du modèle, message court |

Les routes HTTP (cours, documents, révision, import de PDF) sont dans `server/main.py`, chacune avec une phrase de description.

## 5. Le journal d'une séance

`logs/<lecteur>_<document>_<condition>_<date>.jsonl`, une ligne par événement, avec `t` (secondes) et `event`.

| Groupe | Événements |
|---|---|
| Cadre | `start` (réglages **et copie du profil**, pour pouvoir rejouer), `reading_start`, `reading_end`, `end`, `calibration`, `settings` |
| Regard | `fixation`, `gaze_gap`, `page`, `window` |
| Décision | `pending`, `pending_dropped`, `blocked`, `filtered`, `hint_shown`, `offer` |
| Réaction | `response`, `resolution`, `rating`, `manual_request`, `question`, `content`, `answer`, `help_error` |
| Rythme | `skim`, `prompt`, `prompt_response`, `prompt_close`, `resume_marker`, `marker_used`, `resume` |
| Révision | `mark`, `point_created`, `point_removed`, et dans `*_revision_*.jsonl` : `review_shown`, `review_answer`, `review_skip`, `review_help` |
| Fin | `questionnaire` : quiz, TLX, SUS, phrases marquées difficiles |

`offer` contient P, ses indices, la situation et ses points, B et C : une ligne suffit pour comprendre pourquoi une aide a été proposée.

## 6. Le profil d'un lecteur

`profiles/<lecteur>.json`. Structure complète et commentée : `default_profile` et `default_course` dans `server/profile.py`.

| Commun à tous les cours | Propre à chaque cours (`courses[id]`) |
|---|---|
| `help_by_situation` : B(situation, aide), une loi Beta (a, b) | `level` : niveau dans cette matière |
| `interrupt_cost` : C ; `cooldown_s` : délai entre deux aides | `terms` : termes connus |
| `detector` : poids de P | `points` : points à revoir, avec P(su) |
| `reading` : vitesse, par source de regard et type d'affichage | `progress`, `last` : où la lecture s'est arrêtée |
| `skim`, `marker_after_s`, `pause_min` : rythme | |
| `declared`, `behavior` : ce qu'il a dit, ce qu'il a fait | |

Sur les textes de démonstration, chaque condition (adaptatif, manuel, contrôle) a son propre profil, pour que l'une n'influence pas l'autre.

## 7. Règles qui ne changent pas

1. **Le LLM rédige, il ne décide jamais.** Ni le moment, ni le passage, ni le type d'aide.
2. **Des faits, pas des états mentaux.** « Lue vite », « regard qui n'avance plus ». Jamais « inattentif » ou « stressé ».
3. **Une seule interruption à la fois** : aide demandée, aide proposée, passage lu vite, pause.
4. **Une offre qui n'a pas été vue n'apprend rien.**
5. **Dans le doute, se taire ou demander** : fixation ignorée, deux boutons, silence.
