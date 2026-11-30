**Auteurs : Aldave Torres, Carlos Felipe Sebastian \- Ben Cheikh, Youssef \- Ouazib, Riadh**

**Titre**  
ReadFlow \- Assistance adaptative pour une lecture scientifique fluide par analyse du regard

**Motivation / Objectif**

**Contexte et besoin.** La lecture d'un document scientifique peut être exigeante : le lecteur peut relire une phrase, buter sur un terme ou rencontrer une notion complexe. Les outils d'assistance courants (dictionnaires, reformulation, résumés, etc.) nécessitent généralement une action explicite du lecteur, pouvant interrompre sa lecture. Les utilisateurs ciblés sont principalement les étudiants, chercheurs et lecteurs de contenus scientifiques.

Notre problématique est donc : **comment détecter des indices de difficulté à partir du regard et des interactions du lecteur, afin de lui proposer une aide adaptée au bon moment, sans perturber sa lecture ?**

**Résultat attendu.** Le projet vise à réaliser un prototype exploitant des indices oculométriques (fixations prolongées, régressions/relectures, temps passé sur une zone) pour estimer une difficulté probable et proposer une aide adaptée (**surlignage de mots-clés, définition, reformulation, explication ou résumé**), que le lecteur peut accepter ou ignorer. L'objectif est de faciliter la compréhension tout en limitant les interruptions et l'effort supplémentaire.

**Principe de l’environnement**  
L'environnement sera une application interactive de lecture de documents scientifiques, associant en temps réel le regard du lecteur aux différentes zones du texte et enregistrant ses interactions. Afin de limiter la complexité des mises en page, le prototype utilisera dans un premier temps un format de document contrôlé.

Scénario d'utilisation. Une étudiante lit un extrait scientifique. Sur un passage complexe, plusieurs relectures et fixations prolongées conduisent le système à estimer une difficulté probable et à proposer une aide (surlignage de mots-clés, définition ou reformulation). L'étudiante peut la consulter, l'ignorer ou l'évaluer ; ses interactions pourront influencer les aides suivantes.

**Périphérique**  
Le périphérique spécifique utilisé sera un oculomètre (eye tracker) permettant d'enregistrer le regard du lecteur et de le mettre en correspondance avec les zones du texte affiché.

La souris et le clavier seront utilisés comme modalités complémentaires pour naviguer dans le document et interagir avec les aides (acceptation, refus, feedback, sélection de mots ou passages).

**Modélisation / Adaptation**

***Éléments du profil modélisés :***

* **Difficulté locale estimée :** estimation d'une difficulté probable sur le passage actuellement lu à partir des fixations, régressions/relectures et du temps passé sur une zone, en tenant compte de l'incertitude de ces indices.  
* **Préférences d'aide :** profil progressivement construit à partir des acceptations, refus et feedbacks afin d'identifier les préférences concernant le type, le niveau de détail et la fréquence des aides.

***Éléments adaptés :***

* Déclenchement d’une aide (quand et sur quel passage).  
* Type d’aide : surlignage des mots-clés, définition, reformulation, résumé, exemple.  
* Niveau de détail et fréquence des aides.

Le contenu des aides pourra être généré à l'aide d'un LLM. Les instructions transmises au modèle pourront être adaptées en fonction de la difficulté estimée, du passage concerné et des préférences progressivement apprises.

***Deux boucles d’adaptation :***

* **Boucle courte :** lorsqu'une difficulté probable est détectée pendant la lecture, le système peut proposer une assistance contextualisée au lecteur.  
* **Boucle longue :** les acceptations, refus et feedbacks permettent d'ajuster progressivement le type, le niveau de détail et la fréquence des futures aides.

**Difficultés**

* **Fiabilité de la détection :** une fixation prolongée ou une relecture ne traduit pas nécessairement une difficulté de compréhension ; l'incertitude de ces indices devra être prise en compte.  
* **Contraintes techniques :** calibration, mouvements de tête, lunettes ou pertes de suivi peuvent dégrader les données. L'association entre regard et texte peut également être complexifiée par la mise en page (colonnes, figures, tableaux, équations).  
* **Disponibilité du matériel :** l'accès aux oculomètres étant partagé entre plusieurs groupes, les phases de développement et de test devront être anticipées.  
* **Qualité des aides :** les contenus générés par un LLM peuvent être incorrects ou inadaptés au contexte scientifique.  
* **Timing et intrusivité :** les interventions doivent être proposées au bon moment et rester faciles à ignorer afin de ne pas perturber la lecture.  
* **Évaluation :** il faudra vérifier à la fois la pertinence de la détection et l'effet de l'assistance sur la compréhension et l'expérience de lecture. mesurer la compréhension (quiz factuel et déductif), le temps total, l’effort ressenti et les interruptions.   
* **Enjeux éthiques :** les données oculométriques soulèvent des questions de consentement et de vie privée ; une assistance trop systématique pourrait également réduire l'autonomie du lecteur, voire créer une dépendance.