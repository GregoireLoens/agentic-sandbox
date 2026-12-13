# Sandbox v2 — plusieurs projets simultanés

**Statut : v2 implémentée.** La [v1](SPEC.md) reste disponible sous le nom
`default`. La v2 gère plusieurs projets depuis un seul lanceur, sans copier
le template ni choisir chaque port.

Le [lanceur](sandbox) utilise [control.py](control.py) pour le ciblage, les
réservations de ports, le lancement groupé et les états. [engine.py](engine.py)
gère Docker et [dev.py](dev.py) supervise le processus dans la sandbox.
L’interface locale comprend `create(nom)`, `list_projects()`,
`batch("up", noms, dev=True)` et `Project(nom).status()`. Le futur tableau
de bord pourra s’appuyer sur ces opérations. Aucun socket Docker n’est monté
dans les projets.

Exemple côté orchestrateur, depuis l’hôte :

```python
from control import batch

for result in batch("up", ["boutique", "blog"], dev=True):
    if "error" in result:
        print(result["project"], result["error"])
    else:
        print(result["project"], result["server"], result["url"])
```

Le résultat est ordonné selon la demande, indépendamment de l’ordre de fin
des démarrages. Une erreur de validation du lot lève une exception avant
le lancement. Un échec opérationnel par cible est exposé dans `error`.

## 1. Parcours utilisateur

Deux projets web indépendants, deux serveurs Vite et deux agents :

```bash
./sandbox create boutique
./sandbox create blog
# Placer les sources dans projects/boutique/workspace/ et projects/blog/workspace/.
# Définir dev.command dans chaque sandbox.yaml (exemple en section 3).
./sandbox up boutique blog
./sandbox -p boutique run npm ci
./sandbox -p blog run npm ci
./sandbox dev boutique blog
./sandbox list
```

Sortie attendue sur une machine où les ports 3000 et 3001 sont libres :

```text
PROJET    SANDBOX   SERVEUR   RÉSEAU       URL
boutique  active    prêt      restricted   http://127.0.0.1:3000
blog      active    prêt      restricted   http://127.0.0.1:3001
```

```bash
# Terminal 1
./sandbox -p boutique agent
# Terminal 2
./sandbox -p blog agent
# Terminal 3
./sandbox -p boutique test
./sandbox down boutique
./sandbox -p blog status       # serveur, agent et session toujours actifs
```

`up` prépare la sandbox ; `dev` démarre le serveur en arrière-plan dans
une sandbox active. Une fois les dépendances installées, `up --dev boutique blog`
enchaîne les deux opérations. Ni installation de dépendances, ni exécution
d’un script du projet sans demande explicite.

## 2. Ciblage et compatibilité

| Commande | Comportement |
|---|---|
| `create NOM` | Crée le dossier, une configuration minimale et un workspace vide. Refuse tout écrasement. |
| `list` | Affiche tous les projets, même arrêtés. `--json` fournit les mêmes champs pour les scripts. |
| `up [--dev] NOM…` | Démarre les projets demandés en parallèle. Idempotent à configuration égale. |
| `dev NOM…` | Démarre un serveur déclaré par projet, sans dupliquer un processus déjà actif. |
| `down NOM…` | Arrête les serveurs et retire les ressources temporaires des projets ciblés. |
| `-p NOM agent ["mission"]` | Ouvre OpenCode ou lance une mission dans un seul projet. |
| `-p NOM logs [dev\|relay]` | Journaux du serveur ou du relais, sans mélange entre projets. |
| `-p NOM config\|status\|check\|shell\|run\|init-test\|test` | Commandes v1 appliquées au projet sélectionné. |
| `-p NOM reset opencode` | Profil du seul projet ciblé, à l’arrêt et après confirmation du nom du volume. |

- Sans cible, les commandes v1 continuent de viser `default`, le projet
  actuel à la racine. Il conserve son `workspace/`, son `sandbox.yaml`, ses
  noms Docker et son volume OpenCode. Aucune migration ou interruption à
  l’installation de la v2. `default` est réservé et peut être ciblé explicitement.
- Pour `up`, `dev` et `down`, accepter soit une liste de noms, soit `-p NOM`,
  jamais les deux. Une commande sans cible ne vise **jamais tous les projets**.
  `run` et `agent` transmettent les arguments après le verbe tels quels.
- Pas de « projet courant » partagé entre terminaux. Afficher la cible avant
  toute opération interactive. Un nom inconnu est une erreur, sans repli sur
  `default`. Aucun effacement de sources dans cette version.

## 3. Organisation et configuration

```text
agentic-sandbox/
├── sandbox
├── sandbox.example.yaml           # valeurs communes du template
├── sandbox.yaml                   # projet default uniquement
├── workspace/                     # sources de default
└── projects/                      # ignoré par Git et le build Docker
    ├── boutique/
    │   ├── sandbox.yaml
    │   └── workspace/
    └── blog/
        ├── sandbox.yaml
        └── workspace/
```

`projects/blog/sandbox.yaml` :

```yaml
version: 2
preview:
  host_port: auto
  app_port: 3000
dev:
  command: [npm, run, dev, "--", "--host", "0.0.0.0", "--port", "3000"]
  ready_timeout_seconds: 30
resources:
  cpus: 2
  memory_mib: 2048
  pids: 512
```

- Les projets nommés héritent des valeurs du template v1, sauf `version: 2`
  et `preview.host_port: auto`. Chaque fichier local surcharge ces valeurs ;
  les listes remplacent les listes. **Aucun héritage de la configuration de
  `default`**, notamment des domaines autorisés. La validation stricte v1 reste
  applicable. Un fichier `version: 1` conserve la sémantique v1.
- `dev.command` est facultatif, sans valeur par défaut. Liste non vide de
  chaînes, exécutée directement dans `/workspace` sous l’UID de la sandbox.
  Aucun shell ni interpolation sur l’hôte. `dev` sans commande explique le
  champ manquant. `ready_timeout_seconds` : entier de 1 à 300, défaut 30.
- Les noms respectent `^[a-z][a-z0-9-]{0,39}$`. Refuser les chemins,
  traversées, liens symboliques sur les dossiers gérés et fichiers de
  configuration. Seul le `workspace/` sélectionné est monté dans la sandbox.

## 4. Ports et démarrage simultané

- Tous les projets peuvent écouter sur le même port **interne**. Playwright
  utilise `127.0.0.1:app_port` dans son conteneur. Chaque relais publie
  uniquement sur `127.0.0.1:host_port` de l’hôte.
- `auto` : réutiliser le dernier port attribué s’il est libre, sinon choisir
  le premier disponible entre 3000 et 3999. L’affectation est conservée dans
  un état privé de l’hôte, hors des sources et de la configuration. `config`
  affiche `auto`, `status` et `list` le port réel. À l’arrêt, afficher le
  dernier port comme indicatif, sans présenter l’URL comme active.
- Pour un lot, traiter les ports fixes avant les automatiques ; départager
  les automatiques dans l’ordre des noms saisis. `PORT` reste prioritaire pour
  une cible unique ; le refuser pour plusieurs cibles. Deux ports fixes
  identiques dans un lot sont une erreur de validation avant démarrage.
- Verrou court pour l’attribution des ports ; la publication Docker confirme
  la réservation. En cas de course avec un autre processus, réessayer en
  mode `auto`. Un port fixe occupé ou une plage épuisée produit une erreur
  explicite, sans arrêter le propriétaire du port.
- Valider tous les noms et configurations avant mutation. Construire l’image
  commune une fois ; lancer ensuite jusqu’à deux démarrages en parallèle.
  Verrou par projet pour éviter les doubles créations. Deux commandes sur
  des projets différents ne se bloquent pas pendant les contrôles Chromium.
- Si un démarrage échoue après validation, retirer uniquement les ressources
  temporaires créées pour ce projet. Conserver les autres projets et tous les
  volumes. Afficher un bilan par cible ; code de sortie non nul si au moins
  une cible échoue. Une nouvelle tentative ne redémarre pas les projets sains.

## 5. Cycle de vie et isolation

- Identité Docker dérivée de l’UID, du chemin réel de l’installation et du
  nom du projet, avec labels d’appartenance vérifiés avant toute suppression.
  Deux installations utilisant le même nom doivent rester indépendantes.
- Par projet : conteneur `runsc`, profil OpenCode, caches temporaires, réseaux,
  relais, limites CPU/RAM/PID et artefacts Playwright séparés. Seules les
  couches immuables de l’image sont communes. Pas de partage de jetons,
  sessions, dépendances ou règles réseau entre projets. Aucune route entre
  projets, même via le relais. Les limites de ressources sont **par projet**,
  sans promesse de réservation de mémoire sur l’hôte.
- `status` distingue sandbox et serveur. États sandbox : `arrêtée`, `démarrage`,
  `active`, `erreur`. États serveur : `non configuré`, `arrêté`, `démarrage`,
  `prêt`, `erreur`. Détecter un processus mort après le lancement. Un serveur
  est prêt si son processus est vivant et si le relais atteint le port
  applicatif avant expiration du délai.
- Un échec de `dev` laisse la sandbox accessible pour diagnostic ; afficher
  la commande de consultation des journaux. `down` demande un arrêt propre
  du serveur et d’OpenCode avant nettoyage. Un projet arrêté libère son port.

## 6. Recette d’acceptation

1. **Compatibilité** : mettre à jour une v1 active. Vérifier que `default`
   garde son identifiant Docker, son port et une session OpenCode existante.
2. **Lancement groupé** : créer deux projets, lancer `up --dev boutique blog`
   avec les dépendances préparées. Vérifier deux URL distinctes depuis
   l’hôte, contenu propre à chaque projet, WebSocket/HMR et tests Playwright
   simultanés. Les deux applications écoutent sur le même port interne.
3. **Concurrence** : lancer deux `up` indépendants en parallèle, puis deux
   `up` pour la même cible. Vérifier l’absence de collisions et de doublons.
4. **Isolation** : exécuter [la recette interprojets](tests/projects.py)
   depuis une seule installation. Vérifier les refus dans les deux sens,
   les profils distincts et les captures séparées. Mettre un projet en
   `offline` et vérifier que l’autre conserve son accès autorisé à npm.
5. **Pannes** : occuper un port fixe, provoquer un crash serveur et simuler
   un délai dépassé. Vérifier le bilan, le code de sortie et la continuité
   du projet sain. Vérifier qu’un port `auto` indisponible est remplacé.
6. **Persistance** : arrêter puis recréer uniquement `boutique`. Retrouver
   sa conversation et son port si libre. Vérifier que le conteneur, le
   serveur et l’agent de `blog` ont gardé leurs identifiants de processus.
7. **Ciblage** : vérifier qu’un nom inconnu, `../blog`, un lien symbolique
   ou une commande ambiguë ne modifie aucun projet. Vérifier qu’un `down`
   sans cible n’arrête que `default`.

Hors périmètre : plusieurs agents partageant un même workspace, communication
privée entre projets, bases de données mutualisées et suppression automatique
des fichiers d’un projet.
