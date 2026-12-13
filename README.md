# Une sandbox de développement par dépôt avec OpenCode

L’agent `sandbox-init` prépare ton projet **là où il se trouve**. Il inspecte
les fichiers du dépôt, adapte la configuration, démarre Docker avec gVisor et
vérifie que l’application répond. Tu gardes ton éditeur et ton dépôt Git sur
l’hôte. Pas besoin de copier le projet ou de lancer un orchestrateur.

**L’agent est déjà installé ?** Depuis la racine du projet, lance :

```bash
opencode run --agent sandbox-init "Prépare la sandbox de ce projet, démarre le serveur de dev et vérifie son URL."
```

Il y a deux étapes distinctes : `sandbox-init` s’exécute **sur l’hôte** pour
préparer Docker ; `./.sandbox/sandbox agent` ouvre ensuite OpenCode **dans
la sandbox** pour travailler sur le code.

## 1. Préparer la machine une seule fois

Conserve ce répertoire `agentic-sandbox` à un emplacement stable, **en dehors**
des applications à préparer. Les lanceurs locaux pointent vers cette installation.

Prérequis : Linux x86_64 ou ARM64, Python 3.10+, PyYAML, `iproute2`, Bash,
Docker Engine récent accessible sans `sudo` et [OpenCode 2](https://opencode.ai/docs/)
avec un modèle utilisable sur l’hôte. Docker Compose n’est pas nécessaire.

```bash
cd /chemin/vers/agentic-sandbox
opencode --version
docker info
python3 -c 'import yaml'
./sandbox doctor
```

- Si Python ne trouve pas `yaml` : `sudo apt install python3-yaml` sous
  Debian/Ubuntu ou `sudo pacman -S python-yaml` sous Arch.
- Si Docker fonctionne mais que `runsc` manque, lance `bash install-gvisor.sh`
  puis `./sandbox doctor`. Le script utilise `sudo` pour installer gVisor,
  l’enregistrer et recharger Docker. Voir aussi
  [l’installation officielle](https://gvisor.dev/docs/user_guide/install/).
- Si OpenCode n’a pas encore de modèle, ouvre `opencode`, puis utilise
  `/connect` et `/models`.

Une fois `Docker : runsc déclaré` affiché, installe l’agent :

```bash
./sandbox install-agent
```

Cette commande installe le [profil de l’agent](assistant/agent.md) et
sa [procédure d’initialisation](assistant/SKILL.md) dans la configuration
utilisateur OpenCode. Elle affiche les chemins et refuse d’écraser des
fichiers différents. Par défaut :

```text
~/.config/opencode/agents/sandbox-init.md
~/.config/opencode/skills/sandbox-init/SKILL.md
```

## 2. Initialiser un projet avec l’agent

**Change de dossier** : les commandes suivantes se lancent à la racine de
ton application, dans un terminal de l’hôte.

```bash
cd /chemin/vers/mon-projet
opencode run --agent sandbox-init "Inspecte ce dépôt et prépare sa sandbox. Utilise le gestionnaire de paquets du projet, démarre le serveur et donne-moi l’URL vérifiée."
```

Tu peux aussi ouvrir `opencode`, sélectionner l’agent `sandbox-init` et lui
donner la même consigne. Si OpenCode demande une autorisation, vérifie que la
commande utilise le lanceur de ton installation `agentic-sandbox`.

**Monorepo :** indique précisément l’application à démarrer, en restant à
la racine pour conserver l’accès aux dépendances partagées :

```bash
opencode run --agent sandbox-init "Prépare la sandbox pour apps/web. Le lockfile pnpm est à la racine. Vérifie que le frontend répond."
```

L’agent examine les scripts, les versions et les fichiers de verrouillage.
Il prépare `.sandbox/sandbox.yaml`, vérifie l’isolation, installe les
dépendances manquantes **dans le conteneur** si le projet le permet, puis
teste le serveur. Le premier lancement construit l’image Docker et télécharge
Chromium. Si une dépendance privée, un service ou un runtime manque, l’agent
doit préciser ce qui bloque.

Le détecteur reconnaît npm, pnpm et Yarn, les scripts `dev`, `start` et
`serve`, ainsi que les commandes courantes de Vite, Next.js, Astro, Nuxt,
Angular et les sites HTML statiques. L’image fournit Node 24, Corepack et
Python 3. Pour une autre pile, demande à l’agent de vérifier sa compatibilité.

## 3. Vérifier le résultat

Depuis le même dépôt :

```bash
./.sandbox/sandbox status    # état, port réel et profil OpenCode
./.sandbox/sandbox check     # gVisor, réseau, Node, OpenCode et Chromium
```

Exemple de sortie pour une application web :

```text
PROJET                  SANDBOX  SERVEUR  RÉSEAU      URL
local-…                 active   prêt     restricted  http://127.0.0.1:3001
```

Ouvre **l’URL affichée**, pas forcément le port indiqué par le framework.
Le port hôte est choisi entre 3000 et 3999. Pour un dépôt sans serveur,
`non configuré` est normal : tu peux déjà ouvrir l’agent de développement.

## 4. Travailler dans la sandbox

```bash
./.sandbox/sandbox agent        # interface interactive OpenCode
./.sandbox/sandbox shell        # shell dans /workspace
./.sandbox/sandbox run npm test # exemple si le projet utilise npm
```

Pour une mission ponctuelle :

```bash
./.sandbox/sandbox agent "Analyse le frontend, corrige le bug de navigation et lance les tests."
```

Le profil OpenCode de l’hôte n’est pas importé. Au premier lancement dans
la sandbox, utilise `/connect` et `/models` si nécessaire. Les conversations
et connexions sont conservées dans un volume propre au dépôt. Le déplacer
change l’identité du volume.

```bash
./.sandbox/sandbox down       # arrêter en conservant les sources et le profil
./.sandbox/sandbox up --dev   # reprendre avec le serveur configuré
./.sandbox/sandbox agent      # retrouver OpenCode
```

Sans serveur configuré, utilise `./.sandbox/sandbox up` à la place de `up --dev`.
Pour un deuxième projet, recommence à l’étape 2 dans son propre répertoire.

## Ce qui est créé ou partagé

```text
mon-projet/
├── .sandbox/
│   ├── sandbox.yaml   # configuration du projet, partageable sans secrets
│   ├── sandbox        # lanceur local lié à cette machine
│   └── .gitignore     # exclut le lanceur de Git
└── …                  # sources existantes
```

Tu peux versionner `.sandbox/sandbox.yaml` et `.sandbox/.gitignore`.
Après un clone, relance l’agent pour créer le lanceur local. L’initialiseur
conserve la configuration existante. Pour examiner les valeurs effectives :
`./.sandbox/sandbox config`.

Le dépôt est monté en **lecture-écriture** sous `/workspace` : les modifications
et suppressions sont visibles immédiatement sur l’hôte. Utilise Git depuis
l’hôte pour les relire. Les chemins usuels déjà présents au démarrage comme
`.git`, `.sandbox`, `.env`, `.env.local` et `.npmrc` sont masqués dans le
conteneur. Ce masquage n’est pas exhaustif : les fichiers ajoutés ensuite,
les noms personnalisés et le contenu de `node_modules`, `.venv` et `vendor`
ne sont pas filtrés. Garde tes secrets hors du dépôt. Les processus du
projet ont les mêmes droits que l’agent dans la sandbox.

## Dépannage

| Symptôme | Action |
|---|---|
| OpenCode ne trouve pas `sandbox-init` | Relance `./sandbox install-agent` depuis `agentic-sandbox` avec le même utilisateur, puis ouvre OpenCode sur l’hôte. |
| `./.sandbox/sandbox` est absent | Vérifie que tu es à la racine du bon dépôt et relance l’étape 2. |
| Le serveur ne démarre pas | Lance `./.sandbox/sandbox logs dev`. Vérifie que `dev.command` écoute sur `0.0.0.0` au port `preview.app_port`. |
| Le fournisseur IA ou npm ne répond pas | Consulte `./.sandbox/sandbox logs relay`. Ajoute uniquement les domaines HTTPS indispensables dans `network.allow_https` ; la liste remplace les valeurs par défaut. |
| La configuration a changé | Lance `./.sandbox/sandbox down` puis `./.sandbox/sandbox up --dev`. |
| `PORT` impose un mauvais port | Lance `unset PORT` avant de redémarrer. |

### Voir la proposition sans écrire de fichiers

Depuis le dépôt applicatif, avec le chemin du lanceur installé :

```bash
SB=/chemin/vers/agentic-sandbox/sandbox
"$SB" init . --dry-run              # ajouter --app apps/web pour un monorepo
```

Pour initialiser manuellement si le modèle n’est pas disponible :

```bash
"$SB" init .
"$SB" -C . up
# Installer les dépendances selon le projet, par exemple pour package-lock.json :
"$SB" -C . run npm ci
"$SB" -C . dev
```

**Références :** [valeurs par défaut](sandbox.example.yaml) ·
[test Vite et pnpm](tests/local.py) · [guide du template et des projets nommés](GUIDE-TEMPLATE.md).
