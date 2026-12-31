# Utiliser ReadFlow

Installation, eye tracker, PDF, réglages. Pour une présentation du projet : [README](../README.md).

## Installer et lancer

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env
.venv/bin/uvicorn server.main:app
```

Ouvrir <http://localhost:8000>. Il faut Python 3.10 ou plus récent.

| Réglage de `.env` | Effet |
|---|---|
| `NVIDIA_API_KEY` ou `ANTHROPIC_API_KEY` | Fournisseur des aides. **Sans clé, les aides sont factices** et tout le reste fonctionne |
| `READFLOW_LLM` | `nvidia`, `anthropic` ou `mock` (aides factices) |
| `READFLOW_MODEL` | Changer de modèle |
| `READFLOW_ECO` | `1` : prompts courts, réponses brèves, cache sur disque, pour les tests. `0` : pour l'étude et la démonstration |
| `READFLOW_PREFETCH` | `1` : prépare l'aide dès l'offre. Plus rapide, mais payée même si elle est refusée |
| `READFLOW_GAZE` | `tobii` : utiliser l'eye tracker |

## Une séance

1. **Accueil** : écrire son prénom en haut à droite, puis ouvrir un cours, ou « Textes de démonstration ». Les « Réglages de la séance » donnent le niveau, la condition, la source du regard, la pause et la calibration.
2. **Révision** : dans un cours, trois questions au plus sur les points difficiles des séances précédentes. On peut passer.
3. **Lecture**. Une aide peut apparaître dans la marge : « Voir », « Non », ou ne rien faire.
4. **Fin**. Dans un cours : la liste des points à garder. Sur un texte de démonstration : phrases difficiles, quiz, charge, avis.

L'espace d'un cours : reprendre où l'on s'était arrêté, réviser, ajouter un PDF.

![Espace d'un cours, avec ses documents et ses points à revoir](images/espace-de-cours.png)

Pendant la lecture, une aide proposée dans la marge. Le texte ne bouge pas.

![Une définition proposée à côté de la phrase concernée](images/lecture-adaptative.png)

À la fin, les points gardés pour la séance suivante. On décoche ce qui est déjà clair.

![Liste des points à revoir à la fin d'une séance](images/fin-de-seance.png)

| Pour… | Faire |
|---|---|
| Une aide sur la phrase regardée | **Espace**, ou « Aide ici » |
| Une définition | double-clic sur le mot |
| Une aide sur un passage | le sélectionner |
| Garder un passage pour la prochaine fois | **R**, ou « À revoir » |
| Changer de diapo | **←** et **→** |
| Voir le raisonnement du système | **M** |
| Voir le point de regard | **G** |
| Fermer une aide | **Échap** |
| Voir et corriger ce que ReadFlow a appris | onglet « Profil » |

L'onglet « Profil » montre tout ce qui a été appris, et tout se corrige :

<img src="images/profil-ouvert.png" alt="Onglet Profil : fréquence et longueur des aides, niveau, réussite estimée par situation" width="340">

L'assistant (onglet « Assistant ») sait quelle phrase est regardée : « je ne comprends pas ça » suffit.

**Conditions** : *adaptatif* (aides proposées et à la demande), *manuel* (à la demande seulement), *contrôle* (aucune aide). Pour étudier, garder *adaptatif*.

## Source du regard

| Source | Usage |
|---|---|
| **Souris** | Suivre le texte avec le pointeur, comme avec un doigt |
| **Souris + bruit d'eye tracker** | Même chose, avec l'erreur d'un vrai appareil |
| **Souris via le serveur** | Teste tout le chemin du Tobii sans l'appareil (plein écran) |
| **Tobii** | L'eye tracker |

## Eye tracker Tobii

> Le code pour l'eye tracker est écrit et testé sans matériel. **Il n'a pas encore été essayé sur l'appareil** (31/12/2026).

**Tobii Eye Tracker 5 ou 4C, sous Linux.** Tobii ne publie pas de pilote Linux pour ces modèles. Le script reprend les paquets Tobii d'un dépôt communautaire (version figée, empreintes vérifiées) :

```bash
bash tools/install_tobii5.sh                 # service USB (sudo) et bibliothèque dans vendor/
# débrancher puis rebrancher l'appareil
.venv/bin/python tools/check_tobii.py        # modèle, fréquence, part d'échantillons valides
```

Le paquet `tobii_engine` n'est volontairement pas installé : il contient des micrologiciels de l'ancienne génération et pourrait tenter une mise à jour de l'appareil.

**Tobii Pro (Spark, Nano, Fusion…)** : calibrer avec Tobii Pro Eye Tracker Manager, puis installer `tobii-research` (Python 3.10, environnement `.venv-tobii/`).

**Ensuite**, dans les deux cas : `READFLOW_GAZE=tobii` dans `.env`, relancer, plein écran (F11), choisir **Tobii** et cocher **Vérifier la calibration**. L'erreur affichée doit rester **sous 0,5 interligne**, et si possible sous 0,3 ([mesure](../experiences/robustesse/README.md)).

La licence du Tobii Eye Tracker 5 vise l'usage interactif, pas l'enregistrement du regard pour une étude : poser la question avant toute collecte.

## Ajouter un PDF à un cours

Bouton « Ajouter un PDF ». ReadFlow devine le type, que l'on peut changer ensuite dans le menu « ⋯ ».

| | Diapos | Texte |
|---|---|---|
| Pour | cours en diapositives | article, polycopié, sujet |
| On voit | la vraie page, schémas compris | le texte nettoyé, modifiable avant l'import |
| Longueur | une page à la fois | coupé en parties d'environ 1 200 mots |

Limites : les PDF scannés sont refusés, et il n'y a pas d'aide sur un schéma. Les PDF restent sur l'ordinateur, dans `documents/uploads/`.

## Ajouter un texte au projet

`documents/mon_texte.md` :

```
# Titre
## Section
Un paragraphe. Une ligne vide sépare deux paragraphes.
```

Et, si possible, `documents/mon_texte.quiz.json` : `[{"q": "…", "choices": ["…", "…"], "answer": 0}]`.

## Réglages cachés, pour les tests et la démonstration

| Adresse | Effet |
|---|---|
| `?demo=1` | Aides beaucoup plus fréquentes |
| `?cooldown=15&warmup=5&pending=3&cost=0.25&pause=1` | Chaque délai à la main (secondes ; `pause` en minutes) |
| `?debug=1` | **D** : panneau de réglages. **W** : forcer une difficulté sur la phrase regardée |

Ils sont écrits dans le journal. **Ne pas les utiliser pendant l'étude.**

## Où sont mes données ?

Tout reste sur l'ordinateur : `profiles/` (ce qui a été appris), `logs/` (journaux), `documents/uploads/` (PDF). Pour une aide, seuls partent vers le fournisseur du LLM : le passage, un peu de contexte, le niveau déclaré et la cause supposée du blocage. Pour tout effacer : supprimer les fichiers à votre nom dans `profiles/` et `logs/`.

## Si ça ne marche pas

| Problème | Solution |
|---|---|
| Aucune aide n'apparaît | Lire d'abord 5 phrases normalement, puis relire une phrase. La touche **M** dit pourquoi le système se tait |
| « [Mode hors ligne] » | Pas de clé dans `.env`, ou `READFLOW_LLM=mock` |
| Le LLM ne répond pas | La lecture continue. Vérifier la clé et le réseau |
| Le regard tombe à côté | Refaire la calibration ; plein écran ; ne pas bouger la fenêtre |
| Tobii absent du menu | `READFLOW_GAZE=tobii`, relancer, puis `tools/check_tobii.py` |
