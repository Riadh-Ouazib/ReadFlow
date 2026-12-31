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

## Résultats

Tableaux complets : [resultats.md](resultats.md) (écrits par le script).

| | Détecteur de ReadFlow | HMM 2 états | HMM 3 états | Détecteur + meilleur HMM |
|---|---|---|---|---|
| Cible 1, retour (AUC) | **0,598** | 0,582 | 0,577 | 0,600 (+0,002) |
| Cible 2, domaine (AUC) | 0,597 | 0,607 | 0,546 | 0,603 (+0,006) |
| Cible 3, compréhension (AUC) | 0,492 | 0,509 | 0,484 | 0,492 (0,000) |

**Décision : le HMM n'entre pas dans ReadFlow.** Le gain est dix fois plus petit que le minimum fixé sur la
cible 1, trois fois sur la cible 2, et les deux intervalles contiennent 0. Aucun HMM ne fait mieux que le détecteur avec certitude, sur aucune cible.

**Pourquoi ?** Il suffit de regarder ce que le HMM a appris. Son état « difficulté » est surtout l'état où le
regard ne découvre plus de mots nouveaux (92 % des fenêtres) et où il reste longtemps (0,95). C'est une
**deuxième lecture**, pas un blocage. Appris sans étiquettes, un HMM trouve les phases les plus nettes du
regard, et la plus nette est « je découvre » contre « je relis ». Pour qu'il apprenne la difficulté, il faudrait des lectures étiquetées.

**Ce que cette expérience apprend sur ReadFlow :**

1. **La détection par le regard seul est faible** (AUC d'environ 0,60, le hasard vaut 0,50), et elle ne dit rien
   de la compréhension d'un texte entier (0,49). C'est l'argument principal pour nos choix : ReadFlow
   *propose* et n'impose jamais, l'aide à la demande reste toujours disponible, et le lecteur corrige le système.
2. **P va dans le bon sens** : les phrases à P < 0,1 sont relues 5 fois sur 100, celles à P ≥ 0,9, 13 fois sur 100.
3. **Nos poids de départ sont raisonnables** : les réapprendre sur ces données ne fait pas mieux (-0,003).
4. **Un terme inconnu ralentit vraiment** : un terme de spécialiste prend 3,0 fois le temps attendu (longueur,
   fréquence, vitesse du lecteur) chez un lecteur d'une autre discipline, 2,3 fois chez un expert. Pour les mots
   ordinaires, relectures comprises, c'est 2,1 et 1,8. L'écart propre aux termes est de +0,49, intervalle [0,30 ; 0,70]. C'est ce qui justifie de croiser le regard, le texte et le lecteur
   pour choisir l'aide « définition ». En revanche, compter les termes n'améliore pas la prédiction des retours
   (+0,004, intervalle contenant 0) : le texte sert à savoir **pourquoi** le lecteur bloque, moins à savoir **si**.

## Limites

- Les trois cibles sont indirectes. Revenir sur une phrase n'est pas toujours une difficulté.
- L'EyeLink (1000 Hz, tête posée) est bien plus précis qu'un Tobii grand public : nos résultats réels seront
  sans doute un peu moins bons.
- Textes courts, en allemand, que les lecteurs relisent souvent en entier avant les questions.
- Un HMM avec d'autres indices ou d'autres fenêtres pourrait faire mieux. On n'a pas cherché : essayer beaucoup
  de variantes jusqu'à en trouver une qui gagne n'aurait rien prouvé.

## Refaire l'expérience

```bash
mkdir -p data/potec && cd data/potec
curl -L -o scanpaths.zip https://osf.io/download/thgv2 && unzip scanpaths.zip "scanpaths/*"
mkdir -p word_features && for t in b0 b1 b2 b3 b4 b5 p0 p1 p2 p3 p4 p5; do
  curl -L -o word_features/word_features_$t.tsv \
    https://raw.githubusercontent.com/DiLi-Lab/PoTeC/main/stimuli/word_features/word_features_$t.tsv; done
cd ../.. && .venv/bin/python -m experiences.hmm.comparer      # environ 20 secondes
```

| Fichier | Rôle |
|---|---|
| `hmm.py` | le HMM : forward (P de chaque état en direct), Viterbi, Baum-Welch. Vérifié sur un exemple fait à la main (`tests/test_hmm.py`) |
| `potec.py` | PoTeC au format de ReadFlow, fenêtres et cibles (`tests/test_potec.py`) |
| `comparer.py` | apprentissage, mesures, intervalles, rapport (`tests/test_compare_models.py`) |

Si un jour nous avons assez de lectures étiquetées, `tools/replay.py` permet de refaire la même comparaison
sur nos propres journaux.

Jakobi, D. N., Kern, T., Reich, D. R., Haller, P. et Jäger, L. A. (2025). *PoTeC: A German naturalistic
eye-tracking-while-reading corpus*. Behavior Research Methods, 57, 211. https://doi.org/10.3758/s13428-024-02536-8
