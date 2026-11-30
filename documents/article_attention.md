# Article : le mécanisme d'attention dans les Transformers

## Introduction

Les modèles de traitement de séquences ont longtemps reposé sur des réseaux récurrents, qui lisent les mots un par un et résument le passé dans un état caché de taille fixe. Cette architecture séquentielle limite la parallélisation de l'entraînement et rend difficile la modélisation de dépendances entre des positions éloignées. L'architecture Transformer, proposée par Vaswani et al. en 2017, supprime entièrement la récurrence et s'appuie uniquement sur des mécanismes d'attention.

## Attention par produit scalaire normalisé

Chaque élément de la séquence est projeté en trois vecteurs : une requête, une clé et une valeur. La pertinence d'une position j pour une position i est mesurée par le produit scalaire entre la requête de i et la clé de j. Ces scores sont divisés par la racine carrée de la dimension des clés, puis transformés en poids par une fonction softmax. La sortie pour la position i est la somme des valeurs, pondérée par ces poids.

La normalisation par la racine carrée de la dimension n'est pas un détail. Lorsque la dimension est grande, les produits scalaires prennent des valeurs élevées et poussent la softmax vers des régions où ses gradients sont extrêmement faibles. Diviser les scores stabilise donc l'apprentissage, sans modifier l'ordre relatif des positions.

## Attention multi-têtes

Plutôt que de calculer une seule attention, le modèle en calcule plusieurs en parallèle, chacune avec ses propres projections apprises. Chaque tête peut ainsi se spécialiser dans un type de relation, par exemple syntaxique ou de coréférence. Les sorties des têtes sont concaténées puis projetées à nouveau, ce qui permet au modèle de combiner des informations issues de sous-espaces de représentation différents.

## Encodage positionnel et complexité

Comme l'attention est invariante à l'ordre des éléments, il faut injecter explicitement l'information de position. Les auteurs ajoutent aux représentations d'entrée des encodages positionnels construits à partir de fonctions sinus et cosinus de fréquences différentes. Le coût de l'auto-attention croît de manière quadratique avec la longueur de la séquence, puisque chaque position est comparée à toutes les autres. Cette limite a motivé de nombreux travaux sur des variantes d'attention dites efficaces, qui approchent le calcul complet à moindre coût.
