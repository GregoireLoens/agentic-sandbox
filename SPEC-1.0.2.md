# Sandbox 1.0.2 — compatibilité et validation

**Statut : spécifiée, non implémentée.** Base : `v1.0.1`.
Cette version rend la détection fiable sur des dépôts réels et aligne la
documentation sur le comportement effectif. Aucune nouvelle brique
d’orchestration.

Objectif : qu’un dépôt Next.js, Astro, npm, pnpm ou Yarn puisse être préparé
puis vérifié sans correction manuelle, et que chaque promesse du README soit
couverte par une commande reproductible.

## 1. Version Node exacte

### Constat

Le détecteur compare les contraintes à `(24, 0, 0)` en dur
([bootstrap.py](bootstrap.py#L111)), alors que l’image fournit Node
`24.24.0`. Résultats reproduits :

| `engines.node` | Détecteur | Réalité |
|---|---|---|
| `>=24.10.0` | incompatible | compatible |
| `<24.10.0` | compatible | incompatible |
| `>=26` | incompatible | incompatible |

### Exigences

- **R1.1** — Une seule source de vérité pour la version du runtime. Lire
  `NODE_VERSION` depuis l’image lorsque `docker image inspect` est possible,
  sinon utiliser une constante `RUNTIME_NODE` mise à jour avec le Dockerfile.
- **R1.2** — Supporter les plages npm courantes : `>=`, `>`, `<=`, `<`, `=`,
  `^`, `~`, `x`/`*`, `||`, espaces et plages hyphen (`24.10.0 - 24.20.0`).
- **R1.3** — Un avertissement ne bloque jamais `init`. Le message indique la
  contrainte du projet et la version réellement disponible.
- **R1.4** — Une contrainte non reconnue produit un avertissement explicite,
  jamais un faux « compatible ».

### Critères d’acceptation

1. Table de tests : `>=24.10.0` vrai, `<24.10.0` faux, `>=26` faux, `24.x`
   vrai, `^24.10.0` vrai, `~24.9.0` faux, `>=24 <25` vrai.
2. Mise à jour simulée de l’image vers `25.0.0` : les décisions changent sans
   modifier le code du détecteur.
3. `init --dry-run` reste sans effet de bord.

## 2. Commande de développement

### Constat

Un script `vite --host 127.0.0.1` produit
`npm run dev -- --host 0.0.0.0 --port 5173 --strictPort`, sans remplacer le
premier `--host`. Un script `vite --host` sans valeur produit deux tokens
`--host`. Les scripts composés ne reçoivent aucun argument, ce qui est correct
mais insuffisamment expliqué.

### Exigences

- **R2.1** — Pour un script simple, réécrire les tokens existants au lieu
  d’empiler des doublons : `--host`, `--hostname`, `-H`, `--host=…`,
  `--hostname=…` et `-H=…`.
- **R2.2** — Remplacer une valeur de boucle locale (`127.0.0.1`, `localhost`,
  `::1`, `[::1]`) par `0.0.0.0`. Si le drapeau n’a pas de valeur, insérer
  `0.0.0.0` sans consommer l’argument suivant.
- **R2.3** — Ne pas dupliquer `--port`, `-p` ou `PORT=` ; conserver la valeur
  explicite du projet.
- **R2.4** — Ne pas dupliquer `--strictPort` pour Vite.
- **R2.5** — Pour un script composé (`&&`, `||`, `;`, `|`, nouvelle ligne),
  aucun argument n’est ajouté : avertissement et `dev.command` à corriger par
  l’agent.
- **R2.6** — Les arguments ajoutés restent après `--` pour npm uniquement ;
  pnpm et Yarn les reçoivent directement.

### Critères d’acceptation

Table exacte attendue :

| Script | Commande générée |
|---|---|
| `vite --host 127.0.0.1` | `npm run dev -- --host 0.0.0.0 --port 5173 --strictPort` |
| `vite --host` | `npm run dev -- --host 0.0.0.0 --port 5173 --strictPort` |
| `vite --host=127.0.0.1` | `npm run dev -- --host=0.0.0.0 --port 5173 --strictPort` |
| `next dev -H 0.0.0.0` | `npm run dev -- --port 3000` |
| `vite --port 5173 && echo fini` | `npm run dev` + avertissement |
| `PORT=4000 vite` | `npm run dev -- --host 0.0.0.0` |

Un serveur Vite réellement démarré avec le premier cas doit répondre en
`HTTP 200` sur `0.0.0.0:5173`.

## 3. Workspaces et monorepos

### Constat

- `pnpm-workspace.yaml` seul n’est pas reconnu : le détecteur retombe sur
  `pnpm --dir ./apps/web`, qui fonctionne mais ignore le filtre et les
  dépendances internes.
- Les commandes npm et Yarn n’ont pas de validation de bout en bout.
- Un dépôt avec plusieurs lockfiles ou un `packageManager` contradictoire
  produit un comportement implicite.

### Exigences

- **R3.1** — Lire les workspaces depuis `package.json` (`workspaces`) **et**
  depuis `pnpm-workspace.yaml` (`packages`).
- **R3.2** — Résolution : utiliser le nom du package s’il correspond à un
  motif de workspace ; sinon utiliser le mode dossier du gestionnaire.
- **R3.3** — Commandes :
  - npm : `npm --workspace <nom> run <script>` ;
  - pnpm : `corepack pnpm --filter <nom> run <script>`, sinon `--dir` ;
  - Yarn : `corepack yarn workspace <nom> run <script>`, sinon `--cwd`.
- **R3.4** — En cas de plusieurs lockfiles ou de `packageManager` différent
  entre la racine et l’application, produire une erreur explicite demandant
  de déclarer le gestionnaire.
- **R3.5** — Les dépendances internes (`workspace:*`, `link:`, `file:`) sont
  installées par le gestionnaire existant, sans réécriture des lockfiles :
  `npm ci`, `pnpm install --frozen-lockfile` ou `yarn install --immutable`.
- **R3.6** — Une application hors des motifs de workspace utilise le mode
  dossier, sans filtre silencieux.

### Critères d’acceptation

1. Monorepo pnpm avec `pnpm-workspace.yaml` seul : commande `--filter`
   contenant le nom du package.
2. Monorepo npm avec `workspaces` : `npm --workspace <nom> run dev`, serveur
   `HTTP 200`.
3. Monorepo Yarn Berry avec `packageManager` : `yarn workspace …`,
   `HTTP 200`.
4. Dépendance interne `@repo/ui` : installation puis démarrage réussis, aucun
   lockfile modifié.
5. Application hors motif : mode dossier, avertissement, `HTTP 200`.
6. Deux lockfiles : erreur avant toute écriture.

## 4. CLI et documentation

### Constat

- `./.sandbox/sandbox --version` est documenté, mais
  `./.sandbox/sandbox -C . --version` affiche l’aide et sort en erreur.
- `PW_CONFIG_DIR` est documenté comme moyen de choisir une configuration
  Playwright, mais la variable de l’hôte n’est pas transmise au conteneur.
- `status` affiche le message « ancienne instance » avant l’erreur de
  configuration lorsque les deux s’appliquent.

### Exigences

- **R4.1** — `--version`, `-v` et `version` sont traités avant `-C` et `-p`,
  sans accès Docker ni lecture de configuration.
- **R4.2** — `test --config-dir DOSSIER` choisit la configuration Playwright.
  Le chemin doit rester sous `/workspace` ; il est transmis au conteneur.
  `PW_CONFIG_DIR` reste accepté dans la sandbox. `--dir` reste un alias
  documenté.
- **R4.3** — `status` affiche toutes les informations pertinentes : ancienne
  instance, configuration invalide et masques modifiés, sans masquer une
  erreur derrière une autre.
- **R4.4** — Le README ne contient aucune commande non exécutable. Chaque
  exemple est vérifié par un test de fumée.
- **R4.5** — `init-test` refuse toujours une configuration existante, avec un
  message qui indique le fichier concerné.

### Critères d’acceptation

1. `sandbox -C . --version` et `sandbox -p default --version` affichent
   `1.0.2`, code `0`.
2. `test --config-dir apps/web` fonctionne ; un chemin hors `/workspace` est
   refusé.
3. `status` avec ancienne instance et YAML invalide affiche les deux.
4. Un script parcourt les blocs de commandes du README et vérifie que chaque
   verbe existe dans `HELP`.
5. `init-test` sur un dossier déjà configuré : refus, fichier intact.

## 5. Hygiène des tests et des ressources

### Constat

Après les campagnes précédentes, `docker image ls` montre sept tags
`web-agent-*` pour une seule image distincte. `tests/local.py` construit une
image dans un chemin temporaire sans la supprimer.

### Exigences

- **R5.1** — Chaque suite supprime ses images, conteneurs, réseaux et volumes
  temporaires dans un bloc `finally` ou un `trap`.
- **R5.2** — Aucun conteneur, réseau ou volume `web-agent-*` ne subsiste après
  les suites, hormis ceux de l’installation `default` de l’utilisateur.
- **R5.3** — Les journaux de test restent sous `/tmp`, jamais dans le dépôt.
- **R5.4** — Un contrôle final compare les inventaires Docker avant et après
  et échoue si une ressource temporaire subsiste.

### Critères d’acceptation

1. Avant/après `tests/local.py` : aucun tag supplémentaire.
2. Après les trois suites : un seul tag par installation active.
3. `docker ps -a`, `docker network ls` et `docker volume ls` filtrés sur
   `web-agent-*` ne montrent aucune ressource de test.
4. `git status` reste propre après les suites.

## 6. Matrice de validation

| Scénario | 1.0.0 | 1.0.2 attendu |
|---|---|---|
| HTML statique | réel | réel |
| Vite | réel | réel |
| Next.js | détection seule | réel |
| Astro | détection seule | réel |
| Monorepo pnpm | réel | réel |
| Monorepo npm | non testé | réel |
| Monorepo Yarn | non testé | réel |
| Playwright racine | réel | réel |
| Playwright sous-dossier | réel | réel |
| Agent sur dépôt statique | réel | réel |
| Agent sur Next.js | non testé | réel |
| Agent sur monorepo | non testé | réel |
| Persistance des identifiants | fournisseur local | fournisseur local |
| Renouvellement OAuth tiers | non testé | documenté ou testé |
| Démarrage interrompu | non testé | couvert par 1.0.1 |
| YAML supprimé | non testé | couvert par 1.0.1 |

Chaque ligne « réel » doit citer une commande et un résultat daté dans
`SPEC.md`. Une ligne non testée reste explicitement marquée comme telle.

## 7. Recette de sortie

- Exécuter `bash tests/integration.sh`, `python3 tests/local.py`,
  `python3 tests/projects.py` et les nouveaux tests de robustesse.
- Exécuter le parcours agent sur Next.js, Astro et un monorepo npm ou Yarn.
- Vérifier l’hygiène Docker avant/après.
- Mettre à jour `README.md`, `GUIDE-TEMPLATE.md`, `SPEC.md` et `CHANGELOG.md`.
- Publier `v1.0.2` avec la matrice remplie.

## 8. Hors périmètre

- Orchestrateur, tableau de bord ou gestion centralisée de projets.
- Plusieurs agents sur un même workspace.
- Prise en charge native de macOS ou Windows.
- Installation automatique des dépendances sans demande explicite.
- Gestionnaire de secrets ou coffre-fort intégré.
- Publication de l’image sur un registre.

## 9. Fichiers concernés

`bootstrap.py`, `sandbox`, `engine.py`, `control.py`, `settings.py`,
`runtime/test.cjs`, `tests/local.py`, `tests/projects.py`,
`tests/robustness.py`, `README.md`, `GUIDE-TEMPLATE.md`, `SPEC.md`,
`CHANGELOG.md`.
