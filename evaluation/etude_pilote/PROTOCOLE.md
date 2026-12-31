# Protocole de l'étude pilote

Version du 31/12/2026, écrite **avant** le premier participant. Toute modification se note en bas de page, avec sa date et sa raison.

## 1. En bref

| | |
|---|---|
| Participants | 9 étudiants (6 au minimum). Pas les auteurs du projet |
| Plan | Chacun lit 3 textes, un par condition. Ordre et association texte-condition : [ordre_passage.csv](ordre_passage.csv) |
| Durée | Environ 45 minutes, à confirmer au premier essai |
| Matériel | Un ordinateur, l'eye tracker (ou la souris, voir § 7), ReadFlow lancé en local |

**Trois conditions**

| Condition | Ce que le lecteur a |
|---|---|
| Contrôle | Le texte seul |
| Manuel | Des aides, seulement s'il les demande |
| Adaptatif | Les mêmes aides à la demande, plus celles que ReadFlow propose |

Adaptatif contre manuel isole ce que nous voulons mesurer : l'effet de la **proposition**, puisque les aides sont les mêmes.

**Pourquoi chacun passe les trois conditions.** Les étudiants lisent à des vitesses très différentes. En comparant chacun
à lui-même, cette différence disparaît. En échange, l'ordre peut jouer (fatigue, habitude) : chaque condition passe donc
aussi souvent en premier, en deuxième et en troisième, et chaque texte aussi souvent dans chaque condition.

## 2. Hypothèses et buts, fixés avant l'étude

| | Hypothèse | Mesure | But |
|---|---|---|---|
| H1 | ReadFlow repère de vraies difficultés | Part des phrases aidées que le lecteur a marquées ensuite (précision) | au moins 60 % |
| H2 | Proposer l'aide ne fatigue pas plus que la laisser demander | NASA-TLX brut, adaptatif moins manuel | différence proche de 0 ou négative |
| H3 | L'aide proposée fait mieux comprendre | Score au quiz, adaptatif contre manuel et contre contrôle | différence positive |
| H4 | Le système est agréable à utiliser | SUS en condition adaptative | au moins 70 sur 100 |

Secondaire : part des offres acceptées (but : 50 %), rappel, durée de lecture, gêne déclarée, aides efficaces par situation.

**Ce que 9 personnes permettent de dire.** Seuls de gros effets seraient visibles. L'étude est donc *exploratoire* : on
donne la différence moyenne, son intervalle à 95 % et la taille d'effet. Un intervalle qui contient 0 se lit « on ne sait
pas », jamais « il n'y a pas d'effet ».

## 3. Préparer la séance (avant l'arrivée)

1. `.env` : `READFLOW_ECO=0`, modèle définitif, `READFLOW_GAZE=tobii` si l'eye tracker est là.
2. `.venv/bin/python tools/check_tobii.py` : au moins 90 % d'échantillons valides.
3. `.venv/bin/uvicorn server.main:app` (sans `--reload`), page `http://localhost:8000` **sans rien après l'adresse** :
   les paramètres `?demo=1`, `?debug=1`, `?cooldown=…` changent le comportement.
4. Plein écran (F11), notifications coupées, même luminosité pour tous.
5. Imprimer le consentement et la fiche du § 8.

## 4. Déroulé

| Minutes | Étape |
|---|---|
| 0 – 5 | Accueil, consentement signé, trois questions : niveau d'études, français courant ou non, lunettes ou lentilles |
| 5 – 10 | Essai avec « Article : le mécanisme d'attention », **lecteur `essai`**, condition adaptative. Montrer comment demander une aide, puis à quoi ressemble une aide proposée. Quitter sans répondre aux questions |
| 10 – 20 | Texte 1 : calibration, lecture, phrases difficiles, quiz, charge, avis |
| 20 – 30 | Texte 2 |
| 30 – 40 | Texte 3 |
| 40 – 45 | Entretien (§ 6), remerciements |

**Avant chaque texte**, dans « Textes de démonstration » :

1. Lecteur : `P01`, `P02`… (jamais un prénom).
2. Demander : « Quel est votre niveau en biologie / économie / géologie ? » et régler **Votre niveau dans ce domaine**.
3. Régler la **condition** et la **source du regard**. Pause : « Jamais ».
4. Cocher **Vérifier la calibration**. Viser 0,3 interligne. Au-dessus de 0,5, recommencer : une alerte sur cinq ou plus serait fausse ou perdue ([mesure](../../experiences/robustesse/README.md)). Au troisième échec, voir § 7.

## 5. Consignes, à lire mot à mot

**Au début.** « Nous testons un logiciel, pas vous. Vous allez lire trois textes d'environ 700 mots, puis répondre à des
questions sur chacun. Lisez pour comprendre, à votre rythme, comme vous étudieriez un cours. Vous pouvez arrêter quand
vous voulez, sans donner de raison. Évitez de bouger beaucoup la tête pendant la lecture. »

**Condition contrôle.** « Pour ce texte, il n'y a pas d'aide. Cliquez sur *Terminer la lecture* quand vous avez fini. »

**Condition manuelle.** « Pour ce texte, vous pouvez demander de l'aide quand vous voulez : touche Espace pour la phrase que
vous regardez, double-clic sur un mot, ou sélection d'un passage. Rien ne vous sera proposé. »

**Condition adaptative.** « Pour ce texte, vous pouvez demander de l'aide de la même façon. Le logiciel peut aussi vous en
proposer une dans la marge. Vous êtes libre de l'accepter, de la refuser ou de l'ignorer. »

**Phrases difficiles.** « Cliquez sur toutes les phrases qui vous ont posé difficulté pendant la lecture, même un peu, et
même si aucune aide n'est apparue. »

Pendant la lecture, l'expérimentateur se tait et se place hors du champ de vision. Aux questions : « Faites comme si j'étais absent. »

## 6. Entretien (5 minutes)

1. Quelle lecture avez-vous préférée ? Pourquoi ?
2. Racontez un moment où une aide proposée est bien tombée. Et un moment où elle vous a gêné(e).
3. Une aide contenait-elle une erreur, ou quelque chose de trop simple ou de trop compliqué ?
4. Qu'est-ce qui vous ferait utiliser, ou ne pas utiliser, ReadFlow pour vos cours ?

Noter les phrases telles quelles, sans les interpréter.

## 7. Si quelque chose se passe mal

| Problème | Que faire |
|---|---|
| Calibration impossible | Passer à la **souris** pour les trois textes : « Suivez le texte avec le pointeur comme avec un doigt ». Le noter. Ces séances s'analysent à part |
| Regard perdu pendant la lecture | Continuer. Séance écartée de H1 si moins de 60 % des fixations sont attribuées à un mot (`pct_attribuees`) |
| Le LLM ne répond pas | L'application affiche un message d'erreur et la lecture continue. Le noter |
| Plantage | Recommencer **ce** texte seulement s'il a été lu moins d'une minute. Sinon, séance incomplète |
| Le participant veut arrêter | Arrêter, remercier, demander s'il veut que ses données soient effacées |

Règles d'exclusion fixées à l'avance : séance sans questionnaire, ou lecture de moins de 90 secondes (texte non lu).

## 8. Fiche à remplir (une par participant)

```
Participant : P__      Date : ________      Commit : ________      Expérimentateur : ________
Études : ____________  Français courant : oui / non    Lunettes / lentilles / rien
Source du regard : Tobii / souris

            condition      texte      niveau      calibration (interlignes)      remarques
Texte 1     _________      _____      ______      _________                       ____________________
Texte 2     _________      _____      ______      _________                       ____________________
Texte 3     _________      _____      ______      _________                       ____________________
```

## 9. Analyse

1. **Copier** les journaux `P0*.jsonl` dans `logs/etude/` (les essais n'y vont pas).
2. **Effet global** : `tools/analyze.py --logs logs/etude`. Le bloc « Chaque participant comparé à lui-même » répond à H2 et H3.
3. **Détection** : `tools/replay.py logs/etude/*.jsonl --score` donne précision, rappel, F1, AUC, score de Brier et
   calibration contre les phrases marquées. Les séances contrôle et manuelles comptent aussi, et ce sont les plus
   sûres : aucune offre n'y influence le lecteur. En adaptatif, une offre peut l'inciter à marquer la phrase. On donne donc
   deux chiffres, un pour `logs/etude/*_controle_*.jsonl logs/etude/*_manuel_*.jsonl`, un pour
   `logs/etude/*_adaptatif_*.jsonl`. Un lecteur qui n'a marqué aucune phrase ne compte pas ici.
4. **Si l'on réapprend les poids** du détecteur : apprendre sur tous les participants sauf un, tester sur celui qui reste,
   et recommencer. Jamais le même participant des deux côtés.
5. **Robustesse** : refaire l'étape 3 sans le premier texte de chacun (effet d'habitude), puis sans les séances à la souris.

## 10. Limites connues d'avance

- **Peu de monde**, des étudiants volontaires, sans doute proches de nous : ils peuvent vouloir nous faire plaisir.
- **Une seule visite** : l'étude mesure la boucle courte. Le profil part de zéro, donc elle ne dit rien de l'apprentissage
  entre les séances ni de la révision.
- **Des textes courts** : au plus quelques aides par lecture, à cause des 20 s de départ et des 40 s entre deux aides.
- **Trois sujets différents** : longueur, phrases et coût de lecture sont proches (vérifié par `tests/test_study_material.py`),
  mais le nombre de termes rares varie, et un participant peut connaître un des sujets.
- **Les phrases marquées après coup** ne sont pas une vérité parfaite : on oublie, ou on ne sait pas qu'on n'a pas compris.
- **L'expérimentateur connaît la condition** de chaque lecture : d'où les consignes lues mot à mot.

---

Modifications : aucune.
