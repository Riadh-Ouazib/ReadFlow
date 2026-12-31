# Vidéo de démonstration et soutenance

Rendus du 25/01/2027. Ce document donne un script prêt à tourner et un plan d'exposé.

## 1. La vidéo (7 à 8 minutes, consigne : 5 à 10)

Elle doit se comprendre **sans avoir lu nos dossiers**. Les consignes demandent quatre choses ; chaque scène en porte au moins une.

| Demandé | Scène |
|---|---|
| Présentation générale | 1, 2 |
| Ce que la modalité change par rapport au clavier et à la souris | 3 |
| Ce qui est modélisé | 4 |
| Ce qui s'adapte, **avec deux versions du même passage** | 5, 6 |

### Script

| Temps | À l'écran | Voix |
|---|---|---|
| **1. Le problème** 0:00 – 0:35 | Un étudiant lit un cours, s'arrête, ouvre un autre onglet pour chercher un mot | « Quand on étudie seul, on bloque souvent sans demander d'aide. Et chercher ailleurs casse la lecture. ReadFlow regarde *où* le lecteur bloque, et propose une aide courte, au bon moment. » |
| **2. Le tour rapide** 0:35 – 1:15 | Accueil, un cours, ajout d'un PDF, première diapo | « On range ses vrais cours, diapos comprises. Il n'y a rien à apprendre : on lit normalement. » |
| **3. Le regard** 1:15 – 2:15 | Eye tracker filmé, puis touche **G** : le point de regard sur le texte. Calibration en 5 points | « Avec une souris, le système ne sait que ce que je clique. Avec le regard, il voit que je relis une phrase ou que je reste sur un mot, sans que j'aie rien à faire. La difficulté, c'est la précision : si l'appareil se trompe d'une ligne, il invente une relecture. Quand il doute, il ignore. » |
| **4. Le modèle** 2:15 – 3:30 | Touche **M** : le bandeau en direct, pendant une relecture | « Trois questions. Suis-je bloqué ? C'est P : elle monte quand je relis. Pourquoi ? Un mot, la phrase, le lien avec celle d'avant, l'idée, ou le passage. Faut-il m'interrompre ? Seulement si P fois B, la chance que l'aide me serve, dépasse C, le coût d'une interruption. Le LLM n'intervient qu'après : il rédige, il ne décide rien. » |
| **5. Même phrase, deux lecteurs** 3:30 – 5:15 | Écran coupé en deux, voir plus bas | « Même texte, même phrase. À gauche, Camille reste sur "photolyse" : définition. À droite, Sam revient à la phrase d'avant : il a perdu ce que désigne "Elle", donc un rappel du lien. » |
| **6. Le système apprend** 5:15 – 6:30 | Sam refuse deux fois le rappel, puis l'explication est proposée. Onglet Profil. Séance suivante : une question sur un point difficile | « Après deux refus, ReadFlow change d'aide pour Sam, dans cette situation seulement. Il voit tout ce qui a été appris, et peut le corriger. À la séance suivante, les points difficiles reviennent en questions. » |
| **7. Ce que nous savons, et pas** 6:30 – 7:30 | Trois chiffres : robustesse, simulation, étude | « Sur de vraies lectures avec une erreur ajoutée, les alertes restent fiables jusqu'à un demi-interligne d'erreur. Le regard seul reste un signal faible : c'est pour cela que ReadFlow propose et n'impose jamais. » **[ajouter le résultat de l'étude]** |

### Tourner la scène 5

Adresse : `http://localhost:8000/?cooldown=1&warmup=0&pending=1.5`. Texte : « Texte d'étude : la photosynthèse », condition adaptative, regard à la souris si le Tobii n'est pas là. Un prénom différent pour chaque lecteur, pour partir de deux profils neufs.

1. Lire normalement les **5 premières phrases**, à vitesse régulière. Sans cela, ReadFlow ne connaît pas la vitesse du lecteur et ne propose rien.
2. Aller à « La chlorophylle doit ensuite remplacer l'électron perdu. Elle le prend à l'eau, dont la molécule est cassée : c'est la photolyse de l'eau. »
3. **Camille** : lire la phrase, puis rester une à deux secondes sur « photolyse », deux ou trois fois. L'indice apparaît.
   **Sam** : lire la phrase, revenir à « La chlorophylle doit ensuite… », puis relire « Elle le prend à l'eau… », deux fois.
4. Passer à la phrase suivante : l'offre s'affiche. Cliquer sur « Pourquoi ? », puis sur « Voir ».

### Conseils

- Régler le LLM définitif (`READFLOW_ECO=0`) et **relire l'aide** avant d'enregistrer : le petit modèle de test se trompe parfois.
- Plein écran, zoom du navigateur à 110 %, notifications coupées. Aucune diapo d'enseignant visible.
- Dire à l'image si le regard est joué à la souris.
- Enregistrer chaque scène à part, la voix ensuite. Une voix claire compte plus que le montage.

## 2. La soutenance

Durée exacte : **[à demander]**. Plan pour 15 minutes, à réduire dans les mêmes proportions.

| Minutes | Partie | L'idée à faire passer |
|---|---|---|
| 0 – 2 | Le besoin, un exemple | On bloque sans demander d'aide |
| 2 – 5 | Du regard à P | Comparer le lecteur à lui-même, ignorer ce qui est douteux |
| 5 – 8 | Situation, choix, P × B ≥ C | L'aide dépend de la cause **et** du lecteur |
| 8 – 11 | Démonstration en direct | Même phrase, deux lecteurs, avec la touche M |
| 11 – 13 | Évaluation | Ce qui est prouvé, ce qui est simulé, ce qu'on ne sait pas |
| 13 – 15 | Critique et suite | Le regard seul est un signal faible, et ce que nous en avons conclu |

**Plan B pour la démonstration** : la source « Souris » marche sans eye tracker. Garder la scène 5 enregistrée au cas où le réseau, donc le LLM, ne répond pas.

### Questions probables

| Question | Réponse courte |
|---|---|
| Pourquoi pas un réseau de neurones ? | Nous n'avons pas de lectures étiquetées en nombre suffisant. Et nous voulons pouvoir expliquer chaque décision au lecteur |
| Pourquoi pas un HMM ? | Nous l'avons testé sur 900 vraies lectures : aucun gain. Sans étiquettes, il apprend « je relis », pas « je bloque » |
| D'où viennent les poids de P ? | Choisis à la main, puis corrigés pour chaque lecteur. Les réapprendre sur PoTeC ne fait pas mieux |
| Relire, est-ce forcément une difficulté ? | Non. D'où l'offre discrète, le bouton « Non », et C qui monte quand on refuse |
| Et si le LLM se trompe ? | Le texte reste affiché, l'aide se note, une question peut être signalée. Rien ne vérifie automatiquement le contenu : c'est une limite |
| Votre simulation n'est-elle pas circulaire ? | Oui pour l'effet, et nous le disons. Elle vérifie seulement que le mécanisme apprend |
| Pourquoi neuf participants ? | C'est ce qu'on peut faire passer en une semaine avec un ordre équilibré. L'étude est exploratoire |
| Mesurez-vous l'attention ? | Non, volontairement. ReadFlow décrit des faits : « lue vite », « relue deux fois » |
| Que voit le fournisseur du LLM ? | Le passage, le niveau déclaré, la cause du blocage. Jamais les positions du regard ni le nom |
