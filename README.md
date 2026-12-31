# ReadFlow

**Une aide à la lecture qui s'adapte au regard.** ReadFlow suit les yeux d'un étudiant qui lit un cours, repère où il bloque, cherche pourquoi, et propose une aide courte au bon moment. Il apprend quelles aides lui réussissent, et repose les points difficiles à la séance suivante.

![La même phrase, deux lecteurs, deux aides](docs/images/meme-phrase-deux-lecteurs.png)

*Même texte, même phrase. En haut, le lecteur s'arrête sur un mot rare : on lui propose une définition. En bas, il revient à la phrase d'avant : on lui rappelle ce que désigne « Elle ».*

Projet du master 2 AI2D (Sorbonne Université), UE IA-ADAPT, 2026-2027. Carlos Felipe Sebastian Aldave Torres, Youssef Ben Cheikh, Riadh Ouazib.

## Essayer en deux minutes

Aucun eye tracker n'est nécessaire : **la souris peut jouer le rôle du regard**. Sans clé d'API, les aides sont factices et tout le reste fonctionne.

```bash
git clone https://github.com/Riadh-Ouazib/ReadFlow.git && cd ReadFlow
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env                       # y mettre une clé NVIDIA ou Anthropic pour de vraies aides
.venv/bin/uvicorn server.main:app
```

Ouvrir <http://localhost:8000/?demo=1>, choisir « Textes de démonstration », puis un texte.

1. Suivre le texte avec la souris, comme avec un doigt, pendant cinq phrases : ReadFlow apprend votre vitesse.
2. Relire une phrase deux ou trois fois, puis passer à la suivante : une aide apparaît dans la marge.
3. Appuyer sur **M** pour voir le calcul en direct, et ouvrir l'onglet « Profil » pour voir ce qui a été appris.

Eye tracker, PDF, touches, réglages, problèmes : [docs/UTILISATION.md](docs/UTILISATION.md).

## Comment ça marche

ReadFlow répond à trois questions, à chaque fixation du regard :

| Question | Réponse | Fichier |
|---|---|---|
| **1. Le lecteur est-il bloqué ici ?** | Une probabilité **P** : temps en trop par rapport à *sa* vitesse, relectures, fixations longues, terme rare, phrase complexe | [server/difficulty.py](server/difficulty.py) |
| **2. Pourquoi ?** | Une situation : **terme, phrase, lien, idée ou passage**. À égalité, le lecteur choisit entre deux boutons | [server/situation.py](server/situation.py) |
| **3. Faut-il l'interrompre ?** | Oui si **P × B ≥ C**. B : chance que cette aide réussisse à ce lecteur. C : ce que lui coûte une interruption | [server/session.py](server/session.py) |

![Les deux boucles d'adaptation](docs/images/deux-boucles.png)

- **Boucle courte**, pendant la lecture : quand aider, où, et avec quelle aide.
- **Boucle longue**, après chaque réaction et d'une séance à l'autre : préférences, tolérance aux interruptions, termes connus, points à revoir en QCM ([server/profile.py](server/profile.py), [server/review.py](server/review.py)).

**Le LLM rédige l'aide, il ne décide jamais** du moment, du passage ni du type. Et ReadFlow décrit des faits (« lue vite », « relue deux fois ») : il n'estime **ni attention ni émotion**.

## Où en est le projet

| | État au 31/12/2026 |
|---|---|
| Lecture, détection, situations, aides, profil, cours en PDF et diapos, révision | Fait. Plus de 300 tests automatiques, et des parcours complets dans le navigateur |
| Robustesse à un regard imprécis | Mesurée sur 300 vraies lectures : fiable jusqu'à un demi-interligne d'erreur |
| Apprentissage des préférences | Vérifié sur des lecteurs **simulés** seulement |
| Vrai eye tracker | Code écrit, **pas encore essayé sur l'appareil** |
| Étude avec des étudiants | Matériel prêt, **aucun participant passé** |

Limite principale : le regard seul est un signal faible (AUC d'environ 0,60 sur de vrais lecteurs). C'est pourquoi ReadFlow propose et n'impose jamais.

## Documentation

| Je veux… | Lire |
|---|---|
| installer, lire, ajouter un cours, brancher le Tobii | [Utilisation](docs/UTILISATION.md) |
| comprendre les choix : paramètres, adaptation, conflits | [Dossier de conception](docs/DOSSIER_CONCEPTION.md) ([PDF](docs/DOSSIER_CONCEPTION.pdf), [DOCX](docs/DOSSIER_CONCEPTION.docx)) |
| savoir ce qui est prouvé, et ce qui ne l'est pas | [Dossier d'évaluation](docs/DOSSIER_EVALUATION.md) ([PDF](docs/DOSSIER_EVALUATION.pdf), [DOCX](docs/DOSSIER_EVALUATION.docx)) |
| trouver un fichier, un message, un événement du journal | [Architecture](docs/ARCHITECTURE.md) |
| modifier le code, et savoir ce qu'il reste à faire | [Guide de développement](docs/GUIDE_DEVELOPPEMENT.md) |
| les détails des cours, des diapos et de la révision | [Conception : cours, diapos, révision](docs/CONCEPTION_COURS_DIAPOS_REVISION.md) |
| faire passer l'étude | [Étude pilote](evaluation/etude_pilote/README.md) |
| voir les expériences | [HMM](experiences/hmm/README.md), [robustesse](experiences/robustesse/README.md), [simulation](experiences/simulation/README.md) |
| préparer la vidéo et la soutenance | [Vidéo et soutenance](docs/VIDEO_ET_SOUTENANCE.md) |
| des idées pour la suite | [Idées](docs/IDEES.md) |
| le point de départ | [Proposition initiale](docs/Fiche-AI-Adapt%20_%20Proposition%20Initiale.md) |

## Commandes utiles

| Commande | Rôle |
|---|---|
| `.venv/bin/python -m pytest -q` | Tests. Quelques secondes, sans réseau ni matériel. Une partie a besoin de Node |
| `.venv/bin/python tools/analyze.py` | Résultats des séances enregistrées |
| `.venv/bin/python tools/replay.py logs/<fichier>.jsonl` | Rejouer une séance, avec d'autres réglages si besoin |
| `.venv/bin/python tools/simulate.py` | Comparer des façons de choisir l'aide sur des lecteurs simulés |
| `.venv/bin/python tools/latency.py` | Temps de calcul d'une décision |
| `.venv/bin/python tools/check_tobii.py` | Vérifier l'eye tracker |

## Vie privée

Tout reste sur l'ordinateur : profils, journaux et PDF ne sont jamais envoyés sur GitHub. Pour rédiger une aide, le fournisseur du LLM reçoit le passage, un peu de contexte, le niveau déclaré et la cause supposée du blocage. Jamais les positions du regard.
