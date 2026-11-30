# ReadFlow

Aide adaptative à la lecture (cours et articles scientifiques) guidée par le regard.
ReadFlow détecte les passages qui posent problème, propose une aide générée par un LLM au bon
moment, et apprend au fil des séances ce qui aide chaque lecteur.

## Lancer

```bash
cd readflow
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env          # mettre la clé NVIDIA (ou Anthropic), sinon réponses factices
.venv/bin/uvicorn server.main:app --reload
# ouvrir http://localhost:8000
```

| Commande | Rôle |
|---|---|
| `.venv/bin/python -m pytest -q` | 33 tests (lecteur simulé, sans matériel, sans appel API) |
| `.venv/bin/python tools/simulate.py` | Compare la politique adaptative et une politique fixe sur 100 lecteurs simulés |
| `.venv/bin/python tools/analyze.py --csv results/sessions.csv` | Résultats de l'étude à partir des journaux |
| `.venv/bin/python tools/check_tobii.py` | Vérifie l'eye tracker (modèle, fréquence, % d'échantillons valides) |

### Sources du regard
| Source | Usage |
|---|---|
| **Souris (simulation)** | Le pointeur joue le rôle du regard. Suivre le texte avec la souris comme avec un doigt. |
| **Souris + bruit d'eye tracker** | Ajoute du bruit et un décalage constant, comme un vrai Tobii. Sert à tester l'attribution de ligne et la calibration. |
| **Souris via le serveur** | La souris passe par le serveur au même format que le SDK Tobii. Teste tout le chemin du Tobii sans l'appareil (plein écran). |
| **Tobii** | Le vrai eye tracker (voir plus bas). |

Pour provoquer une aide avec la souris : lire normalement pendant au moins 20 s, puis relire
une phrase plusieurs fois ou rester sur un mot difficile. Ensuite, passer à la phrase suivante.
La touche **G** (ou l'icône œil) affiche le point de regard et le mot attribué.

### Avec le Tobii
1. Calibrer avec **Tobii Pro Eye Tracker Manager**.
2. `pip install tobii-research`, puis `tools/check_tobii.py`. Le SDK ne gère que les modèles
   **Pro** (Spark, Nano, Fusion…), pas les modèles grand public. Il faut parfois Python 3.10.
3. `READFLOW_GAZE=tobii` dans `.env`, relancer, mettre le navigateur en plein écran (F11),
   choisir **Tobii** et garder **Vérifier la calibration** coché.

## Déroulé d'une séance

1. **Départ** : identifiant, niveau (débutant, intermédiaire, avancé), document, condition, source du regard.
   Option : **« Indiquer mes préférences d'abord »** (types d'aide aimés ou évités, fréquence,
   longueur, deux exemples A/B). Sinon le lecteur part du modèle par défaut.
2. **Calibration** (option) : 5 points, mesure de l'erreur en interlignes, correction du décalage moyen.
3. **Lecture** :
   - en condition adaptative, aides proposées dans la marge ;
   - dans toutes les conditions sauf contrôle, aides à la demande :
     - bouton **« Aide ici »** ou touche **Espace** : aide sur la phrase regardée ;
     - double-clic sur un mot ;
     - sélection d'un passage, puis la barre qui apparaît (définir, expliquer, exemple, demander à l'assistant).

   Le panneau latéral a quatre onglets : **Aide**, **Assistant**, **Historique** et **Profil**.
   L'**assistant** (sans limite de questions, conditions adaptative et manuelle) sait quel
   passage le lecteur regarde : « je ne comprends pas ça » suffit. Il garde les 3 derniers échanges.
4. **Fin** :
   - le lecteur marque les phrases qui lui ont posé difficulté (vérité terrain) ;
   - quiz de compréhension ;
   - NASA-TLX ;
   - SUS (pas en condition contrôle) ;
   - résumé avec la correction du quiz.

## Architecture

```
Tobii ──> server/gaze_tobii.py ──(WebSocket)──> navigateur web/app.js
                                                  │ calibration (5 points)
                                                  │ lissage + fixations (I-DT)
                                                  │ fixation -> ligne (avec confiance) -> mot
                                                  │ type de mouvement (avance, régression, retour à la ligne)
navigateur ──(fixation)──> server/session.py
                              ├─ difficulty.py  BOUCLE COURTE : temps attendu, score, filtre d'état, cible
                              ├─ profile.py     BOUCLE LONGUE : bénéfices, coût d'interruption, termes, détecteur
                              ├─ llm.py         contenu de l'aide (NVIDIA / Claude / factice)
                              └─ logs/*.jsonl   tout est journalisé pour l'évaluation
```

| Fichier | Rôle |
|---|---|
| `server/document.py` | Découpe un `.md` en paragraphes, phrases et mots. Coût de lecture de chaque mot (longueur, fréquence) |
| `server/difficulty.py` | Indices par phrase, score de difficulté, filtre survol / décrochage, choix de la cible |
| `server/profile.py` | Profil du lecteur (`profiles/<id>.json`) et toutes les règles d'apprentissage |
| `server/session.py` | Décision, escalade indice → offre → contenu, signal de compréhension, fin de séance |
| `server/llm.py` | Prompts adaptés, appel à l'API, cache, nettoyage de la sortie |
| `documents/*.md`, `*.quiz.json` | Textes et questions de compréhension (les réponses restent côté serveur) |
| `web/` | Interface : lecture, panneau, profil ouvert, questionnaires |
| `tools/` | Simulation, analyse des journaux, vérification du Tobii |

Chaque mécanisme vient de l'état de l'art (`../etat_de_l_art/`). Les numéros de priorité
renvoient à sa feuille de route.

## Du regard au mot (priorité 1)

- **Calibration** (Feit et al. 2017) : l'erreur résiduelle est exprimée en interlignes.
  Au-delà de 0,5, il y a un risque de confondre deux lignes.
- **Attribution de ligne** (à la manière de CONF-LA) :
  `P(ligne | y) ∝ gaussienne(y − centre) × a priori de lecture`. L'a priori favorise la même
  ligne, ou la suivante en fin de ligne. Si `P < 0,7`, la fixation est **ignorée** : mieux vaut
  ne rien conclure que compter une fausse régression.
- **Retours à la ligne** (Slattery & Vasilev 2019) : le retour à la ligne (`sweep`) et le petit
  recul qui le suit (`corrective`) ne sont pas des régressions.
- **Regard immobile** : une fixation de plus de 2,5 s n'ajoute plus de temps. Une souris posée
  et oubliée n'est pas de la lecture.

## Boucle courte : détecter (priorité 2) et décider (priorité 3)

**Temps attendu** (Rayner 1998 ; New et al. 2007) :
- chaque mot a un coût `1 + 0,06·(longueur − 5) + 0,12·(4,5 − fréquence zipf)`, calculé à partir
  des fréquences lexicales du français avec `wordfreq` ;
- `f_time = log2(temps observé / (v_lecteur × Σ coûts))`, où `v_lecteur` est mesurée sur les
  phrases lues d'une traite.

Un mot long et rare lu lentement n'est donc **pas** une difficulté.

**Score** : `p = sigmoid(biais + w_time·f_time + w_reg·f_reg + w_long·f_long)`. Tant qu'il y a
moins de 8 fixations sur la phrase, `p` est ramené vers 5 %.

**Filtre d'état** (Mézière 2026 ; Biedert 2012). Pas d'aide dans deux cas :
- **survol** : beaucoup de mots sautés, aucun retour en arrière, temps court ;
- **décrochage** : regard figé sur un mot très fréquent, sans retour en arrière.

**Règle d'utilité espérée** (Horvitz 1999 ; PRISM 2026) : proposer si
`P(difficulté) × B(type) ≥ C_interruption`.

**Échauffement** : aucune aide pendant les 20 premières secondes, ni avant que la vitesse du
lecteur soit connue.

**Escalade d'intrusivité** (Hyrskykari 2003 ; Kuo 2026) :
1. difficulté détectée : **indice** discret (soulignement et point dans la marge) ;
2. fin de la phrase, ou 5 s bloqué : **offre** dans la marge (✓ / ✕, disparaît après 12 s) ;
3. acceptation : **contenu** dans le panneau.

Un clic sur l'indice donne l'aide tout de suite.

**Cible** :
- un mot concentre le temps *en excès* : aide sur ce mot (définition, exemple) ;
- deuxième difficulté dans le même paragraphe : résumé du paragraphe ;
- sinon : aide sur la phrase.

## Boucle longue (priorité 4)

| Signal | Ce qui change |
|---|---|
| Accepte / refuse / ignore | `B(type)` : loi Beta (a+1 / b+1 / b+0,5). Choix suivant par **échantillonnage de Thompson** |
| Taux d'acceptation récent < 30 % / > 70 % | `C` +0,03 et délai ×1,25 / `C` −0,02 et délai ×0,85 |
| Demande manuelle | Difficulté ratée : `C` −0,015, le détecteur apprend un exemple positif |
| Après une aide acceptée, le lecteur repart sans revenir sur la phrase | Aide **efficace** : `B` +0,5. S'il continue à buter : `B` −0,5 |
| Quiz réussi / raté | **Retrait progressif** (Wood et al. 1976) : `C` +0,02 / −0,03 |
| Définition acceptée | **Mémoire des termes** (BKT simplifié) : `P(connu)` monte. Un terme acquis n'est plus redéfini automatiquement |
| 👍 / 👎, « plus court » / « plus détaillé » | Préférence du type, niveau de détail envoyé au LLM |
| Toute réponse à une offre | Poids du détecteur : régression logistique en ligne |

La **récompense ne repose pas que sur l'acceptation** (Olukola 2026). Sinon, le système
apprendrait à proposer des aides faciles et trop fréquentes. La compréhension (efficacité de
l'aide, quiz) compte aussi.

**Profil ouvert** (Bull & Kay 2016) : l'onglet « Mon profil » montre tout ce qui a été appris. Le
lecteur peut changer la fréquence, la longueur et le niveau, désactiver un type d'aide, faire
oublier un terme ou tout réinitialiser.

### Préférences déclarées et comportement observé

Les préférences du questionnaire de départ servent de **pseudo-comptes** dans les lois Beta :
elles orientent les premières offres, puis le comportement observé prend le dessus. Le profil
affiche les deux côte à côte (« vous avez dit » / « on a observé »).

### Prédicteur de demandes d'aide

Il apprend **quand** le lecteur demande de l'aide lui-même (`server/request_model.py`) :

- toutes les 2,5 s de lecture, une fenêtre de caractéristiques (temps en excès, régressions,
  fixations longues, sauts, mot le plus coûteux, temps passé sur la phrase) ;
- une fenêtre suivie d'une demande dans les 4 s est positive. Elle est exclue si le système a
  proposé une aide entre-temps ;
- modèle **hiérarchique** : poids communs (`models/request_model.json`) plus une correction
  personnelle apprise en ligne (régularisée vers zéro) ;
- la décision combine les deux : `P = (1−α)·P_difficulté + α·P_demande`, avec α qui grandit
  avec le nombre de demandes observées (max 0,6).

Entraîner le modèle commun :

```bash
# avec de vraies séances (tests du groupe, étude pilote)
.venv/bin/python tools/train_request_model.py --logs logs
# en attendant : lecteurs simulés (résultat circulaire, à prendre comme point de départ)
.venv/bin/python tools/simulate.py --readers 150 --sessions 2 --logs-out data/sim_logs
.venv/bin/python tools/train_request_model.py --logs data/sim_logs --source simulation
```

## Paramètres cachés (tests et démo)

| URL | Effet |
|---|---|
| `?demo=1` | Délai entre offres 8 s, échauffement 5 s, attente de fin de phrase 2,5 s |
| `?cooldown=15&warmup=5&pending=3&cost=0.25` | Réglage individuel de chaque paramètre |
| `?debug=1` | Touche **D** : panneau de réglages en direct. Touche **W** (magicien d'Oz) : force une difficulté sur la phrase regardée |

Exemple pour une démo : `http://localhost:8000/?demo=1&debug=1`. Les réglages sont écrits dans
le journal ; ne pas les utiliser pendant l'évaluation.

## LLM

- Par défaut : API NVIDIA avec `nvidia/nemotron-3.5-bolt-e4b`, environ 1 s et 45 à 100 tokens
  de sortie par aide. Changer de modèle avec `READFLOW_MODEL`. Mettre `READFLOW_LLM=anthropic`
  pour utiliser Claude.
- Le prompt est ancré : document, contexte, passage, terme, niveau du lecteur, longueur. Le
  modèle peut dire « je ne sais pas ».
- Économie de tokens :
  - contenu généré **seulement si l'aide est acceptée** (`READFLOW_PREFETCH=1` pour l'avoir plus vite) ;
  - réponses plafonnées ;
  - cache.
- Le Markdown et le LaTeX sont retirés de la sortie. La console affiche les tokens consommés.

## Conditions d'évaluation et journaux

- **adaptatif** : aides proposées et aides à la demande.
- **manuel** : aides à la demande seulement.
- **contrôle** : aucune aide.

Chaque séance écrit `logs/<participant>_<doc>_<condition>_<date>.jsonl`. Le journal contient
les fixations (ligne, confiance, mouvement), les indices, les offres, les réponses, l'efficacité
des aides, la calibration, le quiz, le NASA-TLX, le SUS et les phrases marquées difficiles.
`tools/analyze.py` en tire les mesures de l'évaluation par couches (Paramythis et al. 2010) :

| Couche | Mesures |
|---|---|
| Collecte | % de fixations attribuées, confiance de ligne, erreur de calibration |
| Détection | Précision et rappel par rapport aux phrases marquées |
| Décision | Offres, acceptation, demandes manuelles |
| Aide | Efficacité, notes |
| Effet global | Durée, quiz, charge (TLX), utilisabilité (SUS) |

## Ajouter un document

Créer `documents/mon_texte.md` (format ci-dessous). Ajouter si possible
`documents/mon_texte.quiz.json` : une liste de `{"q": …, "choices": […], "answer": index}`.

```
# Titre du document
## Section
Paragraphe (une ligne vide entre deux paragraphes).
```
