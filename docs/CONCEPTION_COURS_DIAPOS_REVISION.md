# Conception : cours séparés, vraies diapos, révision à la séance suivante

Version du 31 décembre 2026. **Ce document décrit ce qui est codé.** Il complète le [dossier de conception](DOSSIER_CONCEPTION.md), qui présente tout le système.

## 1. But

Étudier ses vrais cours dans ReadFlow, un espace par cours, et retrouver à la séance suivante les points qui ont posé problème. Cela sert deux fois : réviser pour de vrai, et produire des traces d'utilisation sur plusieurs séances pour illustrer la boucle longue.

**Ce serait raté si** l'outil interrompt trop, ou si finir une séance devient une corvée. D'où deux simplifications décidées ensemble : aucun questionnaire en étudiant un cours, et aucun calendrier de révision.

**Hors de ce document :** le choix de l'aide selon la situation ([dossier de conception](DOSSIER_CONCEPTION.md), § 2.5 et 4). **Pas fait :** la banque d'aides relues, la lecture des schémas par un LLM, les PDF scannés, les comptes avec mot de passe (voir les [idées](IDEES.md)).

## 2. Lien avec les cours d'IA-ADAPT

| Dans le cours | Dans ReadFlow |
|---|---|
| Boucle courte et boucle longue ; le BKT est cité comme technique de boucle longue (Adaptation_loop, diapo 9) | Boucle courte : aide pendant la lecture. Boucle longue : les points difficiles reviennent à la séance suivante |
| BKT : états cachés, équations, exemple avec L0 = 0,2, T = 0,3, G = 0,2, S = 0,1 (User_Model, diapos 57 à 61) | Mêmes équations et mêmes valeurs, sauf G = 0,25 : avec 4 choix, une réponse au hasard est juste une fois sur quatre |
| Limites du BKT : compétence binaire, pas de lien entre compétences, paramètres partagés (User_Model, diapo 62) | Les mêmes, à dire dans le dossier. On y ajoute l'oubli, que ce modèle ne représente pas |
| Évaluer séparément la technique, l'adaptation et l'expérience ; études sur plusieurs séances (Adaptation_loop, diapos 19 à 23) | TLX et SUS restent sur les textes de démonstration. Les séances de cours donnent l'étude sur plusieurs séances |

**Pourquoi un QCM.** Le BKT a besoin d'une observation « juste » ou « fausse ». Un QCM la donne sans demander au lecteur de se noter lui-même, et sa part de chance est connue (1 sur 4) : le paramètre G est justifié par la forme de la question.

## 3. Les cours

- On crée, renomme et supprime un cours. La suppression indique le nombre de PDF et de points effacés, pour tous les lecteurs. Les journaux sont gardés.
- Un PDF appartient à un seul cours et peut être déplacé. Si on ajoute un PDF déjà présent ailleurs, ReadFlow propose de le déplacer.
- **Commun à tous les cours :** vitesse de lecture, tolérance aux interruptions, longueur et types d'aide préférés.
- **Propre à chaque cours :** niveau, termes connus, points à revoir, endroit où la lecture s'est arrêtée.
- Le prénom et les réglages de la séance sont retenus dans le navigateur.
- « Textes de démonstration » contient six textes avec quiz, dont les trois de l'étude. Eux seuls ont le marquage de fin, le quiz, le TLX et le SUS : **ils servent à l'évaluation**. Les conditions « manuel » et « contrôle » y ont un profil à part, pour ne pas changer celui de la condition adaptative.
- Les PDF importés avant cette version sont dans « Sans cours », à ranger.

## 4. Les PDF

| | Diapos | Texte |
|---|---|---|
| Pour | Cours en diapositives | Articles, polycopiés, sujets |
| On voit | L'image de la page, une à la fois | Le texte remis en forme |
| Une « phrase » est | Un bloc : une puce, une légende, un titre | Une phrase |
| Un « paragraphe » est | La diapo entière | Un paragraphe |

ReadFlow devine le type à l'import. On peut changer à l'import, puis à tout moment dans le menu du document. Sur les 18 PDF du dossier de cours : 11 reconnus comme diapos, 7 comme textes.

### Retrouver les mots et les blocs

Le texte et la position des mots viennent du PDF, jamais de l'image. Le navigateur pose chaque mot, transparent, au-dessus de l'image : on peut donc le regarder, le sélectionner, double-cliquer dessus.

1. Des mots proches sur une même hauteur forment une ligne, sans traverser le bord d'un schéma ni d'une colonne.
2. Des lignes proches et alignées forment un bloc.
3. Nouveau bloc à chaque puce. Si les puces sont dessinées et donc invisibles dans le PDF (Beamer), on se sert du retrait, de la ligne qui finit avant la marge et de la ponctuation finale.
4. Une cellule de tableau est un bloc, une fraction reste entière.
5. Textes tournés, pieds de page répétés et numéros sont ignorés.
6. Un bloc de plus de 45 mots est coupé à la fin d'une phrase.

Un cours de 130 pages est prêt en 3 s environ. L'image d'une page est fabriquée la première fois qu'on l'affiche, puis gardée.

### Suivi du regard sur une diapo

- La distance horizontale compte aussi (colonnes), et la tolérance dépend de la taille de chaque ligne.
- Passer d'un bloc à un autre est un « saut », pas un retour en arrière.
- Un titre ou un bloc trop court ne déclenche jamais d'aide automatique.
- Il faut 5 fixations au lieu de 8 pour faire confiance au score. Valeur de départ, à régler après les premières séances.

**La détection est moins sûre que sur un texte rédigé.** Le journal indique le type d'affichage : ne jamais additionner les deux.

## 5. La révision

### Pendant la lecture

Bouton « À revoir » ou touche **R** : garde le passage regardé ou sélectionné, sinon toute la diapo. Un second appui retire la marque. C'est le signal le plus fiable de difficulté.

### Passage lu vite

Une diapo (ou un paragraphe) riche en termes nouveaux est quittée après très peu de regards : « Lue vite. À revoir la prochaine fois ? ». Le système décrit un fait, il ne dit pas que le lecteur est inattentif.

- C'est un survol si moins de 40 % des mots sont regardés, en moins de la moitié du temps attendu, avec au moins un terme inconnu. Il faut 25 mots, 3 s d'affichage et un regard suivi la moitié du temps.
- La question est posée si *degré de survol × utilité du signal pour ce lecteur* ≥ 0,25. L'utilité monte s'il accepte ou rate la question ensuite, baisse s'il refuse ou répond juste.
- Sans réponse, le passage apparaît dans la liste de fin, décoché.

Deux autres adaptations du rythme, la pause choisie et le repère de reprise, sont décrites dans `server/pacing.py`.

### Fin de séance

Un seul écran : la liste des passages marqués et des aides reçues. Les passages marqués et les aides **demandées** sont cochés d'avance, les aides seulement acceptées ne le sont pas. Si l'onglet est fermé trop tôt, les éléments cochés d'avance sont gardés.

### Début de la séance suivante

- **3 questions au maximum**, les points les moins sus d'abord. « Passer » et « Aller à la lecture » sont toujours possibles.
- Un point revient à **chaque nouvelle séance** du cours tant qu'il n'est pas su. Seule précaution : il n'est pas reposé dans l'heure, sauf avec « Réviser maintenant ».
- Après une erreur : une explication et la diapo d'origine.
- Un point est **su** quand le BKT dépasse 0,85, soit deux réponses justes de suite. Il quitte la liste, et y revient de zéro s'il pose de nouveau problème.
- Après une réponse juste, la question suivante sur ce point est différente. Sinon on mesurerait la mémoire du QCM.

### Les questions

- Une courte requête au LLM par question, préparée après la séance. Au plus 6 s d'attente si elle n'est pas prête.
- Le serveur vérifie la forme : 4 choix différents, une question qui se comprend sans voir le passage, pas la même que la précédente.
- Si le LLM ne répond pas : « Quel mot manque ? » sur le passage. Elle est remplacée dès que le LLM répond.
- « Question mal posée » en demande une autre, « Supprimer ce point » le retire.

**Le code ne peut pas vérifier que la réponse annoncée est exacte.** Avec le petit modèle de développement, quelques réponses sont discutables. Un meilleur modèle est prévu ; d'ici là, la diapo d'origine fait foi.

### Exemple de calcul

| | P(su) après la réponse | P(su) à l'essai suivant |
|---|---|---|
| Départ | | 0,20 |
| Juste | 0,47 | 0,63 |
| Juste | 0,86 : **su** | |
| Fausse au premier essai | 0,03 | 0,32 |

## 6. Le journal

Liste complète des événements : [ARCHITECTURE.md](ARCHITECTURE.md#5-le-journal-dune-séance). Chaque séance écrit un fichier dans `logs/`, avec le cours, l'affichage, la source du regard et l'usage (« cours » ou « evaluation »). Les révisions sont dans `logs/<lecteur>_<cours>_revision_<date>.jsonl`.

| Événement | Contenu |
|---|---|
| `page` | Diapo d'arrivée, de départ, durée |
| `mark`, `point_created`, `point_removed` | Passage, origine |
| `hint_shown` | Délai entre la fixation et l'indice |
| `gaze_gap` | Regard perdu plus de 0,5 s |
| `response` avec `seen` | Une offre restée hors de l'écran n'apprend rien au système |
| `review_shown`, `review_answer`, `review_skip`, `review_help` | Question, réponse, temps, probabilité avant et après |

`tools/analyze.py` ne met dans les moyennes par condition que les séances d'évaluation. Il compte à part les séances de cours, et les réponses justes au 1er, 2e, 3e essai sur un même point.

Tout reste sur le PC et hors de GitHub : PDF, images, points et journaux. Seuls les passages envoyés pour une aide ou une question partent chez le fournisseur du LLM.

## 7. Limites à écrire dans le dossier

- Paramètres du BKT donnés à la main : trop peu de réponses pour les apprendre.
- Le BKT suppose un point su ou non su, suit chaque point séparément et ignore l'oubli.
- Questions écrites par un LLM, dont l'exactitude n'est pas garantie.
- Schémas et images : aucune aide dessus.
- Suivi du regard sur diapos testé avec la souris, y compris par le chemin du Tobii, **pas encore avec un vrai Tobii**.

## 8. Solutions comparées

| Question | Solutions | Choix |
|---|---|---|
| Affichage | A. vraie diapo ; B. texte nettoyé ; C. réécriture par le LLM | **A pour les diapos, B pour les textes**. C peut inventer |
| Rangement | Un dossier par cours, ou une étiquette sur chaque PDF | **Étiquette** : déplacer un PDF est immédiat |
| Révision | QCM, réponse écrite corrigée par le LLM, réponse de mémoire où l'on se note | **QCM** : une observation juste ou fausse pour le BKT |
| Rythme | Calendrier (2, 5, 12, 30 jours), ou chaque séance jusqu'à ce que ce soit su | **Chaque séance** : une seule règle, facile à expliquer |
