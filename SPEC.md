# Sandbox web v1 — contrat de fonctionnement

Objectif : retrouver sa session après `down` puis `up`, laisser OpenCode
installer les dépendances autorisées et vérifier l’application dans Chromium,
sans donner au projet un accès général à Internet ou au réseau local.

**Statut : v1.0.0 publiée.** Voir le [guide](README.md) et les
[valeurs par défaut](sandbox.example.yaml). Les corrections restantes sont
spécifiées dans [1.0.1](SPEC-1.0.1.md) et [1.0.2](SPEC-1.0.2.md).

## Parcours cible

```bash
cp sandbox.example.yaml sandbox.yaml    # facultatif : mêmes valeurs par défaut
./sandbox config                       # valide et affiche les valeurs effectives
./sandbox up
./sandbox agent                        # /connect puis /models au premier usage
./sandbox run npm ci                   # projet avec package-lock.json
./sandbox run npm run dev -- --host 0.0.0.0 --port 3000
# Dans un autre terminal :
./sandbox test                         # lance les tests Playwright du projet
./sandbox down
./sandbox up
./sandbox agent                        # historique et fournisseur retrouvés
```

Invariants : Linux et Docker local, `runsc` obligatoire, utilisateur non-root,
aucune capability, racine en lecture seule, pas de socket Docker ni de HOME
hôte. Le lanceur et sa configuration restent hors de `workspace/`. Le code
du projet est traité comme non fiable. Les scripts exécutés sous le même UID
qu’OpenCode peuvent lire ses données : cette version isole les projets entre
eux, pas les identifiants de l’agent vis-à-vis du projet.

## 1. Persistance OpenCode

- `project` par défaut : un volume Docker par copie du template, identifié
  par l’UID et le chemin réel du dossier comme le conteneur actuel. Renommer
  le dossier change l’identité ; `status` affiche le nom du volume à conserver.
  Refuser deux instances concurrentes sur le même état.
- Monter le volume hors de `/workspace`, avec répertoires privés `0700`
  appartenant à l’UID/GID courant. Y diriger `XDG_DATA_HOME`, `XDG_CONFIG_HOME`
  et `XDG_STATE_HOME` pour OpenCode. Conserver base des sessions, connexions,
  réglages, modèle et préférences. Ne pas importer le profil de l’hôte.
  Garder cache, HOME restant, `/tmp` et `/run/opencode` temporaires.
  Préserver `TMPDIR=/run/opencode` exécutable pour OpenTUI.
- `ephemeral` : aucun volume persistant monté. Repasser à `project`
  retrouve le volume précédent. `down`, une reconstruction d’image et un
  échec de démarrage ne suppriment jamais un volume existant.
- `./sandbox reset opencode` : uniquement à l’arrêt, afficher le volume et
  demander de confirmer son nom. Ne toucher ni aux sources ni aux autres projets.
- **Migration de l’instance actuelle** : ajouter `./sandbox migrate opencode`
  avant la première recréation. Fermer l’interface et arrêter proprement le
  service OpenCode, copier les trois répertoires `opencode` du HOME vers un
  volume neuf, hors du dépôt. Vérifier les droits et l’intégrité SQLite,
  exclure les marqueurs de processus obsolètes. Refuser d’écraser un volume
  existant. En cas d’échec conserver le conteneur initial et signaler la cause.
  Ne jamais lancer automatiquement `down` sur une ancienne instance.

**Recette** : connecter un fournisseur, créer une session repérable, recréer
le conteneur, rouvrir cette session et envoyer un message sans reconnexion
si le jeton est valide. Vérifier qu’une deuxième copie et le mode éphémère
ne voient pas cette session. Tester la migration sur une copie de données factices.

## 2. Réseau fermé par défaut

`restricted` signifie refus par défaut avec exceptions HTTPS. `offline`
supprime toutes les sorties, y compris vers le modèle distant. Aucun mode
ouvert implicite, même si le proxy tombe. La politique concerne l’exécution ;
les téléchargements de construction d’image sont effectués séparément par Docker.

```text
hôte 127.0.0.1:host_port → relais de prévisualisation → sandbox:app_port
                                                        ↓
                                    proxy de sortie → domaines HTTPS autorisés
```

- Réseau Docker interne dédié par projet, sans route directe vers l’extérieur.
  Interdire l’accès aux services de l’hôte, à la passerelle du bridge et aux
  autres projets. Vérifier le mode isolé du bridge et les règles de filtrage
  effectives : `--internal` seul n’est pas une preuve d’isolation.
- Seul le proxy de sortie peut joindre Internet. Autoriser `CONNECT` vers
  des noms exacts de la liste, port 443 uniquement. Résolution côté proxy,
  rejet des IP littérales et de toute réponse non publique, IPv4 comme IPv6,
  y compris adresses de l’hôte, LAN, lien local et métadonnées cloud.
  Connecter l’adresse validée sans nouvelle résolution. Pas de DNS externe
  direct depuis la sandbox, y compris via le résolveur Docker.
- Fournir les variables proxy aux processus ; la restriction doit aussi
  tenir quand ils les ignorent. Tester npm, OpenCode, le flux de connexion
  et Chromium. Afficher le domaine refusé sans URL complète, en-têtes ou
  jetons. La liste exemple est à vérifier avec le fournisseur réel ; un
  domaine autorisé peut recevoir des données du projet.
- Relais entrant limité à `127.0.0.1`, cible fixe, compatible WebSocket/HMR,
  sans fonction de proxy sortant. Aucune publication des ports OpenCode,
  Chromium ou du proxy. En mode `offline`, conserver la prévisualisation locale.

**Recette** : avec des destinations contrôlées, vérifier npm et une réponse
du modèle en streaming, puis les refus vers domaine absent, IP publique directe,
hôte, LAN, métadonnées, autre projet et DNS externe. Répéter sans variables
proxy, en IPv6 et proxy arrêté. Tester le rechargement à chaud depuis l’hôte.
Si les contrôles d’isolation échouent, `up` doit échouer sans lancer l’agent.

## 3. Playwright

- Première cible : Chromium headless dans la sandbox, accessible depuis
  OpenCode par le shell. Installer navigateur et bibliothèques à la construction,
  dans un chemin en lecture seule. Épingler la même version pour le navigateur
  et `@playwright/test` ; diagnostiquer une version projet incompatible.
  Aucune installation automatique au premier test.
- `./sandbox check` ouvre une page locale de contrôle et vérifie son contenu
  si Playwright est activé. `./sandbox test [arguments]` lance le runner local
  du projet, transmet `PLAYWRIGHT_BASE_URL`, fixe le nombre de workers et
  renvoie le code du runner. Le projet lit cette variable dans `use.baseURL`.
  Si la configuration ou le serveur manque, afficher la commande attendue.
- Captures et traces sur échec dans `workspace/test-results/`, rapport dans
  `workspace/playwright-report/`. Ces fichiers peuvent contenir des données
  privées ; les exclure du Git du projet. Aucune exposition du port de débogage.
- Valider d’abord Chromium sous `runsc` avec mémoire partagée privée. En cas
  d’incompatibilité, tester un conteneur navigateur dédié sur le réseau isolé.
  Ne pas basculer automatiquement vers `runc`, le mode privilégié ou l’IPC hôte.

**Recette** : en mode hors ligne, ouvrir une page locale, cliquer sur un bouton
et vérifier le DOM. Provoquer ensuite un échec, vérifier le code de sortie,
la capture et la trace. Vérifier que Chromium respecte la politique réseau.

## 4. Configuration et commandes

`sandbox.yaml` est lu sur l’hôte avec un parseur YAML sûr, jamais sourcé par
Bash. Le fichier est facultatif. Ordre : valeurs de l’exemple, fichier local,
puis `PORT` pour `preview.host_port` uniquement. Une liste fournie remplace
la liste par défaut. Aucun secret ou fragment de commande dans le YAML.

| Clé | Contrat v1 |
|---|---|
| `version` | entier `1` |
| `opencode.storage` | `project` ou `ephemeral` |
| `network.mode` | `restricted` ou `offline` ; en mode hors ligne la liste effective est vide |
| `network.allow_https` | liste de noms DNS exacts, sans URL, port, IP ou joker ; `[]` refuse tout |
| `preview.host_port`, `preview.app_port` | entiers 1024–65535 ; adresse de publication non configurable |
| `playwright.enabled` | booléen ; si faux, `test` explique comment l’activer |
| `playwright.base_url` | URL HTTP de boucle locale ; si omise, dérivée du port applicatif |
| `playwright.workers` | entier 1–8 |
| `resources.cpus`, `resources.memory_mib`, `resources.pids` | entiers strictement positifs |

`config` fonctionne sans Docker et signale les clés inconnues, doublons,
types invalides et contradictions avant toute modification. `status` indique
le runtime, le stockage, le réseau, l’URL et les écarts de configuration.
`up` est idempotent à configuration égale ; si elle change, indiquer qu’une
recréation est requise. `down` nettoie aussi les relais et réseaux du projet.

**Recette** : vérifier les défauts sans fichier, la priorité de `PORT`, une
liste vide et un port applicatif personnalisé. Une faute dans `network.mode`
doit produire une erreur avec le nom du champ sans créer de conteneur.

## Ordre de livraison

1. Parseur minimal et migration OpenCode, puis test de recréation.
2. Isolation et relais, puis validation sur le fournisseur choisi.
3. Prototype Chromium sous gVisor, puis runner et artefacts.
4. Finaliser `config`, `status`, `check` et les tests de bout en bout.

## Recette réalisée le 13 décembre 2026

Linux x86_64, Docker 29.10.1, runtime `runsc`, Node 24.24.0, OpenCode
2.5.1, Playwright 1.66.0 et Chromium 160.0.8195.19.

- Migration réelle : contrôle SQLite réussi, session `SANDBOX_OK` retrouvée
  après suppression et recréation, réponse identique via `agent --continue`
  avec le modèle Big Pickle. Le renouvellement OAuth d’un compte tiers
  n’a pas été testé.
- [Intégration](tests/integration.sh) : rejet des paramètres invalides,
  conservation de la source en cas de base corrompue, refus d’écrasement,
  installation npm, isolation entre profils, refus réseau y compris relais
  arrêté, mode hors ligne, port personnalisé, test de clic, capture PNG,
  trace ZIP et rapport HTML après échec volontaire.
- [Vite 7.3.8](tests/hmr.mjs) : réception de `full-reload` par WebSocket
  depuis l’hôte. Le serveur doit écouter sur toutes les interfaces du conteneur.
- [Deux projets simultanés](tests/projects.py) : les deux applications sont
  accessibles sur leurs ports hôte respectifs, mais aucune ne peut se
  connecter à l’autre par IP privée ou via la boucle locale. OpenCode
  conserve la clé factice du projet A après recréation sans la rendre
  disponible dans B. Le [fournisseur de test](tests/mock_provider.py)
  exige cette clé pour répondre en streaming, hors ligne.
- Captures forcées : test de page volontairement en échec avec une configuration
  CommonJS puis TypeScript désactivant les captures globalement et dans le
  projet. Dans les deux cas, PNG et trace produits, configuration originale
  inchangée et surcharge temporaire supprimée.
- Limites : profil accessible aux processus du même UID, relais sortant IPv4
  uniquement, proxy à configurer dans les configurations Playwright existantes,
  pas de filtrage du contenu d’un tunnel HTTPS autorisé.

## Consolidation 1.0.0

- Arrêt OpenCode : motif `/proc` corrigé, attente puis SIGTERM/SIGKILL si
  `opencode service stop` échoue. Le service factice est bien arrêté.
- Configuration invalide : `down`, `status` et les diagnostics restent
  accessibles. Testé avec un YAML volontairement cassé.
- Reprise : nettoyage des relais et réseaux orphelins avant `up`.
- Secrets : liste élargie et empreinte de configuration incluant les chemins
  masqués. Un `.env.production` ajouté après le démarrage déclenche
  « down puis up ».
- Agent : 26 règles de permission, dont refus de lecture des `.env`, édition
  limitée à `.sandbox`, shell limité au lanceur et à Git. Test réel avec
  Big Pickle sur un site statique : `HTTP 200 · 34 octets`, sources intactes,
  commandes hors lanceur refusées.
- Initialisation : workspace npm/pnpm/Yarn, avertissement Node 24, scripts
  composés, `--host 127.0.0.1` remplacé, Playwright en sous-dossier.
- Image : empreinte Dockerfile + `runtime/` ; une image plus récente que le
  conteneur est signalée par `status`.
- Validation : `tests/integration.sh`, `tests/local.py` et `tests/projects.py`
  passent sur l’image `runsc`, ainsi que le parcours réel de l’agent.
