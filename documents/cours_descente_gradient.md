# Cours : la descente de gradient

## Le problème d'optimisation

En apprentissage automatique, entraîner un modèle revient presque toujours à minimiser une fonction de coût. Cette fonction mesure l'écart entre les prédictions du modèle et les valeurs attendues sur les données d'entraînement. Pour une régression linéaire, on utilise souvent l'erreur quadratique moyenne, c'est-à-dire la moyenne des carrés des écarts. Les paramètres du modèle, notés θ, sont les nombres que l'on cherche à ajuster pour rendre ce coût le plus petit possible.

Lorsque le modèle est simple, on peut parfois trouver le minimum en résolvant directement une équation. Mais pour la plupart des modèles, et en particulier pour les réseaux de neurones, aucune solution analytique n'existe. On procède alors de manière itérative : on part de paramètres choisis au hasard, puis on les modifie petit à petit dans une direction qui fait diminuer le coût.

## L'idée du gradient

Le gradient d'une fonction est le vecteur de ses dérivées partielles par rapport à chacun des paramètres. Il indique la direction dans laquelle la fonction augmente le plus vite. Par conséquent, l'opposé du gradient indique la direction de plus forte descente. La descente de gradient consiste à faire un pas dans cette direction à chaque itération, selon la règle θ ← θ − η ∇J(θ), où J est la fonction de coût et η le taux d'apprentissage.

Le taux d'apprentissage est un hyperparamètre : il n'est pas appris, mais fixé avant l'entraînement. S'il est trop petit, l'algorithme converge très lentement. S'il est trop grand, les mises à jour dépassent le minimum et le coût peut osciller, voire diverger. Choisir η est donc un compromis, souvent réglé par essais successifs ou à l'aide d'un échéancier qui le diminue au cours du temps.

## Variantes stochastiques

Calculer le gradient exact demande de parcourir toutes les données à chaque pas, ce qui devient coûteux sur de grands jeux de données. La descente de gradient stochastique estime le gradient à partir d'un seul exemple tiré au hasard. Cette estimation est bruitée, mais elle est très rapide à obtenir, et le bruit peut même aider à sortir de certains minima locaux peu intéressants.

En pratique, on utilise le plus souvent un compromis appelé mini-lot : le gradient est estimé sur un petit groupe d'exemples, par exemple 32 ou 64. On appelle époque un passage complet sur l'ensemble des données d'entraînement. Des méthodes plus récentes, comme Adam, adaptent automatiquement le pas pour chaque paramètre en tenant compte de l'historique des gradients, ce qui rend l'entraînement moins sensible au choix initial de η.

## Convexité et minima locaux

Si la fonction de coût est convexe, tout minimum local est aussi un minimum global, et la descente de gradient, avec un taux d'apprentissage adapté, s'en approche de façon garantie. Ce n'est pas le cas pour les réseaux de neurones profonds, dont la fonction de coût est non convexe et possède de nombreux points critiques. On observe pourtant qu'en grande dimension, beaucoup de ces points sont des points selles plutôt que de mauvais minima, ce qui explique en partie pourquoi la méthode fonctionne bien en pratique.
