# Lecteurs simulés : le profil apprend-il ce qu'il doit apprendre ?

Commande : `.venv/bin/python tools/simulate.py --readers 120 --sessions 6` (moins d'une minute, sans LLM).
120 lecteurs simulés par politique, 6 séances chacun. Les hypothèses sont écrites en tête de
[tools/simulate.py](../../tools/simulate.py).

> **Ces lecteurs suivent nos propres hypothèses.** Les chiffres vérifient le mécanisme. Ils ne disent rien
> de l'effet sur de vrais lecteurs.

| Politique | Qui choisit l'aide ? |
|---|---|
| couple | ReadFlow : une préférence par couple (situation, lecteur) |
| thompson | la même chose, avec un tirage au sort selon les lois Beta |
| lecteur | une préférence par type d'aide, sans la situation (ancienne version) |
| fixe | la table des situations, sans rien apprendre |
| regard | comme couple, mais le texte ne compte pas dans la probabilité |

```

120 lecteurs simulés × 6 séances

politique  séance  offres  précision  rappel  utiles  situation  2 boutons  demandes
couple          1     1.8        79%     47%     45%        70%        28%       0.6
couple          2     2.3        86%     45%     47%        59%        17%       0.9
couple          3     1.7        85%     40%     57%        76%        19%       0.8
couple          4     2.9        90%     38%     62%        75%        23%       1.4
couple          5     3.3        82%     38%     55%        64%        16%       1.6
couple          6     3.1        88%     40%     66%        75%        21%       1.4
couple     toutes     2.5        85%     40%     57%        70%        20%       1.1
thompson        1     1.6        82%     42%     35%        68%        25%       0.5
thompson        2     1.8        88%     37%     39%        63%        17%       0.8
thompson        3     1.3        92%     31%     45%        67%        12%       0.7
thompson        4     2.2        94%     31%     47%        77%        20%       1.5
thompson        5     2.5        94%     32%     49%        68%        15%       1.6
thompson        6     2.3        87%     31%     57%        83%        19%       1.4
thompson   toutes     1.9        90%     33%     47%        72%        18%       1.1
lecteur         1     1.8        78%     47%     30%        63%         0%       0.6
lecteur         2     2.3        85%     43%     28%        60%         0%       1.0
lecteur         3     1.4        88%     31%     20%        63%         0%       0.8
lecteur         4     2.1        94%     29%     35%        72%         0%       1.4
lecteur         5     2.1        85%     26%     32%        68%         0%       1.5
lecteur         6     1.9        94%     25%     38%        71%         0%       1.8
lecteur    toutes     1.9        87%     31%     31%        66%         0%       1.2
fixe            1     1.8        77%     47%     44%        69%        27%       0.6
fixe            2     2.6        76%     46%     43%        62%        16%       1.0
fixe            3     1.9        72%     38%     41%        63%        20%       0.7
fixe            4     3.7        79%     44%     49%        73%        21%       1.4
fixe            5     4.1        74%     42%     47%        68%        18%       1.4
fixe            6     3.8        84%     45%     47%        74%        20%       1.4
fixe       toutes     3.0        77%     44%     46%        69%        20%       1.1
regard          1     1.7        82%     48%     47%        72%        26%       0.6
regard          2     2.2        89%     44%     45%        61%        19%       0.8
regard          3     1.4        83%     36%     59%        73%        24%       0.7
regard          4     2.9        91%     38%     64%        77%        21%       1.4
regard          5     3.0        86%     37%     63%        70%        17%       1.4
regard          6     3.3        85%     42%     65%        73%        21%       1.2
regard     toutes     2.4        86%     40%     59%        71%        21%       1.0

offres, demandes : par lecteur et par séance. utiles, situation : parmi les offres sur une vraie difficulté.
```

**Ce qu'on en retient**

Les séances portent sur des textes différents : on compare les politiques entre elles à la même séance, plutôt
qu'une séance à la suivante.

1. **Apprendre par couple sert à quelque chose.** La part d'aides utiles passe de 45 % à la 1re séance à 66 % à la
   6e. La table fixe reste à 47 %, et la préférence par lecteur seul à 38 %.
2. **La situation est reconnue 7 fois sur 10.** Dans une offre sur cinq, deux situations sont à égalité et le lecteur tranche.
3. **Prendre la meilleure aide fait mieux que tirer au sort** (57 % contre 47 %) : avec si peu d'offres par séance,
   chaque essai au hasard coûte cher.
4. **Le système préfère se taire** : précision de 85 %, rappel de 40 %. Le délai de 40 s entre deux aides limite le rappel.
5. **Utiliser le texte dans la probabilité n'apporte rien ici** (57 % et 59 %, écart dans le bruit). Le texte sert surtout à choisir l'aide.
