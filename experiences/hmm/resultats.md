# Résultats (écrits par comparer.py, ne pas modifier à la main)

900 lectures, 75 lecteurs, 42094 fenêtres, 6656 phrases quittées dont 8 % relues dans les 10 s.

## Cible 1 : le lecteur va-t-il revenir sur la phrase ?

| Modèle | AUC | Écart avec le détecteur | Brier | Écart de calibration |
|---|---|---|---|---|
| détecteur | 0,598 [0,567 ; 0,626] | - | 0,0749 | 0,001 |
| HMM 2 états | 0,582 [0,553 ; 0,610] | -0,016 [-0,037 ; +0,004] | 0,0751 | 0,002 |
| HMM 3 états | 0,577 [0,547 ; 0,604] | -0,022 [-0,043 ; -0,002] | 0,0752 | 0,007 |
| détecteur + HMM 2 états | 0,600 [0,569 ; 0,628] | +0,002 [-0,006 ; +0,009] | 0,0749 | 0,001 |
| détecteur + HMM 3 états | 0,599 [0,570 ; 0,627] | +0,001 [-0,009 ; +0,009] | 0,0750 | 0,001 |

Brier de référence (toujours annoncer la fréquence moyenne) : 0,0756.

## Cible 2 : même phrase, lecteur d'une autre discipline ou expert ?

| Modèle | AUC | Écart avec le détecteur |
|---|---|---|
| détecteur | 0,597 [0,552 ; 0,635] | - |
| HMM 2 états | 0,607 [0,560 ; 0,651] | +0,010 [-0,019 ; +0,042] |
| HMM 3 états | 0,546 [0,506 ; 0,582] | -0,050 [-0,077 ; -0,023] |
| détecteur + HMM 2 états | 0,603 [0,557 ; 0,643] | +0,006 [-0,005 ; +0,017] |
| détecteur + HMM 3 états | 0,586 [0,541 ; 0,626] | -0,011 [-0,019 ; -0,001] |

## Cible 3 : même texte, mal compris ou bien compris ?

| Modèle | AUC | Écart avec le détecteur |
|---|---|---|
| détecteur | 0,492 [0,411 ; 0,569] | - |
| HMM 2 états | 0,509 [0,423 ; 0,587] | +0,017 [-0,034 ; +0,064] |
| HMM 3 états | 0,484 [0,401 ; 0,575] | -0,008 [-0,055 ; +0,043] |
| détecteur + HMM 2 états | 0,492 [0,409 ; 0,569] | +0,000 [-0,024 ; +0,026] |
| détecteur + HMM 3 états | 0,483 [0,394 ; 0,567] | -0,009 [-0,031 ; +0,016] |

## Décision

Règle fixée avant : au moins 0,02 d'AUC en plus, intervalle au-dessus de 0, sur les cibles 1 et 2. **Non remplie : le HMM n'entre pas dans ReadFlow.**

## Un terme de spécialiste ralentit-il plus que prévu ?

Temps passé sur le mot divisé par le temps attendu (longueur, fréquence, vitesse du lecteur) :

| Lecteur | Mots ordinaires | Termes de spécialiste |
|---|---|---|
| expert | 1,84 [1,70 ; 2,01] | 2,29 [2,10 ; 2,48] |
| débutant | 1,87 [1,70 ; 2,03] | 2,61 [2,33 ; 2,91] |
| autre | 2,07 [1,89 ; 2,24] | 3,01 [2,70 ; 3,28] |

Ralentissement propre aux termes chez les lecteurs d'une autre discipline : +0,49 [0,30 ; 0,70] (écart autre - expert sur les termes, moins le même écart sur les mots ordinaires).

Ajouter le nombre de termes au détecteur, pour la cible 1 :

| Modèle | AUC | Écart avec le détecteur | Brier | Écart de calibration |
|---|---|---|---|---|
| détecteur | 0,598 [0,567 ; 0,626] | - | 0,0749 | 0,001 |
| détecteur + termes inconnus | 0,602 [0,571 ; 0,630] | +0,004 [-0,003 ; +0,010] | 0,0750 | 0,003 |
| détecteur + termes (tous lecteurs) | 0,597 [0,565 ; 0,624] | -0,001 [-0,003 ; -0,000] | 0,0750 | 0,002 |

## Exploratoire (hors protocole) : nos poids de départ sont-ils bons ?

| Modèle | AUC | Écart avec le détecteur | Brier | Écart de calibration |
|---|---|---|---|---|
| détecteur | 0,598 [0,567 ; 0,626] | - | 0,0749 | 0,001 |
| détecteur, poids réappris | 0,595 [0,564 ; 0,623] | -0,003 [-0,007 ; +0,001] | 0,0750 | 0,003 |

Poids réappris sur la cible 1 (temps, retours, fixations longues) : 0,33, 0,13, 0,06 (ReadFlow : 1,50, 0,90, 0,60).

## Exploratoire : que vaut la probabilité P de ReadFlow sur de vrais regards ?

| P annoncée | Phrases | Relues dans les 10 s |
|---|---|---|
| 0 à 0,1 | 31 % | 5,1 % |
| 0,1 à 0,3 | 28 % | 7,7 % |
| 0,3 à 0,5 | 12 % | 8,3 % |
| 0,5 à 0,7 | 9 % | 10,5 % |
| 0,7 à 0,9 | 9 % | 11,7 % |
| 0,9 à 1 | 11 % | 13,4 % |

Seuil d'une première aide (P ≥ 0,70) dépassé par 20 % des phrases.

## Ce que les HMM ont appris (1er groupe)

- HMM 2 états, état 0 : reste 0,94 ; avancée 0,09/0,26/0,56/0,08 ; retours 0,38/0,42/0,19 ; fixation longue 0,31
- HMM 2 états, état 1 (difficulté) : reste 0,95 ; avancée 0,92/0,08/0,00/0,00 ; retours 0,34/0,36/0,30 ; fixation longue 0,26
- HMM 3 états, état 0 : reste 0,86 ; avancée 0,03/0,24/0,63/0,09 ; retours 0,41/0,45/0,14 ; fixation longue 0,30
- HMM 3 états, état 1 (difficulté) : reste 0,55 ; avancée 0,72/0,25/0,03/0,00 ; retours 0,21/0,27/0,52 ; fixation longue 0,30
- HMM 3 états, état 2 : reste 0,98 ; avancée 0,93/0,06/0,00/0,00 ; retours 0,38/0,38/0,24 ; fixation longue 0,25
