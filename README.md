# ReadFlow

Aide adaptative à la lecture (cours et articles scientifiques) guidée par le regard.
ReadFlow détecte les passages qui posent problème, propose une aide générée par un LLM au bon
moment, et apprend au fil des séances ce qui aide chaque lecteur. Ses vrais cours se rangent par
matière, et les points difficiles reviennent en questions à la séance suivante.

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
| `.venv/bin/python -m pytest -q` | Tests (lecteur simulé, sans matériel, sans appel API). `test_gaze_js.py` a besoin de Node |
| `.venv/bin/python tools/simulate.py` | Compare la politique adaptative et une politique fixe sur 100 lecteurs simulés |
| `.venv/bin/python tools/analyze.py --csv results/sessions.csv` | Résultats de l'évaluation, suivi des séances de cours et des révisions |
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

Le serveur choisit tout seul le bon chemin : SDK Tobii Pro s'il trouve un modèle Pro, sinon
Tobii Stream Engine (modèles grand public).

**Tobii Eye Tracker 5 ou 4C (Linux)** : Tobii ne publie pas de pilote Linux pour ces modèles.
`tools/install_tobii5.sh` reprend les paquets Tobii d'un dépôt communautaire (version figée,
empreintes vérifiées) et n'installe que le nécessaire :

```bash
bash tools/install_tobii5.sh      # service USB Tobii (sudo) + bibliothèque dans vendor/
# débrancher / rebrancher le tracker
.venv/bin/python tools/check_tobii.py
```

Le paquet `tobii_engine` n'est volontairement pas installé : il contient des firmwares de
l'ancienne génération et pourrait tenter une mise à jour du tracker. Pas d'outil de
calibration Tobii sous Linux : la vérification en 5 points de ReadFlow corrige le décalage.
Attention, la licence de l'Eye Tracker 5 est prévue pour un usage interactif ; elle ne couvre
pas la collecte de données de regard pour une étude.

**Modèle Pro (Spark, Nano, Fusion…)** : calibrer avec Tobii Pro Eye Tracker Manager, puis
`pip install tobii-research` (Python 3.10 : environnement `.venv-tobii/`).

Ensuite, dans les deux cas : `READFLOW_GAZE=tobii` dans `.env`, relancer le serveur, mettre le
navigateur en plein écran (F11), choisir **Tobii** et garder **Vérifier la calibration** coché.

## Déroulé d'une séance

1. **Accueil** : prénom en haut à droite, puis un cours (ou « Textes de démonstration » pour l'évaluation).
   Dans un cours : ajouter un PDF, reprendre où on s'était arrêté, réviser. « Réglages de la séance » :
   niveau, condition, source du regard, calibration, préférences déclarées (facultatif).
   Dans un cours, la séance commence par **3 questions au maximum** sur les points à revoir.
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

   Dans un cours, le bouton **« À revoir »** (touche **R**) garde un passage, ou toute la diapo, pour la
   prochaine séance. Sur des diapos, les flèches ← et → changent de page.
4. **Fin d'une séance de cours** : une liste de points à garder ou à décocher, rien d'autre.
5. **Fin d'un texte de démonstration** (évaluation) :
   - le lecteur marque les phrases qui lui ont posé difficulté (vérité terrain) ;
   - quiz de compréhension ;
   - NASA-TLX ;
   - SUS (pas en condition contrôle) ;
   - résumé avec la correction du quiz.

## Architecture

```
Tobii ──> server/gaze_tobii.py (Pro) ou gaze_tobii5.py (Eye Tracker 5) ──(WebSocket)──> navigateur web/app.js, web/gaze.js
                                                  │ calibration (5 points)
                                                  │ lissage + fixations (I-DT)
                                                  │ fixation -> ligne (avec confiance) -> mot
                                                  │ type de mouvement (avance, régression, retour à la ligne)
navigateur ──(fixation)──> server/session.py
                              ├─ difficulty.py  BOUCLE COURTE : temps attendu, score, filtre d'état, cible
                              ├─ profile.py     BOUCLE LONGUE : bénéfices, coût d'interruption, termes, détecteur
                              ├─ review.py      BOUCLE LONGUE : points à revoir, BKT, QCM de la séance suivante
                              ├─ llm.py         contenu de l'aide (NVIDIA / Claude / factice)
                              ├─ pdf_import.py  import de PDF : extraction, nettoyage, découpage
                              ├─ slides.py      diapos : mots, lignes et blocs à leur place, image des pages
                              └─ logs/*.jsonl   tout est journalisé pour l'évaluation
```

| Fichier | Rôle |
|---|---|
| `server/document.py` | Découpe un `.md` en paragraphes, phrases et mots. Coût de lecture de chaque mot (longueur, fréquence) |
| `server/difficulty.py` | Indices par phrase, score de difficulté, filtre survol / décrochage, choix de la cible |
| `server/profile.py` | Profil du lecteur (`profiles/<id>.json`) et toutes les règles d'apprentissage |
| `server/session.py` | Décision, escalade indice → offre → contenu, signal de compréhension, fin de séance |
| `server/llm.py` | Prompts adaptés, appel à l'API, cache, nettoyage de la sortie |
| `server/courses.py` | Liste des cours. Chaque PDF porte l'étiquette de son cours |
| `server/slides.py` | Diapos : reconnaissance, blocs de texte avec leur position, image des pages |
| `server/review.py` | Points à revoir, BKT du cours, préparation et vérification des QCM |
| `documents/*.md`, `*.quiz.json` | Textes et questions de compréhension (les réponses restent côté serveur) |
| `web/home.js` | Accueil, cours, ajout d'un PDF, révision |
| `web/app.js` | Séance de lecture : regard, aides, panneau, profil ouvert, fin de séance |
| `web/gaze.js` | Du point de regard au mot, pour un texte et pour une diapo (testé avec Node) |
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

## Boucle longue : les cours

Les points à revoir, le BKT (paramètres de l'exemple du cours) et les QCM sont décrits dans
[docs/CONCEPTION_COURS_DIAPOS_REVISION.md](docs/CONCEPTION_COURS_DIAPOS_REVISION.md), avec leurs limites.
Règle : un point revient à chaque nouvelle séance du cours jusqu'à deux réponses justes de suite.

## Boucle longue : les aides (priorité 4)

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

- Par défaut : API NVIDIA avec `nvidia/nemotron-3.5-lightning-30b-a3b`, réflexion coupée, environ
  1 à 2 s par aide. Changer de modèle avec `READFLOW_MODEL`. Mettre `READFLOW_LLM=anthropic`
  pour utiliser Claude.
- **Mode économe** (`READFLOW_ECO=1`), pour les tests : prompt court, contexte réduit à la phrase
  précédente, réponses de 25 à 70 mots, une seule tentative, et cache gardé dans
  `data/llm_cache.json` (une aide déjà générée n'est jamais repayée). À mettre à 0 pour l'étude.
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

Les conditions se comparent sur les **textes de démonstration**. En usage d'étude (un cours), il n'y a ni
quiz ni questionnaire, et `tools/analyze.py` compte ces séances à part.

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

### Ajouter un PDF à un cours

Dans un cours, bouton **« Ajouter un PDF »**. Le PDF est gardé dans `documents/uploads/` (non versionné) :
ajouté une seconde fois, il est reconnu.

- **Diapos** (deviné tout seul) : la vraie page est affichée, schémas et formules compris, avec le texte
  à sa place par-dessus pour le regard, la sélection et les aides.
- **Texte** (article, polycopié) : le texte est extrait et nettoyé, puis un **aperçu modifiable** permet
  de supprimer ce qui ne doit pas être lu (auteurs, sommaire, références) :
  - en-têtes, pieds de page et numéros de page retirés ;
  - deux colonnes lues l'une après l'autre ;
  - mots coupés en fin de ligne recollés, lignes réunies en paragraphes ;
  - titres de sections repérés par la taille de police ;
  - accents des vieux PDF LaTeX réparés (« Th´eorie » → « Théorie ») ;
  - formules remplacées par « [formule] ».

  Au-delà de 1 500 mots, il est découpé en **parties d'environ 1 200 mots**, entre deux sections.

Le menu « ⋯ » d'un document change son affichage (diapos ou texte), le déplace ou le supprime.

Limites : les PDF scannés (images) sont refusés ; pas d'aide sur un schéma ou une image. Pour
l'évaluation, garder les textes de démonstration, qui ont un quiz vérifié.

### Ajouter un document au projet

Créer `documents/mon_texte.md` (format ci-dessous). Ajouter si possible
`documents/mon_texte.quiz.json` : une liste de `{"q": …, "choices": […], "answer": index}`.

```
# Titre du document
## Section
Paragraphe (une ligne vide entre deux paragraphes).
```
