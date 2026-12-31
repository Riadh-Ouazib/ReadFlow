# ReadFlow : dossier de conception

**Une aide à la lecture qui s'adapte au regard**

Aldave Torres Carlos Felipe Sebastian, Ben Cheikh Youssef, Ouazib Riadh
Master 2 AI2D, UE IA-ADAPT, janvier 2027
Code et documentation : <https://github.com/Riadh-Ouazib/ReadFlow>

## 1. Le projet en bref

### 1.1 Le besoin

Un étudiant qui lit un cours seul bloque souvent sans demander d'aide. Chercher un mot ailleurs casse la lecture, et on ne sait pas toujours *ce qui* bloque : un terme, la phrase, ou le lien avec la phrase d'avant.

ReadFlow suit le regard pendant la lecture. Il repère les endroits où le lecteur semble bloqué, propose une aide courte au bon moment, et apprend quelles aides lui réussissent. Les points difficiles reviennent ensuite en questions à la séance suivante.

**À qui s'adresse ReadFlow ?** À tout étudiant qui étudie un cours en français sur ordinateur. Son niveau n'est pas supposé : il est déclaré au départ, puis corrigé par son comportement. L'outil est conçu pour tout étudiant, mais il n'a encore été testé que par nous.

### 1.2 Trois questions, deux boucles

À chaque instant, ReadFlow répond à trois questions séparées :

1. **Le lecteur est-il bloqué ici ?** Une probabilité P, tirée du regard et du texte.
2. **Pourquoi ?** Une situation parmi cinq : terme, phrase, lien, idée, passage.
3. **Faut-il proposer une aide ?** Oui si ce qu'elle peut apporter dépasse ce que coûte une interruption.

![Les deux boucles d'adaptation](images/deux-boucles.png)

*Figure 1. La boucle courte décide pendant la lecture. La boucle longue corrige le modèle du lecteur après chaque réaction.*

Un principe traverse tout le projet : **le LLM rédige, il ne décide jamais.** Le moment, le passage et le type d'aide sont choisis par des règles et des probabilités que l'on peut afficher, rejouer et tester.

### 1.3 Un exemple : la même phrase, deux lecteurs

Camille et Sam lisent le même cours sur la photosynthèse et ralentissent sur la même phrase : « Elle le prend à l'eau, dont la molécule est cassée : c'est la photolyse de l'eau. »

![Même phrase, deux lecteurs, deux aides](images/meme-phrase-deux-lecteurs.png)

*Figure 2. Captures réelles de l'application. A (Camille) s'arrête sur un mot rare : on lui propose une définition. B (Sam) revient lire la phrase d'avant : on lui rappelle ce que désigne « Elle ». Le regard est joué à la souris.*

Un système qui n'utiliserait que le texte donnerait la même aide aux deux. Un système qui n'utiliserait que la préférence de chacun ignorerait ce qui bloque *ici*. ReadFlow croise les deux.

### 1.4 Consigne donnée au lecteur

> « Lisez normalement, à votre rythme. Si un passage semble vous poser problème, une aide vous sera proposée discrètement dans la marge. Vous pouvez l'accepter, la refuser ou l'ignorer. Vous pouvez aussi demander une aide vous-même : touche Espace pour la phrase que vous regardez, double-clic sur un mot, ou sélection d'un passage. »

## 2. Des traces brutes aux paramètres

### 2.1 Du point de regard au mot

| Étape | Méthode | Valeurs |
|---|---|---|
| 1. Point de regard | Position (x, y) à l'écran, moyenne glissante | 4 échantillons |
| 2. Fixation | Algorithme I-DT [1] : le regard reste dans une petite zone assez longtemps | dispersion ≤ 50 px, durée ≥ 100 ms |
| 3. Ligne | P(ligne) ∝ proximité verticale × ordre de lecture attendu | fixation **ignorée** si P < 0,7 |
| 4. Mot | Mot le plus proche sur cette ligne | tolérance de 40 px sur les côtés |
| 5. Mouvement | Avance, relecture (recul d'au moins 3 mots), retour à la ligne, saut de bloc | le retour à la ligne n'est pas une relecture |

L'étape 3 est la plus fragile : une erreur d'une ligne invente une fausse relecture. Nous préférons perdre une fixation que la compter au mauvais endroit. Avant de lire, une vérification en 5 points mesure l'erreur en interlignes et corrige le décalage moyen. Au-delà d'un demi-interligne, on recommence (mesure au § 7.2).

Autres traces enregistrées : clics, sélections, aides demandées, réponses aux offres, passages marqués « à revoir », réponses aux questions, changements de diapo.

### 2.2 Le temps attendu : comparer le lecteur à lui-même

Lire lentement un mot long et rare est normal [2]. On calcule donc d'abord le temps *attendu*.

> coût(mot) = 1 + 0,06 × (longueur − 5) + 0,12 × (4,5 − fréquence), borné entre 0,3 et 2,5
>
> temps attendu(phrase) = vitesse du lecteur × somme des coûts de ses mots

La fréquence est sur une échelle de 0 à 8 (bibliothèque `wordfreq`). La vitesse du lecteur, en millisecondes par unité de coût, est la médiane de ses phrases lues d'une traite. Elle est gardée d'une séance à l'autre.

**Exemple.** Une phrase coûte 12 unités et ce lecteur met 230 ms par unité : temps attendu 2,8 s. S'il y passe 7,9 s, le temps en trop vaut log₂(7,9 / 2,8) = 1,5.

### 2.3 Ce que l'on sait du texte avant la lecture

Quatre indices sont calculés pour chaque phrase, par des règles et sans LLM : ses **termes rares** (le seuil dépend du niveau du lecteur, et les termes qu'il connaît déjà sont retirés), si elle est **complexe** (longue, plusieurs subordonnées, négation), si elle **renvoie à la phrase d'avant** (« Il… », « Ces scores… »), si elle contient une **formule**.

### 2.4 La probabilité de difficulté P

> P = sigmoïde(−3 + 1,5 × temps en trop + 0,9 × relectures + 0,6 × fixations longues + 0,7 × terme rare + 0,4 × phrase complexe)

| Indice | Calcul | Bornes |
|---|---|---|
| Temps en trop | log₂(temps passé / temps attendu) | 0 à 3 |
| Relectures | retours dans la phrase, ou de cette phrase vers la précédente | 0 à 4 |
| Fixations longues | plus de 2 fois la médiane du lecteur, et plus de 400 ms | 0 à 4 |
| Terme rare | rareté du terme le plus rare que **ce** lecteur ne connaît pas | 0 à 1 |
| Phrase complexe | oui ou non | 0 ou 1 |

Avec moins de 8 fixations sur la phrase (5 sur une diapo), P est ramenée vers 5 % : on ne conclut pas sur deux regards. Le texte seul ne suffit jamais : sans signe dans le regard, P reste entre 0,05 et 0,13.

**Suite de l'exemple.** Temps en trop 1,5, deux relectures, aucune fixation longue, un terme très rare (1), phrase simple : −3 + 2,25 + 1,8 + 0 + 0,7 + 0 = 1,75, donc **P = 0,85**.

Deux cas sont écartés, car le regard ressemble alors à autre chose qu'une difficulté : la phrase est **survolée** (plus de 60 % des mots sautés, vite, sans retour), ou le **regard n'avance plus** (la moitié du temps passée sur un mot très courant).

### 2.5 La situation : pourquoi ça bloque ?

Chaque situation reçoit des points. La plus forte l'emporte.

| Situation | Le regard montre… (0 à 2) | Le texte montre… (0 ou 1) |
|---|---|---|
| **Terme** | le temps en trop est concentré sur un mot inconnu du lecteur | ce mot est rare |
| **Phrase** | 1 ou 2 relectures de la phrase | elle est complexe |
| **Lien** | un retour vers la phrase d'avant | elle commence par « Il », « Ce »… |
| **Idée** | plusieurs longs arrêts dans la phrase | elle contient une formule |
| **Passage** | une autre phrase du paragraphe a déjà bloqué | au moins 3 termes inconnus dans le paragraphe |

Le regard pèse deux fois plus que le texte : le texte est le même pour tous, le regard est celui de ce lecteur. Un terme connu ne rapporte aucun point. **À égalité, on ne devine pas** : l'offre montre deux boutons et le lecteur choisit.

## 3. Les paramètres modélisés et leur évolution

### 3.1 Pendant la lecture (boucle courte)

| Paramètre | Mise à jour |
|---|---|
| Temps, relectures, fixations longues par phrase | à chaque fixation |
| Vitesse du lecteur | à chaque phrase lue d'une traite |
| P et situation de la phrase en cours | à chaque fixation |
| Phrases déjà difficiles dans le paragraphe | à chaque offre, corrigé en cas de refus |

### 3.2 D'une réaction et d'une séance à l'autre (boucle longue)

| Paramètre | Départ | Ce qui le fait évoluer |
|---|---|---|
| **B(s, a)** : chance que l'aide *a* réussisse à ce lecteur dans la situation *s*. Loi Beta(a, b), B = a / (a + b) | 0,60 pour l'aide conseillée, 0,50 pour la deuxième, 0,40 pour les autres | acceptée : a + 1. Refusée : b + 1. Ignorée : b + 0,5. Puis, si le lecteur repart sans relire : a + 0,5 ; s'il bute encore : b + 0,5 |
| **C** : coût d'une interruption | 0,42 (0,50 ou 0,30 selon la fréquence d'aide souhaitée) | + 0,03 si moins de 30 % des 8 dernières offres sont acceptées, − 0,02 au-dessus de 70 % (à partir de 4 offres). − 0,015 à chaque aide demandée. Quiz réussi + 0,02, raté − 0,03. Toujours entre 0,15 et 0,60 |
| Poids de P | valeurs du § 2.4 | régression logistique en ligne, pas de 0,05 : offre acceptée ou aide demandée = vraie difficulté, refus = fausse alerte |
| Niveau, **par cours** | déclaré | corrigé par le lecteur |
| Termes connus, par cours | aucun | définition acceptée : le terme devient connu. Redemandée : il ne l'est plus |
| Longueur des aides | moyenne | boutons « plus court » et « plus détaillé » |
| **P(su)** : maîtrise de chaque point à revoir (BKT [3]) | 0,20 | question juste ou fausse, voir § 3.3 |
| Utilité du signal « lu vite » | Beta(2, 2) | accepté ou question ratée ensuite : + ; refusé ou question réussie : − |
| Délai du repère de reprise | 8 s | × 0,85 s'il sert, × 1,3 sinon |

**Une offre qui n'a pas été vue n'apprend rien.** Si elle est restée hors de l'écran, ce n'est pas un refus.

**L'acceptation ne suffit pas.** Un système récompensé seulement par les clics apprendrait à proposer des aides faciles et fréquentes. Nous ajoutons deux signes de compréhension : le lecteur repart-il sans relire, et répond-il juste ensuite ?

### 3.3 La maîtrise des points à revoir

Chaque point difficile d'un cours est suivi par un BKT (*Bayesian Knowledge Tracing*), avec P(L₀) = 0,2, P(T) = 0,3, P(S) = 0,1 et P(G) = 0,25. P(G) correspond à une chance sur quatre de tomber juste au hasard dans un QCM à 4 choix.

| Étape | Calcul | P(su) |
|---|---|---|
| Au départ | P(L₀) | 0,20 |
| Bonne réponse | 0,20 × 0,9 / (0,20 × 0,9 + 0,80 × 0,25) | **0,47** : pas encore su |
| Avant l'essai suivant | 0,47 + 0,53 × 0,3 (il a pu apprendre entre-temps) | 0,63 |
| Deuxième bonne réponse | 0,63 × 0,9 / (0,63 × 0,9 + 0,37 × 0,25) | **0,86** ≥ 0,85 : su |

Il faut donc deux bonnes réponses de suite. Un point raté revient à la séance suivante. Limite connue : le BKT classique ne modélise pas l'oubli.

## 4. Ce qui s'adapte, et selon quels critères

### 4.1 Boucle courte

| Élément adapté | Critère |
|---|---|
| **Moment** de l'aide | P × B ≥ C, puis fin de la phrase (ou 5 s d'attente) |
| **Endroit** | la phrase, le mot ou le paragraphe, selon la situation |
| **Type** d'aide | la situation, puis l'aide de cette situation qui a le meilleur B pour ce lecteur |
| **Contenu** | le LLM reçoit le passage, le type d'aide, la cause du blocage, le niveau et la longueur voulue |
| **Intrusivité** | trois paliers : indice discret, offre dans la marge, contenu si accepté |
| **Repère de reprise** | le regard revient après une longue absence : le dernier mot lu est montré quelques secondes |

**La règle P × B ≥ C** vient de l'utilité espérée [4] : on interrompt si le bénéfice attendu dépasse le coût. Au départ, il faut P ≥ 0,70 pour l'aide conseillée (0,70 × 0,60 = 0,42) et P ≥ 0,84 pour la deuxième.

| Situation | Aides possibles, dans l'ordre de départ |
|---|---|
| Terme | définition, exemple, explication |
| Phrase | reformulation, explication, exemple, mots-clés |
| Lien | rappel du lien, explication, reformulation |
| Idée | exemple, explication, reformulation |
| Passage | résumé, mots-clés, explication |

**Comment un comportement change la suite.** Sam refuse deux fois le « rappel du lien ».

| | B(lien, rappel) | B(lien, explication) | Décision |
|---|---|---|---|
| Départ | 3 / 5 = 0,60 | 0,50 | rappel si P ≥ 0,70 |
| 1er refus | 3 / 6 = 0,50 | 0,50 | rappel si P ≥ 0,84 |
| 2e refus | 3 / 7 = 0,43 | **0,50** | **l'explication passe devant** |

Si l'explication est refusée aussi, il faudrait P ≥ 0,98 pour proposer encore quelque chose : en pratique, ReadFlow se tait dans cette situation. Les autres situations ne changent pas.

![Bandeau montrant le calcul](images/bandeau-du-modele.png)

*Figure 3. La touche M affiche le raisonnement en direct. Une deuxième phrase du même paragraphe résiste : la situation devient « passage », et l'aide serait un résumé. Mais P × B = 0,39 reste sous C = 0,42 : ReadFlow se tait. Le trait orange marque la probabilité qu'il faudrait atteindre.*

### 4.2 Boucle longue

| Élément adapté | Critère |
|---|---|
| Aide préférée par situation | B(s, a) |
| Fréquence des aides | C et délai entre deux offres (40 s au départ, entre 15 et 120 s) |
| Retrait progressif | quiz réussi : C augmente, donc moins d'aides |
| Définitions | un terme connu n'est plus proposé |
| **Questions de la séance suivante** | 1 à 3 points dont P(su) est la plus basse |
| Proposition « Diapo lue vite. À revoir ? » | degré de survol × utilité de ce signal pour ce lecteur ≥ 0,25 |
| Pause | rythme choisi par le lecteur, « jamais » au départ. Après deux reports, un rythme plus long est proposé |

![Passage survolé](images/diapo-lue-vite.png)

*Figure 4. Une diapo riche en termes nouveaux a été quittée très vite. ReadFlow décrit un fait (« lue vite ») et propose de la garder. Il ne dit jamais que le lecteur n'est pas attentif : il n'en sait rien.*

![Question de révision](images/revision-question.png)

*Figure 5. La séance suivante commence par une question sur ce point. Le lecteur peut signaler une question mal posée.*

### 4.3 Un scénario complet

1. Camille crée l'espace « Sciences cognitives » et y dépose les diapos de son cours. Elle se déclare débutante.
2. Elle lit. Au bout de deux minutes, elle s'arrête sur « labile ». P monte à 0,81. Un point discret apparaît dans la marge, puis « Définition ? pour labile » à la fin de la phrase.
3. Elle accepte, lit deux lignes, et repart sans revenir en arrière. B(terme, définition) passe de 0,60 à 0,69, et « labile » entre dans ses termes connus.
4. Elle traverse la diapo suivante en quelques secondes. « Diapo lue vite. À revoir ? » Elle accepte.
5. À la fin, une liste de deux points, qu'elle peut décocher.
6. Trois jours plus tard, la séance s'ouvre sur deux questions. Elle répond juste à l'une, faux à l'autre. La seconde reviendra.
7. Dans l'onglet « Profil », elle voit tout ce que ReadFlow a appris et peut le corriger.

## 5. Les conflits entre adaptations

| Conflit | Règle | Pourquoi |
|---|---|---|
| Deux situations à égalité | Deux boutons, le lecteur choisit | Il sait mieux que nous ce qui l'a bloqué |
| Plusieurs interruptions en même temps | **Une seule à la fois**, dans cet ordre : aide demandée, aide proposée, passage survolé, pause | La demande du lecteur passe toujours en premier |
| Une question est affichée et une aide devient utile | La question s'efface. Un survol sans réponse reste dans la liste de fin, décoché | On ne perd pas l'information |
| Aides trop rapprochées | 40 s au moins entre deux offres, une seule par phrase, aucune pendant les 20 premières secondes | Limiter l'intrusion |
| P change entre l'indice et l'offre | La règle est revérifiée au moment d'afficher l'offre | Le lecteur a pu comprendre seul |
| Préférence déclarée contre comportement | Le déclaré compte comme une acceptation (ou deux refus) au départ, le comportement s'ajoute et finit par l'emporter | Le profil montre les deux |
| Aides acceptées mais quiz raté | C baisse après le quiz, B dépend aussi de la relecture | La compréhension compte, pas seulement le clic |
| Réglage du lecteur contre apprentissage | Le lecteur gagne : un type d'aide décoché n'est plus jamais proposé | Il garde le contrôle [5] |

Pour un même élément, les critères se combinent par une seule formule. Le regard et le texte agissent sur P, l'historique agit sur B, la tolérance aux interruptions agit sur C, et **tout se rencontre dans P × B ≥ C**.

## 6. Les données à collecter

### 6.1 Ce que chaque séance enregistre

Un journal par séance : fixations (ligne, mot, confiance, mouvement), P et ses indices, situation et points, offres et réponses, aides efficaces ou non, passages marqués, réponses aux questions, erreur de calibration. Il permet de **rejouer** une séance avec d'autres réglages sans refaire venir le lecteur (`tools/replay.py`).

### 6.2 Pour entraîner quoi, et combien ?

| Modèle | Données | Volume visé | Si on ne l'atteint pas |
|---|---|---|---|
| Les 6 poids de P | Phrases lues, étiquetées « difficile » ou non par le lecteur à la fin du texte | 9 personnes × 3 textes × 38 phrases ≈ **1 000 phrases**. À 10 % de phrases difficiles, une centaine de cas positifs pour 6 poids | On garde les poids de départ, choisis à la main |
| B, C, termes connus | Réactions de chaque lecteur | Aucun entraînement préalable : l'apprentissage se fait en ligne, à partir d'un a priori | Sans objet |
| Prédicteur de demandes d'aide (« dans 4 s, il va demander ») | Fenêtres de 2,5 s suivies ou non d'une demande | Au moins 70 demandes réelles, soit une cinquantaine de séances | **Il reste éteint** : il est calculé et enregistré, mais ne compte pas dans la décision. C'est le cas aujourd'hui |
| BKT | Réponses aux questions de révision | Paramètres fixés, pas appris | Sans objet |

En attendant nos propres données, nous avons utilisé un corpus public de lecture, PoTeC [6] : 75 lecteurs, 12 textes scientifiques en allemand, mouvements oculaires réels.

### 6.3 Une piste testée puis écartée : le HMM

Un modèle de Markov caché semblait adapté : la difficulté est un état caché, le regard en est la trace. Nous l'avons donc construit et comparé à notre détecteur sur 900 lectures de PoTeC, avec des lecteurs jamais vus à l'entraînement. **La règle de décision était écrite avant les résultats** : au moins 0,02 d'AUC en plus sur deux cibles.

| Cible | Détecteur | HMM à 2 états | Détecteur + HMM |
|---|---|---|---|
| Le lecteur va-t-il revenir sur cette phrase ? | 0,598 | 0,582 | 0,600 (écart + 0,002 [−0,006 ; + 0,009]) |
| Lit-il hors de sa discipline ? | 0,597 | 0,607 | 0,603 (écart + 0,006 [−0,005 ; + 0,017]) |

Le gain est nul. Le HMM a appris un état « je relis », pas un état « je ne comprends pas ». **Il n'entre donc pas dans ReadFlow.** Détails et code : [experiences/hmm](../experiences/hmm/README.md).

Ces chiffres disent aussi autre chose : sur de vrais regards, prédire une relecture est difficile (AUC proche de 0,60, le hasard valant 0,50). C'est pourquoi ReadFlow **propose** et n'impose jamais, et pourquoi il demande au lecteur en cas de doute.

## 7. Validation

L'adaptation est évaluée couche par couche [7] : si le résultat final déçoit, on sait quelle couche est en cause.

| Couche | Question | Mesures | Comment |
|---|---|---|---|
| Collecte | Sait-on quel mot est lu ? | % de fixations attribuées, erreur de calibration | Vérification en 5 points, journal |
| Détection | P repère-t-elle les vraies difficultés ? | Précision, rappel, F1, AUC, calibration | Contre les phrases marquées par le lecteur, un participant laissé de côté à chaque fois |
| Situation | A-t-on trouvé la bonne cause ? | Part des offres justes, choix aux deux boutons | Étiquetage du texte, simulation, étude |
| Décision | Le moment est-il bon ? | Offres acceptées, gêne déclarée | Étude pilote |
| Effet | Comprend-on mieux, sans fatigue ? | Quiz, NASA-TLX et SUS [8], durée, latence | Étude pilote |

La **calibration** compte particulièrement ici. La règle P × B ≥ C utilise la valeur de P, pas seulement un classement : quand ReadFlow annonce 80 %, il faut que ce soit vrai huit fois sur dix.

### 7.1 L'étude pilote

Neuf étudiants (six au minimum), sans les auteurs. Chacun lit trois textes d'environ 700 mots dans trois conditions, avec un ordre équilibré :

- **contrôle** : le texte seul ;
- **manuel** : des aides à la demande ;
- **adaptatif** : les mêmes aides, plus celles que ReadFlow propose.

La comparaison importante est adaptatif contre manuel : les aides sont les mêmes, seule change la **proposition**.

| Hypothèse | Mesure | But fixé avant l'étude |
|---|---|---|
| H1. Les difficultés repérées sont réelles | Part des phrases aidées que le lecteur a marquées | au moins 60 % |
| H2. Proposer ne fatigue pas plus | NASA-TLX, adaptatif moins manuel | proche de 0 ou négatif |
| H3. On comprend mieux | Quiz de 8 questions (4 sur un fait, 4 de raisonnement) | différence positive |
| H4. L'outil est agréable | SUS | au moins 70 / 100 |

Avec neuf personnes, seuls de gros effets seraient visibles. L'étude est **exploratoire** : nous donnerons les différences, leur intervalle à 95 % et les tailles d'effet. Le déroulé, les consignes et la feuille de consentement sont prêts : [evaluation/etude_pilote](../evaluation/etude_pilote/README.md).

### 7.2 Ce qui est déjà mesuré

| Mesure | Résultat | Ce que cela prouve, ou non |
|---|---|---|
| Règles d'analyse du texte, 50 phrases | F1 : termes 0,69 (débutant), lien 0,91, complexe 0,86 | Optimiste : étiquettes et règles viennent du même auteur, une autre personne doit étiqueter |
| Simulation, 120 lecteurs × 6 séances | Aides utiles : 45 % à la 1re séance, 66 % à la 6e. Bonne situation dans 70 % des cas | Le mécanisme apprend. Rien sur de vrais lecteurs : ils suivent nos hypothèses |
| P sur de vrais regards (PoTeC) | Phrases relues ensuite : 5 % quand P < 0,1, 13 % quand P ≥ 0,9 | P va dans le bon sens, mais le signal est faible |
| Termes de spécialité (PoTeC) | Un lecteur d'une autre discipline y passe plus de temps que prévu, même à longueur et fréquence égales : + 0,49 [0,30 ; 0,70] | Justifie de tenir compte de ce que *ce* lecteur connaît |
| Regard imprécis : erreur ajoutée à 300 vraies lectures | Au moins 80 % des alertes restent les mêmes jusqu'à 0,3 interligne de tremblement et 0,5 de décalage | Dit quelle calibration accepter. L'erreur est simulée, l'appareil n'est pas encore testé ([détails](../experiences/robustesse/README.md)) |
| Temps de calcul | 0,06 ms par décision. Contenu de l'aide : 0,6 à 2,1 s | Compatible avec une lecture en direct |

## 8. Avancement, risques, éthique

### 8.1 Où en sommes-nous ?

| Partie | État |
|---|---|
| Conception | Terminée. Tous les paramètres de ce dossier sont dans le code |
| Lecture, détection, situations, aides, profil, cours, diapos, révision | **Fait et testé** : plus de 300 tests automatiques et des parcours complets dans le navigateur |
| Eye tracker | Code écrit, **pas encore essayé sur l'appareil**. Tout a été testé à la souris |
| Étude pilote | Matériel et protocole prêts, **aucun participant passé** |

### 8.2 Risques

| Risque | Ce que nous faisons |
|---|---|
| L'eye tracker ne marche pas sous Linux | Décision le 8 janvier. Plan B : regard simulé à la souris, annoncé comme tel dans les résultats |
| La licence du Tobii Eye Tracker 5 vise l'usage interactif, pas la collecte de données pour une étude | Question à poser à l'équipe enseignante avant l'étude |
| Une diapo a de petites lignes serrées | Une fixation douteuse est ignorée. À mesurer avec l'appareil |
| Une aide du LLM est fausse | Le texte du cours reste à l'écran, l'aide se note, un modèle plus fort est prévu pour l'étude. Une erreur observée en test : un QCM dont deux réponses étaient synonymes, d'où le bouton « Question mal posée » |
| Trop peu de participants | Plan équilibré dès 6 personnes, analyse exploratoire |

### 8.3 Éthique et vie privée

- **Nous n'estimons ni émotion ni attention.** ReadFlow décrit le texte (« cette phrase semble difficile ») et des faits (« lue vite »). Le règlement européen sur l'IA interdit d'inférer les émotions dans l'enseignement (article 5), et un regard immobile ne prouve pas l'inattention.
- **Les données restent sur l'ordinateur.** Seul le passage à expliquer part vers le service de LLM, avec le niveau déclaré et la cause du blocage. Les positions du regard n'y vont jamais.
- **Le modèle est ouvert.** Le lecteur voit ce que ReadFlow a appris, d'où vient chaque aide (« Pourquoi cette aide ? »), et peut tout corriger ou effacer.
- **Garder l'autonomie.** Quand le lecteur réussit, les aides se font plus rares. Le mode manuel existe pour qui ne veut aucune proposition.

### 8.4 Ce qui a changé depuis la proposition initiale

| Changement | Raison |
|---|---|
| L'aide dépend de la **situation et du lecteur**, plus seulement du lecteur | À la suite des retours sur la proposition. Une définition ne sert à rien si c'est le lien entre deux phrases qui manque |
| Le **texte** compte aussi : rareté, complexité, lien, formule | Le regard dit *qu'il* y a un problème, rarement lequel |
| Public : **tout étudiant**, et non plus aussi les chercheurs | Un seul usage bien traité : étudier son cours |
| De vrais cours en PDF, **diapos comprises**, au lieu d'un format contrôlé | Pour que l'outil serve vraiment, et recueillir des traces d'usage réel |
| Boucle longue étendue : **révision** par QCM à la séance suivante, avec un BKT | Vérifier que la difficulté a disparu, pas seulement que l'aide a été cliquée |
| Trois signaux de rythme : passage lu vite, repère de reprise, pause choisie | Aider à avancer dans la séance, sans juger le lecteur |
| HMM étudié puis **non retenu** | Aucun gain mesuré (§ 6.3) |
| Surlignage remplacé par une aide « mots-clés » | Il sert déjà à montrer la phrase concernée |

## Références

1. Salvucci D., Goldberg J. (2000). *Identifying fixations and saccades in eye-tracking protocols.* ETRA.
2. Rayner K. (1998). *Eye movements in reading and information processing: 20 years of research.* Psychological Bulletin, 124(3).
3. Corbett A., Anderson J. (1994). *Knowledge tracing: modeling the acquisition of procedural knowledge.* UMUAI, 4.
4. Horvitz E. (1999). *Principles of mixed-initiative user interfaces.* CHI.
5. Bull S., Kay J. (2016). *SMILI: a framework for interfaces to learning data in open learner models.* IJAIED, 26.
6. Jakobi D. et al. (2025). *PoTeC: a German naturalistic eye-tracking-while-reading corpus.* Behavior Research Methods, 57:211. <https://doi.org/10.3758/s13428-024-02536-8>
7. Paramythis A., Weibelzahl S., Masthoff J. (2010). *Layered evaluation of interactive adaptive systems.* UMUAI, 20.
8. Hart S., Staveland L. (1988). *Development of NASA-TLX.* Et pour le SUS en français : Gronier G., Baudet A. (2021). *Psychometric evaluation of the F-SUS.* IJHCI, 37(16).
