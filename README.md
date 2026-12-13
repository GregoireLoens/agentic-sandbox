# Agentic Sandbox

**v1.0.0** · [Notes de version](CHANGELOG.md)

Fais tourner [OpenCode](https://opencode.ai/) dans un conteneur Docker isolé
par [gVisor](https://gvisor.dev/), directement depuis ton projet.

Tu gardes ton éditeur et Git sur ta machine. L’agent installe les dépendances,
lance le serveur de développement et exécute les tests dans la sandbox.
Vous travaillez sur les mêmes fichiers : tu peux suivre ses modifications
avec `git diff` et ouvrir l’application dans ton navigateur.

```bash
# À la racine d’un projet, après installation
opencode run --agent sandbox-init "Prépare la sandbox et lance l’application."

# Une fois la sandbox prête
./.sandbox/sandbox agent "Reproduis le bug du menu mobile et ajoute un test de régression."
```

## Installation

Il te faut Linux (x86_64 ou ARM64), Docker Engine accessible sans `sudo`,
[OpenCode 2](https://opencode.ai/docs/) avec un modèle configuré, Python 3.10+,
PyYAML, Bash et `iproute2`.

```bash
git clone git@github.com:GregoireLoens/agentic-sandbox.git
cd agentic-sandbox
./sandbox doctor
```

Si `doctor` indique que le runtime `runsc` manque, suis
[le guide de gVisor](https://gvisor.dev/docs/user_guide/install/) ou lance
`bash install-gvisor.sh` sur une machine avec systemd. Le script utilise
`sudo` pour installer gVisor et recharger Docker.

Une fois `runsc` disponible, installe l’agent sur ta machine :

```bash
./sandbox install-agent
```

Cette commande ajoute [l’agent `sandbox-init`](assistant/agent.md) et
[sa procédure d’initialisation](assistant/SKILL.md) à ta configuration
OpenCode. Les fichiers qu’elle gère sont mis à jour ; un fichier non géré
au même emplacement n’est jamais écrasé. Garde ce dépôt à son emplacement :
les projets l’utilisent pour lancer leur sandbox.

## Premier projet

Depuis un terminal **sur ta machine**, place-toi dans le dépôt de l’application :

```bash
cd ~/code/mon-app
opencode run --agent sandbox-init "Prépare la sandbox, démarre le serveur et vérifie que la page répond."
```

`sandbox-init` examine les scripts et les fichiers de verrouillage du projet,
prépare `.sandbox/sandbox.yaml` et lance les commandes de développement dans
le conteneur. Le premier démarrage construit l’image avec Node.js 24,
Corepack, Python 3, OpenCode et Chromium.

Pour un monorepo, reste à la racine et précise l’application à lancer :

```bash
opencode run --agent sandbox-init "Lance apps/web avec pnpm. Le lockfile est à la racine."
```

Les workspaces npm, pnpm et Yarn sont détectés à partir du `package.json`
racine. Le détecteur prévient aussi si `engines.node` n’est pas couvert par
Node 24, ou si le script de développement est composé (`&&`, `|`, `;`) :
dans ce cas, l’agent adapte `dev.command` plutôt que de deviner.

Pour retrouver l’URL, lance `./.sandbox/sandbox status`. Par exemple :

```text
PROJET                  SANDBOX      SERVEUR         RÉSEAU       URL
local-4b66d0…           active       prêt            restricted   http://127.0.0.1:3001
```

Ouvre l’URL affichée. Le port est choisi automatiquement entre 3000 et 3999,
donc plusieurs projets peuvent tourner en même temps.

## Au quotidien

Une fois le projet configuré, tu n’as plus besoin de relancer `sandbox-init`.
Utilise le lanceur du projet :

```bash
./.sandbox/sandbox up --dev       # Démarrer la sandbox et le serveur
./.sandbox/sandbox verify         # Vérifier l’URL locale (HTTP 200 attendu)
./.sandbox/sandbox agent          # Ouvrir OpenCode dans la sandbox
./.sandbox/sandbox run npm test   # Exécuter une commande dans le projet
./.sandbox/sandbox shell          # Ouvrir un terminal dans /workspace
./.sandbox/sandbox down           # Arrêter la sandbox
```

`verify` interroge uniquement l’URL de prévisualisation du projet et refuse
les redirections. Il ne dépend pas d’un accès `curl` général sur l’hôte.

Chaque dépôt possède son propre profil OpenCode. À la première ouverture
dans la sandbox, utilise `/connect` et `/models` si nécessaire. Les sessions
et les connexions sont conservées après `down`, dans un volume Docker associé
au chemin du dépôt.

Pour Playwright dans un sous-dossier du monorepo :

```bash
./.sandbox/sandbox init-test apps/web
./.sandbox/sandbox test --dir apps/web
```

Si plusieurs configurations Playwright existent, le lanceur demande
`PW_CONFIG_DIR=chemin` plutôt que d’en choisir une au hasard.

## Configuration

Voici un exemple de `.sandbox/sandbox.yaml` pour Vite :

```yaml
version: 2
preview:
  host_port: auto
  app_port: 5173
dev:
  command: [npm, run, dev, "--", "--host", "0.0.0.0", "--port", "5173", "--strictPort"]
```

Tu peux versionner ce fichier. Le lanceur `.sandbox/sandbox` est propre à
chaque machine et ignoré par Git. Après un clone, `sandbox-init` le recrée
en conservant la configuration existante.

Après une modification, vérifie les valeurs avec `./.sandbox/sandbox config`,
puis relance `down` et `up --dev`. Pour une bibliothèque ou un projet sans
serveur, omets le bloc `dev` et utilise simplement `./.sandbox/sandbox up`.

<details>
<summary>Prévisualiser la configuration ou initialiser un projet sans agent</summary>

Depuis le dépôt de l’application, indique le chemin de ton installation :

```bash
SB=~/code/agentic-sandbox/sandbox
"$SB" init . --dry-run  # Afficher le YAML sans écrire de fichiers
"$SB" init .            # Pour un monorepo : "$SB" init . --app apps/web
"$SB" -C . up
"$SB" -C . run npm ci   # Pour un projet avec package-lock.json
"$SB" -C . dev
```

</details>

## Ce que la sandbox isole

- **Système** : gVisor est obligatoire. Le conteneur tourne sans privilèges,
  avec une racine en lecture seule, sans socket Docker ni dossier personnel
  de l’hôte. Par défaut : 2 CPU, 4 Gio de mémoire et 512 processus.
- **Réseau** : les sorties passent par un proxy qui autorise uniquement
  les [domaines HTTPS configurés](sandbox.example.yaml). Le serveur de
  développement est publié sur `127.0.0.1`. Pour couper toutes les sorties,
  y compris vers le modèle distant, utilise `network.mode: offline`.
- **Fichiers** : le dépôt est monté en lecture-écriture sous `/workspace`.
  Les chemins sensibles usuels (`.git`, `.sandbox`, `.env`, `.npmrc`,
  `.gitconfig`, `.ssh`, `.aws`, `.config`, etc.) sont masqués s’ils existent
  au démarrage. Un nouveau fichier sensible détecté par `status` impose un
  `down` puis `up` pour appliquer le masque.
- **Agent d’initialisation** : `sandbox-init` tourne sur l’hôte, mais avec
  des permissions OpenCode restrictives : lecture des secrets refusée,
  édition limitée à `.sandbox`, commandes shell limitées au lanceur et aux
  inspections Git. Ce n’est pas une frontière OS : ne lancez pas cet agent
  sur un dépôt non fiable.

> **Important** : `down` n’annule pas les modifications de l’agent. Les
> suppressions et les écritures dans le projet sont immédiates. Garde les
> secrets hors du dépôt : le masquage ne couvre pas tous les noms de fichiers
> ni les fichiers créés après le démarrage. Les processus du projet ont les
> mêmes droits que l’agent sur son profil OpenCode.

## Dépannage

| Problème | À vérifier |
| --- | --- |
| `No module named 'yaml'` | Installe `python3-yaml` sur Debian/Ubuntu ou `python-yaml` sur Arch. |
| Agent `sandbox-init` introuvable | Relance `./sandbox install-agent` depuis le dépôt Agentic Sandbox, avec le même utilisateur qu’OpenCode. |
| Le serveur ne répond pas | Consulte `./.sandbox/sandbox logs dev`. Vérifie qu’il écoute sur `0.0.0.0` au port `preview.app_port`. |
| `verify` renvoie 404/500 | L’application démarre mais `/` répond une erreur : vérifier la route d’accueil ou adapter `preview.app_port`. |
| `status` signale des fichiers sensibles modifiés | Un nouveau `.env` ou équivalent est apparu : `down` puis `up --dev` pour le masquer. |
| Le YAML est invalide | `down`, `status` et `logs` restent disponibles. Corrige `.sandbox/sandbox.yaml`, puis relance. |
| npm ou le modèle ne répond pas | Consulte `./.sandbox/sandbox logs relay`. Si tu modifies `network.allow_https`, la liste remplace les valeurs par défaut. |
| Doute sur l’environnement | `./.sandbox/sandbox check` vérifie le runtime, le réseau et Chromium. |
| Version installée | `./sandbox --version` (ou `./.sandbox/sandbox --version`). |

## Aller plus loin

- [Guide du template, Playwright et projets nommés](GUIDE-TEMPLATE.md)
- [Configuration par défaut](sandbox.example.yaml)
- [Test d’intégration sur un monorepo Vite + pnpm](tests/local.py) — `python3 tests/local.py`
- [Spécification 1.0.1 — sécurité et robustesse](SPEC-1.0.1.md)
- [Spécification 1.0.2 — compatibilité et validation](SPEC-1.0.2.md)
