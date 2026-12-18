# fabrique

Le pipeline des studios d'animation où les artistes sont des agents.

Les production trackers de studio gèrent des humains sur Blender, Maya, Houdini — graphe de tâches, versions, statuts, revues. **fabrique** gère des *agents* sur les mêmes DCC, avec la discipline qui va avec.

## La thèse en trois lignes

- **Le graphe de tâches est la file.** Pas d'assignation à négocier comme avec des humains : des dépendances strictes, et un `next` qui prend la tâche prête.
- **Publish vérifié, pas déclaré.** Chaque version publiée passe par un contrat mécanique — une frame proxy comparée à la référence. Le `verify:` d'aether, généralisé à la production.
- **La revue reste humaine.** Les modes de confiance remplacent les validations d'artistes : le mécanique en `full`, le destructif en `manual`, avec l'humain devant le viewport.

## L'architecture

Un graphe de tâches agnostique (SQLite — zéro dépendance, fichier committable) + des **adaptateurs DCC**. L'adaptateur expose quatre choses : l'état de la scène, les opérations, le rendu, la sauvegarde versionnée. Blender (`bpy`) aujourd'hui ; Maya, Houdini demain. L'adaptateur est la couture ; le graphe ne connaît pas Blender.

Construit avec [aether](https://github.com/ValentinFigue/aether) 2.0.1 comme couche discipline : plans critiqués, campagnes swarm, `strict_verify`, matrice de production au close-out.

## Statut

MVP en construction. Slice 1 : le cœur pipeline — SQLite (shots, assets, tâches, versions, dépendances, flux de statuts) et l'API claim/publish.
