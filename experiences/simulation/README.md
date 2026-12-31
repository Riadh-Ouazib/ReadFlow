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
thompson        1     1.5        83%     42%     35%        68%        24%       0.6
thompson        2     1.7        88%     37%     37%        62%        17%       0.8
thompson        3     1.2        91%     31%     49%        71%        12%       0.7
thompson        4     2.2        93%     31%     48%        77%        17%       1.4
thompson        5     2.4        94%     31%     50%        68%        14%       1.6
thompson        6     2.1        88%     28%     59%        83%        21%       1.5
thompson   toutes     1.9        90%     32%     47%        72%        17%       1.1
lecteur         1     1.8        78%     47%     30%        63%         0%       0.6
lecteur         2     2.3        86%     44%     27%        58%         0%       1.0
lecteur         3     1.4        87%     32%     21%        66%         0%       0.8
lecteur         4     2.1        95%     30%     35%        71%         0%       1.3
lecteur         5     2.1        85%     25%     33%        62%         0%       1.5
lecteur         6     1.9        94%     25%     39%        70%         0%       1.8
lecteur    toutes     1.9        88%     32%     31%        65%         0%       1.2
fixe            1     1.8        77%     47%     44%        69%        27%       0.6
fixe            2     2.6        76%     46%     43%        62%        16%       1.0
fixe            3     1.9        72%     38%     41%        63%        20%       0.7
fixe            4     3.7        79%     44%     49%        73%        21%       1.4
fixe            5     4.1        74%     42%     47%        68%        19%       1.4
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
   6e. La table fixe reste à 47 %, et la préférence par lecteur seul à 39 %.
2. **La situation est reconnue 7 fois sur 10.** Dans une offre sur cinq, deux situations sont à égalité et le lecteur tranche.
3. **Prendre la meilleure aide fait mieux que tirer au sort** (57 % contre 47 %) : avec si peu d'offres par séance,
   chaque essai au hasard coûte cher.
4. **Le système préfère se taire** : précision de 85 %, rappel de 40 %. Le délai de 40 s entre deux aides limite le rappel.
5. **Utiliser le texte dans la probabilité n'apporte rien ici** (57 % et 59 %, écart dans le bruit). Le texte sert surtout à choisir l'aide.
