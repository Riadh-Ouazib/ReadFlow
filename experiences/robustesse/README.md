# Expérience : que devient ReadFlow quand le regard est imprécis ?

**Question.** Un eye tracker se trompe toujours un peu. À partir de quelle erreur ReadFlow n'est-il plus fiable ?

**Données.** 300 lectures de [PoTeC](https://github.com/DiLi-Lab/PoTeC) (25 lecteurs, 12 textes chacun), où l'on connaît le
mot vraiment regardé. On replace ces textes dans une page de ReadFlow (lignes espacées de 43 px, 10 px par lettre), on
ajoute une erreur connue à chaque fixation, puis on passe le tout dans le **vrai code** : `web/gaze.js` (point → mot) et
`server/difficulty.py` (mots → P).

## Protocole, fixé avant de regarder les résultats

L'erreur se mesure en **interlignes** (1 interligne = 43 px, environ 1,2 cm sur un écran de 24 pouces). C'est aussi
l'unité de la vérification en 5 points que ReadFlow affiche avant la lecture. Elle a deux parties :

- le **tremblement** : une erreur au hasard, différente à chaque fixation (loi normale, écart-type donné) ;
- le **décalage** : une erreur constante pendant toute une lecture (une calibration ratée).

La référence est la même lecture sans erreur. On regarde :

| Mesure | Question |
|---|---|
| Fixations gardées | combien passent le filtre de confiance (P(ligne) ≥ 0,7) |
| Bonne ligne, bon mot | parmi les fixations gardées |
| Retours en arrière | combien par rapport à la référence (100 % = autant) |
| Alertes retrouvées | parmi les phrases à P ≥ 0,70 sans erreur, combien y sont encore |
| Alertes justes | parmi les phrases à P ≥ 0,70 avec erreur, combien y étaient déjà sans erreur |

**Critère.** ReadFlow est dit *fiable* à un niveau d'erreur si les alertes retrouvées **et** les alertes justes restent
à 80 % ou plus.

**Question secondaire.** Ignorer les fixations douteuses, est-ce mieux que les garder toutes ? On refait donc chaque
mesure sans le filtre.

## Résultats

Tableaux complets : [resultats.md](resultats.md) (écrits par le script).

| Erreur (interlignes) | Alertes retrouvées | Alertes justes | Alertes justes **sans** le filtre |
|---|---|---|---|
| tremblement 0,2 | 94 % | 97 % | 91 % |
| tremblement 0,3 | 92 % | 88 % | 72 % |
| tremblement 0,4 | 94 % | **72 %** | 58 % |
| tremblement 0,2 et décalage 0,3 | 90 % | 92 % | 79 % |
| tremblement 0,2 et décalage 0,5 | 83 % | 81 % | 67 % |
| tremblement 0,2 et décalage 0,7 | **78 %** | **77 %** | 64 % |

1. **ReadFlow reste fiable jusqu'à environ 0,3 interligne de tremblement (13 px) et 0,5 interligne de décalage (21 px).**
   L'écran de calibration dit « bonne » jusqu'à 0,5 : c'est la limite, il vaut mieux viser 0,3.
2. **Quand le regard devient trop imprécis, ReadFlow n'est pas muet, il se trompe.** À 0,5 de tremblement il retrouve
   presque toutes les alertes, mais 4 sur 10 sont fausses : une ligne confondue crée une fausse relecture.
3. **Ignorer les fixations douteuses est un bon choix** : à 0,3 de tremblement, 88 % d'alertes justes contre 72 %.

## Un défaut trouvé grâce à cette expérience

Au premier passage, un regard **sans aucune erreur** faisait perdre 20 % des alertes, plus qu'un léger tremblement. Cause :
depuis le milieu d'une ligne, un regard posé au centre exact de la ligne d'avant n'obtenait que 0,64 de confiance, sous le
seuil de 0,7. Il était donc ignoré, alors que revenir à la ligne d'avant est le signal du « rappel du lien ».

Correction dans `web/gaze.js` : l'a priori « ligne d'avant » passe de 0,10 à 0,15. Elle a été choisie parmi trois sur les 50
**autres** lecteurs de PoTeC (alertes retrouvées sans erreur : de 82 % à 100 %), puis mesurée sur les 25 de ce rapport
(de 80 % à 100 %). Un test empêche le retour du défaut (`tests/test_gaze_js.py`).

## Modifications du protocole

- Le décalage était d'abord appliqué sur chaque axe. Il est maintenant une distance, dans une direction au hasard, pour
  avoir la même unité que l'écran de calibration. Des niveaux intermédiaires ont été ajoutés. Le critère de 80 % n'a pas changé.

## Limites

- L'erreur est inventée : un vrai eye tracker se trompe plus sur les bords de l'écran, et dérive avec le temps.
- Texte seul, avec l'interligne de ReadFlow. Une diapo a des lignes plus serrées : la même erreur en pixels y pèse plus.
- On compare avec la lecture sans erreur, pas avec la vraie difficulté : l'expérience dit si l'alerte est *stable*, pas si elle est *bonne*.

## Refaire l'expérience

Mêmes données que [l'expérience HMM](../hmm/README.md), puis `.venv/bin/python -m experiences.robustesse.bruit` (quelques secondes).
