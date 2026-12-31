# Idées pour la suite

Rien de ce fichier n'est codé. Chaque idée dit **pourquoi**, **où** la mettre dans le code, et **comment savoir si elle marche**. L'effort est une estimation pour une personne : petit = une demi-journée, moyen = un à trois jours, grand = plus.

**Si vous n'en faites que trois :** 1 (tolérance selon la calibration), 5 (le silence n'est pas définitif), 9 (vérifier les QCM).

## Boucle courte : pendant la lecture

| # | Idée | Pourquoi | Où | Effort | Preuve attendue |
|---|---|---|---|---|---|
| 1 | **Tolérance selon la calibration** : remplacer la précision supposée du regard (0,45 interligne) par l'erreur mesurée à l'écran de calibration | Un lecteur bien calibré mérite un suivi plus fin, un autre plus de prudence. L'[expérience de robustesse](../experiences/robustesse/README.md) montre que tout dépend de cette erreur | `pickWord` dans `web/gaze.js`, `runCalibration` dans `web/app.js` | petit | Même expérience, avec la tolérance adaptée : plus d'alertes justes à 0,4 et 0,5 de tremblement |
| 2 | **Suivre la ligne avec toutes les fixations** : garder une probabilité par ligne d'une fixation à l'autre, au lieu de la seule dernière ligne | Deux fixations douteuses au même endroit deviennent une certitude. C'est l'algorithme *forward* d'un HMM | `web/gaze.js` | moyen | Expérience de robustesse |
| 3 | **Coût d'interruption selon le moment** : C plus haut au milieu d'une phrase bien lancée, plus bas en fin de paragraphe | Aujourd'hui C dépend du lecteur, pas de l'instant | `_can_offer` et `_decide` dans `server/session.py` | moyen | Offres mieux acceptées, à nombre égal |
| 4 | **Diagnostic qui apprend** : corriger les points de situation avec les choix faits sur les offres à deux boutons | Quand le lecteur choisit, il donne la vraie cause. On l'enregistre déjà, sans s'en servir | `server/situation.py`, `server/profile.py` | moyen | Moins d'offres à deux boutons, plus de bonnes situations |

## Boucle longue : d'une séance à l'autre

| # | Idée | Pourquoi | Où | Effort | Preuve attendue |
|---|---|---|---|---|---|
| 5 | **Le silence n'est pas définitif** : rapprocher un peu chaque B(s, a) de sa valeur de départ à chaque nouvelle séance | Après trois refus, une situation reste muette pour toujours. Or un lecteur change | chargement du profil dans `server/profile.py` | petit | Simulation : un lecteur qui change de goût est retrouvé en peu de séances |
| 6 | **Juger l'aide sur le QCM de la séance suivante** : bonne réponse sur un point aidé, B de cette aide monte | Repartir sans relire ne prouve pas qu'on a compris. Le QCM, un peu plus | `server/review.py` vers `server/profile.py` | petit | B plus proche des aides qui font vraiment réussir |
| 7 | **Oubli dans le BKT** : faire baisser P(su) avec le temps passé | Le BKT classique suppose qu'on n'oublie rien | `bkt` dans `server/review.py` | petit | Plus de points repérés comme oubliés après deux semaines |
| 8 | **Termes rares pour ce cours** : comparer la fréquence d'un mot dans le PDF à sa fréquence en français | Un mot répété 40 fois dans le cours est central, un mot vu une fois est un détail | `server/text_analysis.py` | moyen | `tools/check_text_rules.py`, avec des étiquettes humaines |

## Contenu des aides

| # | Idée | Pourquoi | Où | Effort | Preuve attendue |
|---|---|---|---|---|---|
| 9 | **Vérifier les QCM par un second appel** : le LLM répond à sa propre question sans voir la solution. S'il hésite entre deux choix, on jette la question | Nous avons vu deux réponses synonymes, donc deux réponses justes | `server/review.py` | petit | Part de questions signalées « mal posées » |
| 10 | **Banque d'aides relues** pour les trois textes de l'étude | Tous les participants reçoivent la même aide, sans erreur du LLM | nouveau fichier, lu par `server/llm.py` avant tout appel | moyen | Aucune erreur signalée en entretien |
| 11 | **Aide sur un schéma** : envoyer l'image de la zone regardée à un modèle qui voit les images | Les diapos sont pleines de schémas, et ReadFlow n'y peut rien | `server/slides.py`, `server/llm.py` | grand | Essais à la main sur 20 schémas |
| 12 | **Analyse grammaticale** avec spaCy, pour repérer les phrases complexes et ce que désigne « Il » | Nos règles ratent 25 % des phrases complexes | `server/text_analysis.py` | moyen | Meilleur F1, à comparer au poids de l'installation |

## Mesurer mieux

| # | Idée | Pourquoi | Où | Effort |
|---|---|---|---|---|
| 13 | **Réapprendre les poids de P** sur l'étude, un participant laissé de côté à chaque fois | Nos poids sont choisis à la main | `tools/replay.py` | petit, une fois les données là |
| 14 | **HMM appris avec des étiquettes** | Sans étiquettes, il a appris « je relis » et pas « je bloque » | `experiences/hmm/` | moyen |
| 15 | **Prédicteur de demandes d'aide** : l'allumer | Il est codé et éteint, faute d'environ 70 vraies demandes | `tools/train_request_model.py` | petit, une fois les données là |
| 16 | **Étude longue** : nous trois, puis quelques volontaires, sur 5 ou 6 séances de vrais cours | Seule façon de tester le profil et la révision | aucun code | grand |
| 17 | **Robustesse sur les diapos** | Lignes plus serrées, plusieurs colonnes : l'erreur du regard y pèse plus | `experiences/robustesse/` | moyen |

## Déjà essayé ou écarté

À lire avant de les proposer de nouveau.

| Idée | Pourquoi non |
|---|---|
| HMM à la place du détecteur | Aucun gain sur 900 vraies lectures ([résultats](../experiences/hmm/README.md)) |
| Tirer l'aide au sort (Thompson) | 47 % d'aides utiles contre 57 % en simulation : trop peu d'offres par séance pour explorer |
| Alerte « vous n'êtes plus attentif » | Un regard immobile ne prouve rien, et inférer un état mental en contexte éducatif pose un problème légal et éthique. Remplacée par trois faits observables : passage lu vite, repère de reprise, pause choisie |
| Calendrier de révision (2, 5, 12, 30 jours) | Trop lourd pour ce projet. Un point revient à chaque séance jusqu'à être su |
| Laisser le LLM décider quand aider | Décision impossible à expliquer, à rejouer ou à tester |
| Réécrire les diapos avec le LLM | Il peut inventer. On montre la vraie page |
