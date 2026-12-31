# Étude pilote

Question : **une aide proposée au bon moment aide-t-elle mieux qu'une aide qu'il faut demander, ou que pas d'aide du tout ?**

| Fichier | Contenu |
|---|---|
| [PROTOCOLE.md](PROTOCOLE.md) | Le déroulé minute par minute, les consignes à lire mot à mot, les mesures et les hypothèses fixées à l'avance |
| [CONSENTEMENT.md](CONSENTEMENT.md) | La feuille à faire signer avant de commencer |
| [ordre_passage.csv](ordre_passage.csv) | Pour chaque participant : quel texte, dans quelle condition, dans quel ordre |
| `documents/etude_*.md` et `.quiz.json` | Les trois textes et leurs 8 questions (4 sur un fait, 4 de raisonnement) |

État : **le matériel est prêt, aucun participant n'est encore passé.**

## Avant le premier participant

- [ ] Relire les trois textes et leurs quiz : ils ont été rédigés avec un assistant IA, personne ne les a encore vérifiés.
- [ ] Faire relire la feuille de consentement par un enseignant.
- [ ] Demander à un enseignant si la licence de l'eye tracker permet d'enregistrer le regard pour une étude
      (celle du Tobii Eye Tracker 5 vise l'usage interactif).
- [ ] Mettre `READFLOW_ECO=0` dans `.env`, choisir le modèle définitif, puis relire une dizaine d'aides produites sur ces textes.
- [ ] Passer une fois tout le protocole entre nous, chronomètre en main (ces séances ne comptent pas).
- [ ] Geler le code : noter le commit utilisé (`git rev-parse --short HEAD`) et ne plus le changer pendant l'étude.

## Après

```bash
mkdir -p logs/etude && cp logs/P0*.jsonl logs/etude/      # sans les essais
.venv/bin/python tools/analyze.py --logs logs/etude --csv results/etude.csv
.venv/bin/python tools/replay.py logs/etude/*.jsonl --score
```

La première commande donne les moyennes et compare chaque participant à lui-même. La seconde mesure la détection contre
les phrases que les lecteurs ont marquées. Les journaux et les résultats restent hors de Git (`.gitignore`).
