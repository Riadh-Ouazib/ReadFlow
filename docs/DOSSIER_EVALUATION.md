# ReadFlow : dossier d'évaluation

**Comment savons-nous que ça marche, et où ça ne marche pas ?**

Aldave Torres Carlos Felipe Sebastian, Ben Cheikh Youssef, Ouazib Riadh
Master 2 AI2D, UE IA-ADAPT, janvier 2027
Code et documentation : <https://github.com/Riadh-Ouazib/ReadFlow>

> **Version de travail du 31/12/2026.** La validation technique est faite. L'étude avec des participants est prête mais pas encore passée : ses résultats sont signalés par **[à compléter]**.

## 1. En bref

ReadFlow suit le regard d'un étudiant qui lit un cours. Il estime la probabilité P qu'une phrase lui pose problème, cherche pourquoi (terme, phrase, lien, idée ou passage), et propose une aide si le bénéfice attendu dépasse le coût de l'interruption : **P × B ≥ C**. B est la chance que cette aide réussisse à ce lecteur, C ce que coûte le fait de l'interrompre.

| Question | Réponse aujourd'hui | Force de la preuve |
|---|---|---|
| Le calcul est-il assez rapide ? | Oui, 0,06 ms par décision | Mesuré |
| Supporte-t-il un regard imprécis ? | Oui, jusqu'à un demi-interligne d'erreur | Vraies lectures, erreur simulée |
| Le système apprend-il les préférences ? | Oui, 45 % puis 66 % d'aides utiles en 6 séances | Lecteurs simulés : vérifie le mécanisme seulement |
| Le regard révèle-t-il les difficultés ? | Un peu : AUC de 0,60 | 75 vrais lecteurs, cible indirecte |
| Un modèle plus complexe ferait-il mieux ? | Non, un HMM n'apporte rien | 75 vrais lecteurs, règle fixée avant |
| Est-ce utile et agréable pour un étudiant ? | **[à compléter]** | Étude pilote |

## 2. Choix des métriques

Nous évaluons chaque **couche** séparément [1]. Si le résultat final déçoit, on sait laquelle est en cause : le regard, la détection, la cause, la décision ou l'aide.

### 2.1 Détecter une difficulté : un problème de classification

| Métrique | Question | Pourquoi ici |
|---|---|---|
| **Précision** | Parmi les alertes, combien sont justes ? | La plus importante : une fausse alerte dérange le lecteur |
| **Rappel** | Parmi les vraies difficultés, combien sont trouvées ? | Secondaire : le lecteur peut toujours demander une aide lui-même |
| **F1** | Équilibre des deux | Pour comparer des versions |
| **AUC** | Une phrase difficile reçoit-elle une P plus haute qu'une facile ? | Ne dépend pas du seuil. 0,5 = hasard |
| **Brier et calibration** | Quand on annonce 80 %, est-ce vrai 8 fois sur 10 ? | La règle P × B ≥ C utilise la *valeur* de P, pas seulement un classement |

Nous n'utilisons **pas le taux de bonnes réponses**. Si une phrase sur dix est difficile, un système qui répond toujours « facile » a 90 % de bonnes réponses et n'aide personne. Nous n'avons pas non plus de RMSE ni de MAE : ReadFlow ne prédit aucune quantité continue.

### 2.2 Trouver la cause et choisir l'aide

| Métrique | Question |
|---|---|
| Part de **bonnes situations** | A-t-on trouvé pourquoi le lecteur bloque ? |
| Part d'**aides utiles** | L'aide porte-t-elle sur une vraie difficulté, avec le type qui convient ? |
| Part d'offres à **deux boutons** | Combien de fois le système dit-il « je ne sais pas trancher » ? |

### 2.3 Répondre à temps

| Métrique | Repère | Pourquoi |
|---|---|---|
| Durée d'une **décision** | bien moins que 100 ms | C'est la plus courte fixation prise en compte |
| Délai d'affichage de l'**indice** | moins de 100 ms | Au-delà, le regard est déjà ailleurs |
| Délai du **contenu** de l'aide | moins de 3 s | Il n'arrive qu'après un clic : le lecteur l'attend |

### 2.4 L'expérience du lecteur

| Métrique | Question | Pourquoi ici |
|---|---|---|
| **Quiz** : 4 questions sur un fait, 4 de raisonnement | Comprend-il mieux ? | C'est le but final |
| **NASA-TLX** [2], sans l'échelle « exigence physique », sans objet en lecture | Est-ce plus fatigant ? | Une aide non demandée peut coûter plus qu'elle n'apporte |
| **SUS** [3], 10 questions | Est-ce facile à utiliser ? | Questionnaire standard, comparable à d'autres outils |
| **Offres acceptées** et **gêne déclarée** | Le moment était-il bon ? | Un clic ne prouve pas l'utilité : on demande aussi l'avis |
| **Aide efficace** | Repart-il sans relire la phrase ? | Un comportement, pas une opinion |

## 3. Méthodologie

### 3.1 Quatre sources de données, quatre usages

| Source | Contenu | Ce qu'elle peut prouver | Ce qu'elle ne peut pas prouver |
|---|---|---|---|
| **PoTeC** [4], public | 75 étudiants, 12 textes scientifiques allemands, 900 lectures, environ 400 000 fixations | Le comportement du détecteur sur de vrais regards | L'effet des aides : il n'y en a pas |
| **Lecteurs simulés** | 120 lecteurs × 6 séances, sur les textes de ReadFlow | Que le profil apprend ce qu'il doit apprendre | Le comportement de vrais lecteurs : ils suivent nos hypothèses |
| **50 phrases étiquetées** | Termes, complexité, liens, formules | Que l'analyse du texte trouve les bonnes choses | Peu, tant qu'une seule personne a étiqueté |
| **Étude pilote** | 9 étudiants × 3 textes | L'utilité, la charge, l'acceptation | De petits effets, ou l'apprentissage sur plusieurs semaines |

### 3.2 Validation technique : séparer l'entraînement et le test

**Jamais le même lecteur des deux côtés.** Chacun a sa façon de lire. Si ses phrases sont à la fois dans l'entraînement et dans le test, le modèle reconnaît la personne, pas la difficulté.

- **Sur PoTeC** : validation croisée en 10 groupes de lecteurs. On apprend sur 9 groupes, on mesure sur le 10e. Les intervalles à 95 % viennent de 500 tirages de lecteurs avec remise.
- **Correction de l'attribution des lignes** (§ 3.3) : choisie sur 50 lecteurs, mesurée sur 25 autres.
- **Sur notre étude** : si nous réapprenons les poids de P, un participant est laissé de côté à chaque fois. S'il y a moins d'une centaine de phrases difficiles, nous gardons les poids de départ.

**Les règles de décision sont écrites avant les résultats.** Pour le HMM : au moins 0,02 d'AUC en plus, sur deux cibles, avec un intervalle au-dessus de 0. Pour la robustesse : au moins 80 % d'alertes identiques. Le code et les protocoles sont dans [experiences/](../experiences/hmm/README.md).

### 3.3 Robustesse

| Condition variée | Méthode |
|---|---|
| **Regard imprécis** | Erreur ajoutée à 300 lectures de PoTeC : tremblement (différent à chaque fixation) et décalage (calibration ratée). Les points passent dans le vrai code de ReadFlow |
| **Lecteurs différents** | Simulation : lecteurs ordinaires, lents avec beaucoup de retours, rapides qui sautent des mots |
| **Regard perdu, page changée, requêtes simultanées, journal coupé** | Tests automatiques et parcours dans le navigateur |
| **LLM lent, absent ou coupé** | La lecture continue, un message s'affiche, une aide coupée s'arrête à une phrase entière |

### 3.4 Étude avec des utilisateurs

Chacun lit trois textes d'environ 680 mots (657 à 693), un par condition. L'ordre et l'association texte-condition sont équilibrés.

| Condition | Ce que le lecteur a |
|---|---|
| Contrôle | Le texte seul |
| Manuel | Des aides, s'il les demande |
| Adaptatif | Les mêmes aides, plus celles que ReadFlow propose |

La comparaison qui compte est **adaptatif contre manuel** : les aides sont identiques, seule la proposition change. Le contrôle dit si une aide, quelle qu'elle soit, sert à quelque chose.

| Hypothèse | Mesure | But fixé avant |
|---|---|---|
| H1. Les difficultés repérées sont réelles | Précision contre les phrases marquées par le lecteur | ≥ 60 % |
| H2. Proposer ne fatigue pas plus | NASA-TLX, adaptatif moins manuel | proche de 0 ou négatif |
| H3. On comprend mieux | Quiz, adaptatif contre manuel et contrôle | différence positive |
| H4. L'outil est agréable | SUS | ≥ 70 / 100 |

Chaque participant est comparé **à lui-même**, pour effacer les différences de vitesse et de niveau. Les consignes sont lues mot à mot. Les règles d'exclusion sont écrites à l'avance. Déroulé complet : [protocole](../evaluation/etude_pilote/PROTOCOLE.md).

## 4. Résultats

### 4.1 Détection sur de vrais regards (PoTeC)

PoTeC ne dit pas quelles phrases étaient difficiles. Nous utilisons deux signes indirects : le lecteur revient-il sur la phrase, et lit-il hors de sa discipline ?

| Modèle | Va-t-il revenir ? (AUC) | Hors de sa discipline ? (AUC) |
|---|---|---|
| **Détecteur de ReadFlow** | **0,598** [0,567 ; 0,626] | **0,597** [0,552 ; 0,635] |
| HMM à 2 états | 0,582 [0,553 ; 0,610] | 0,607 [0,560 ; 0,651] |
| HMM à 3 états | 0,577 [0,547 ; 0,604] | 0,546 [0,506 ; 0,582] |
| Détecteur + HMM à 2 états | 0,600 (+0,002 [−0,006 ; +0,009]) | 0,603 (+0,006 [−0,005 ; +0,017]) |

**Le HMM n'est pas retenu** : le gain est loin des 0,02 demandés et les intervalles contiennent 0. En regardant ce qu'il a appris, on comprend pourquoi : son état « difficulté » est en fait l'état « je relis ».

![P et relecture sur PoTeC](images/eval-calibration-potec.png)

*Figure 1. P va dans le bon sens, mais l'écart est modeste. Une P de 0,9 ne veut pas dire « 90 % de chances de relire » : relire n'est qu'un signe parmi d'autres. La vraie calibration se mesurera contre les phrases marquées par nos participants.*

Deux autres enseignements :

- **Réapprendre les poids ne fait pas mieux** que nos poids choisis à la main (AUC −0,003 [−0,007 ; +0,001]).
- **Un terme inconnu ralentit vraiment.** Un lecteur d'une autre discipline passe 3,0 fois le temps attendu sur un terme de spécialiste, un expert 2,3 fois. L'écart propre aux termes est de +0,49 [0,30 ; 0,70]. C'est ce qui justifie de tenir compte de ce que *ce* lecteur connaît.

### 4.2 Cause du blocage et choix de l'aide (simulation)

| Qui choisit l'aide ? | Précision | Rappel | Bonne situation | Aides utiles |
|---|---|---|---|---|
| **ReadFlow** : situation et lecteur | 85 % | 40 % | 70 % | **57 %** |
| Table fixe, sans apprentissage | 77 % | 44 % | 69 % | 46 % |
| Préférence du lecteur seule | 88 % | 32 % | 65 % | 31 % |

![Apprentissage sur six séances](images/eval-apprentissage.png)

*Figure 2. Croiser la situation et le lecteur fait mieux que chacun des deux seul. Les séances portent sur des textes différents : on compare les courbes entre elles à la même séance.*

Le rappel de 40 % est en partie voulu : ReadFlow laisse au moins 40 secondes entre deux aides. Une offre sur cinq montre deux boutons, quand deux causes sont à égalité.

### 4.3 Analyse du texte (50 phrases)

| Indice | Précision | Rappel | F1 |
|---|---|---|---|
| Termes rares, lecteur débutant | 72 % | 67 % | 0,69 |
| Termes rares, lecteur avancé | 50 % | 64 % | 0,56 |
| Phrase complexe | 100 % | 75 % | 0,86 |
| Lien avec la phrase d'avant | 91 % | 91 % | 0,91 |
| Formule | 100 % | 100 % | 1,00 |

**Ces scores sont optimistes** : les étiquettes et les règles viennent du même auteur, un agent IA. Une personne de l'équipe doit étiqueter les mêmes phrases sans voir les siennes. Accord entre les deux (kappa de Cohen) : **[à compléter]**.

### 4.4 Robustesse à un regard imprécis

![Effet du filtre de confiance](images/eval-robustesse.png)

*Figure 3. Tremblement seul. Quand ReadFlow n'est pas sûr de la ligne lue, il ignore la fixation : ce choix retarde nettement la chute.*

| Erreur, en interlignes de 43 px | Alertes retrouvées | Alertes justes | Critère de 80 % |
|---|---|---|---|
| Tremblement 0,2 | 94 % | 97 % | atteint |
| Tremblement 0,3 | 92 % | 88 % | atteint |
| Tremblement 0,4 | 94 % | 72 % | **raté** |
| Tremblement 0,2 et décalage 0,5 | 83 % | 81 % | atteint, de peu |
| Tremblement 0,2 et décalage 0,7 | 78 % | 77 % | **raté** |

Conséquence pratique : avant de lire, l'écran de calibration doit afficher **moins de 0,5 interligne**, et si possible 0,3. À noter : quand le regard devient trop imprécis, ReadFlow ne se tait pas, il se trompe. Une ligne confondue crée une fausse relecture.

### 4.5 Temps de réponse

| Mesure | Résultat | Conditions |
|---|---|---|
| Décision après une fixation | médiane **0,06 ms**, 95 % sous 0,1 ms | 3 961 décisions, `tools/latency.py` |
| Affichage de l'indice | médiane 12 ms, maximum 713 ms | 22 indices, avec trois navigateurs ouverts en même temps |
| Contenu de l'aide après le clic | de 0,6 à 2,1 s | 8 appels réels, petit modèle de test |

### 4.6 Étude pilote

**[à compléter]** Participants : __ passés, __ gardés. Source du regard : __ Tobii, __ souris.

| | Contrôle | Manuel | Adaptatif | Adaptatif − manuel [intervalle à 95 %] |
|---|---|---|---|---|
| Quiz (0 à 1) | [à compléter] | [à compléter] | [à compléter] | [à compléter] |
| NASA-TLX (0 à 100) | [à compléter] | [à compléter] | [à compléter] | [à compléter] |
| SUS (0 à 100) | sans objet | [à compléter] | [à compléter] | [à compléter] |
| Durée de lecture (s) | [à compléter] | [à compléter] | [à compléter] | [à compléter] |

| Détection contre les phrases marquées | Précision | Rappel | F1 | AUC | Brier |
|---|---|---|---|---|---|
| Lectures sans offre (contrôle, manuel) | [à compléter] | [à compléter] | [à compléter] | [à compléter] | [à compléter] |
| Lectures adaptatives | [à compléter] | [à compléter] | [à compléter] | [à compléter] | [à compléter] |

Entretiens, deux ou trois phrases telles quelles : **[à compléter]**.

**Comment nous lirons ces chiffres**, écrit avant de les avoir :

- un intervalle qui contient 0 se lit « on ne sait pas », jamais « il n'y a pas d'effet » ;
- si le quiz monte mais que la charge monte aussi, l'aide est utile mais mal dosée : on regarde C et le délai entre deux offres ;
- si la précision est sous 60 % mais les offres bien acceptées, les aides plaisent sans répondre à une vraie difficulté : ce n'est pas un succès de la détection.

## 5. Analyse critique

### 5.1 Ce qui fonctionne bien

- **La combinaison situation et lecteur** est l'apport le plus net : 57 % d'aides utiles, contre 46 % et 31 % pour chaque moitié seule, en simulation.
- **Le système sait douter.** Il ignore une fixation incertaine, montre deux boutons à égalité, et garde le silence quand P × B est trop faible.
- **Tout est vérifiable.** Chaque décision s'affiche en direct (touche M), se retrouve dans le journal et se rejoue avec d'autres réglages.

### 5.2 Ce que l'évaluation a déjà corrigé

| Défaut trouvé | Comment | Correction |
|---|---|---|
| Un regard centré sur la ligne d'avant était ignoré, et 20 % des alertes perdues | Expérience de robustesse | A priori de lecture corrigé, 100 % retrouvées |
| « Ensuite » proposé comme terme à définir | Parcours dans le navigateur | Les mots-outils sont exclus |
| La charge mélangeait NASA-TLX et notre question sur la gêne, absente en contrôle | Relecture du calcul | Les deux sont séparées |
| La durée de lecture comptait la calibration et les questionnaires | Relecture d'un journal | Seule la lecture compte |

Sans ces mesures, l'étude aurait donné des chiffres faux sans que rien ne le montre.

### 5.3 Les limites

- **Le regard seul en dit peu.** Une AUC de 0,60 est un signal faible, et elle tombe à 0,49 pour prédire la compréhension d'un texte entier. C'est la raison de nos choix : ReadFlow *propose*, n'impose jamais, et le lecteur corrige.
- **Des lectures différentes se ressemblent.** Relire peut venir d'une difficulté, d'un intérêt ou d'une distraction. Le filtre écarte le survol et le regard immobile, pas la relecture par plaisir.
- **L'eye tracker n'a pas encore servi.** Tout ce qui est « regard » dans l'application a été testé à la souris, ou avec les données de PoTeC. **[à mettre à jour après l'essai du Tobii]**
- **Le petit modèle de langage se trompe parfois.** Nous avons vu un QCM avec deux réponses synonymes. Rien ne vérifie automatiquement le contenu des aides.
- **La boucle longue n'est vérifiée qu'en simulation.** Une étude en une seule visite ne peut pas la tester.
- **Une étude de 9 personnes** ne montre que de gros effets.

### 5.4 Les biais

| Biais | Effet possible | Ce que nous faisons |
|---|---|---|
| Lecteurs simulés écrits par nous | Résultats trop beaux | Annoncés comme une vérification du mécanisme |
| Étiquettes et règles du même auteur | F1 trop haut | Deuxième étiquetage humain, kappa |
| PoTeC : étudiants allemands, appareil de laboratoire | Meilleure précision du regard que chez nous | Expérience de robustesse |
| Participants étudiants et proches de nous | Envie de faire plaisir, niveau homogène | Consignes neutres, mesures de comportement en plus des avis |
| Une offre peut inciter à marquer la phrase | Précision gonflée en adaptatif | Détection mesurée à part sur les lectures sans offre |
| L'expérimentateur connaît la condition | Attitude différente | Consignes lues mot à mot |
| Effet de nouveauté | SUS trop haut | Signalé, pas corrigé |

### 5.5 Ce que nous ferions ensuite

1. **Plus de lectures étiquetées**, avec le vrai appareil, pour réapprendre les poids de P et vérifier sa calibration.
2. **Une étude sur plusieurs semaines** avec les vrais cours des étudiants : c'est la seule façon de juger la révision et le profil.
3. **Adapter la tolérance au regard mesuré** : utiliser l'erreur de calibration de chaque lecteur, au lieu d'une valeur fixe.
4. **Vérifier les aides** avec un second appel au LLM ou une relecture humaine.

D'autres pistes sont dans [IDEES.md](IDEES.md).

## 6. Refaire les mesures

| Mesure | Commande |
|---|---|
| Tests automatiques | `.venv/bin/python -m pytest -q` |
| Détecteur contre HMM | `.venv/bin/python -m experiences.hmm.comparer` |
| Robustesse | `.venv/bin/python -m experiences.robustesse.bruit` |
| Simulation | `.venv/bin/python tools/simulate.py --readers 120 --sessions 6` |
| Analyse du texte | `.venv/bin/python tools/check_text_rules.py` |
| Temps de décision | `.venv/bin/python tools/latency.py` |
| Étude, par condition | `.venv/bin/python tools/analyze.py --logs logs/etude` |
| Étude, détection | `.venv/bin/python tools/replay.py logs/etude/*.jsonl --score` |

Les données de PoTeC se téléchargent avec les commandes de [experiences/hmm](../experiences/hmm/README.md).

## Références

1. Paramythis A., Weibelzahl S., Masthoff J. (2010). *Layered evaluation of interactive adaptive systems.* UMUAI, 20.
2. Hart S., Staveland L. (1988). *Development of NASA-TLX.* Human Mental Workload.
3. Brooke J. (1996). *SUS: a quick and dirty usability scale.* Version française : Gronier G., Baudet A. (2021). *Psychometric evaluation of the F-SUS.* IJHCI, 37(16).
4. Jakobi D. et al. (2025). *PoTeC: a German naturalistic eye-tracking-while-reading corpus.* Behavior Research Methods, 57:211. <https://doi.org/10.3758/s13428-024-02536-8>
