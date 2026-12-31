# Expérience : un HMM détecte-t-il mieux les difficultés que notre détecteur ?

**Question.** Notre détecteur (`server/difficulty.py`) cumule les indices du regard sur une phrase, sans
mémoire de l'ordre dans lequel ils arrivent. Un modèle de Markov caché (HMM) suit un état caché (lecture
fluide, difficulté) qui évolue fenêtre après fenêtre. Est-ce que cela apporte quelque chose, assez pour
mériter une pièce de plus dans ReadFlow ?

**Données.** [PoTeC](https://github.com/DiLi-Lab/PoTeC) (Jakobi et al., 2025) : 75 étudiants allemands, débutants
ou avancés, en physique ou en biologie, lisent chacun 12 extraits de manuels (6 de leur discipline, 6 de
l'autre), puis répondent à des questions. Oculomètre EyeLink à 1000 Hz. 900 lectures, environ 400 000
fixations. Nous n'avons pas encore de vrais lecteurs de ReadFlow en nombre suffisant : ce corpus public
permet de tester la détection sur de vrais regards.

## Protocole, fixé avant de regarder les résultats

Chaque lecture passe par le **vrai code** de ReadFlow (`ReaderState`, coût des mots en allemand, vitesse du
lecteur apprise sur ses textes précédents, mêmes règles de mouvement que `web/gaze.js`).

PoTeC ne contient ni demande d'aide ni phrase marquée difficile. On utilise donc trois signes indirects :

| Cible | Vrai (1) si… | Ce que ça teste |
|---|---|---|
| **1. Retour** | dans les 10 s de lecture après avoir quitté la phrase, le lecteur y revient (au moins 3 fixations) | prédire la suite avec le premier passage seulement |
| **2. Domaine** | la **même phrase** est lue par un lecteur d'une autre discipline plutôt que par un expert du domaine (phrases contenant un terme de spécialiste) | reconnaître un lecteur pour qui la phrase est plus dure |
| **3. Compréhension** | au plus 1 bonne réponse sur 3 au texte, contre 3 sur 3 | lien avec la compréhension |

Modèles comparés, avec le regard seul :

- **détecteur** : celui de ReadFlow, poids de départ ;
- **HMM 2 états**, **HMM 3 états** : appris sans étiquettes (Baum-Welch), une observation par fenêtre de 2,5 s :
  avancée dans le texte (4 niveaux), part de retours en arrière (3), fixation longue (2). L'état « difficulté »
  est celui qui a le plus de retours en arrière ; le score est P(difficulté | passé), sa plus haute valeur sur la phrase ;
- **les deux ensemble** : régression logistique sur les deux scores.

Pour la cible 1, tous passent par la même recalibration (régression logistique). Tout ce qui s'apprend est
appris sur 9 groupes de lecteurs et mesuré sur le 10ᵉ : un lecteur testé n'a jamais servi à l'apprentissage.
Pour les cibles 2 et 3, l'AUC est calculée à phrase (ou texte) égale, puis moyennée : la longueur ou la position
de la phrase ne peuvent pas l'expliquer. Intervalles à 95 % : 500 tirages de lecteurs avec remise.

**Règle de décision.** Le HMM entre dans ReadFlow si « les deux ensemble » gagne au moins **0,02** d'AUC sur le
détecteur seul, avec un intervalle au-dessus de 0, sur les cibles **1 et 2**. Sinon il reste ici.

**Question secondaire.** Un terme inconnu du lecteur le ralentit-il plus que sa longueur et sa fréquence ne le
prévoient ? C'est l'hypothèse qui justifie d'utiliser le texte dans ReadFlow.
