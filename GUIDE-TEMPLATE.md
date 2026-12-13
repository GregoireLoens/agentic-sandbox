# Guide du template et des projets nommés

Pour préparer directement un dépôt existant avec `sandbox-init`, suivre
le [guide d’installation avec l’agent](README.md).

[Contrat v1](SPEC.md) · [Multi-projets v2](SPEC-MULTI-PROJETS.md) · [Configuration par défaut](sandbox.example.yaml)

Les commandes ci-dessous s’utilisent depuis le template. `./sandbox` pilote Docker depuis l’hôte.
Node.js 24, npm, Git, ripgrep, Python, les outils de compilation et OpenCode 2
tournent dans le conteneur. Pas besoin de Compose.

## Préparer l’hôte

Version : `./sandbox --version`.

Linux x86_64 ou ARM64, noyau ≥ 5.6, Bash, Python 3.10+, PyYAML, `iproute2`,
Docker Engine récent avec réseau `isolated` et multi-réseau (testé sous
29.10.1), accessible sans `sudo` et sans remappage des UID. Installer PyYAML
avec `sudo pacman -S python-yaml` sur Arch ou `sudo apt install python3-yaml`
sur Debian. Pour les sorties autorisées, `/etc/resolv.conf` doit indiquer
un serveur DNS accessible au relais, pas seulement un stub sur `127.0.0.53`.

```bash
./sandbox doctor
```

Si `runsc` manque, suivre [l’installation officielle](https://gvisor.dev/docs/user_guide/install/)
ou, sur une machine avec systemd, curl, tar et bzip2 :

```bash
bash install-gvisor.sh
./sandbox doctor
```

Le script vérifie la somme SHA-512 de la dernière archive, installe gVisor
dans `/usr/local/bin` avec `sudo`, enregistre `runsc` dans la configuration
Docker, recharge le service et lance `hello-world` sous gVisor.

## Multi-projets

Le projet historique s’appelle `default`. Il conserve son dossier `workspace/`,
son volume et sa configuration. Sans cible, `up` et `down` ne concernent que
`default`. Les projets nommés ne partagent que l’image de base.

```bash
./sandbox create boutique
./sandbox create blog
./sandbox list
```

Placer chaque application dans `projects/NOM/workspace/`. Pour deux projets
Vite, compléter les fichiers `projects/NOM/sandbox.yaml` avant le démarrage :

```yaml
version: 2
preview:
  host_port: auto
  app_port: 3000
dev:
  command: [npm, run, dev, "--", "--host", "0.0.0.0", "--port", "3000", "--strictPort"]
  ready_timeout_seconds: 30
```

```bash
./sandbox up boutique blog
./sandbox -p boutique run npm ci   # si package-lock.json est présent
./sandbox -p blog run npm ci
./sandbox dev boutique blog
./sandbox list
./sandbox -p boutique agent        # dans un premier terminal
./sandbox -p blog agent            # dans un autre
```

`up` ne démarre aucun script applicatif. `dev` exécute la commande configurée
dans la sandbox en arrière-plan, sans shell hôte. Aux lancements suivants,
`./sandbox up --dev boutique blog` suffit. `dev` est facultatif : pour un
projet sans serveur déclaré, utiliser `up` puis `agent`, `shell` ou `run`.

```bash
./sandbox -p boutique status
./sandbox -p boutique logs dev
./sandbox -p boutique logs relay
./sandbox -p boutique test
./sandbox list --json
./sandbox down boutique            # blog reste actif
./sandbox down boutique blog
```

Les ports automatiques (3000–3999) sont sélectionnés sur la boucle locale.
Chaque projet essaie de reprendre son dernier port libre. `list` indique les
URL réelles et, entre parenthèses, les anciens ports des projets arrêtés.
Un port fixe occupé fait échouer la cible concernée. Le bilan du lot précise
les erreurs ; un code non nul indique au moins un échec. En cas d’échec de
`dev`, la sandbox reste disponible pour consulter les journaux et corriger
l’application. Après changement du YAML, relancer la cible avec `down` puis `up`.

Le lanceur accepte des noms de 1 à 40 caractères, commençant par une lettre
minuscule, suivie de minuscules, chiffres ou tirets. Les dossiers `projects/`
et `.sandbox-state/` ne sont pas inclus dans le build ni suivis par Git.
Conserver les sources de chaque projet dans leur propre dépôt. Toutes les
limites de ressources s’appliquent séparément à chaque sandbox.

## Mise à jour depuis la version sans volume

Si `./sandbox status` affiche « ancienne instance », quitter OpenCode et
les autres processus qui écrivent dans son profil. **Avant tout arrêt** :

```bash
./sandbox migrate opencode   # arrête le service, copie et vérifie SQLite
./sandbox down               # uniquement après succès
./sandbox build
./sandbox up
```

Le lanceur refuse d’écraser un profil existant. Une ancienne instance déjà
supprimée ne contient plus de données temporaires récupérables.

## Configuration et réseau

Sans `sandbox.yaml`, les valeurs de `sandbox.example.yaml` s’appliquent.
Les projets nommés utilisent par défaut la version 2 et `host_port: auto`,
sans hériter du fichier local de `default`. Le fichier v1 reste accepté.
Créer un fichier partiel à côté du lanceur, hors du dossier de l’agent :

```yaml
preview:
  host_port: 3100
network:
  mode: restricted
  allow_https: [registry.npmjs.org, opencode.ai, models.opencode.ai, models.dev]
```

`./sandbox config` valide et affiche la configuration sans utiliser Docker.
`./sandbox status` signale les changements. Appliquer par `./sandbox down`
puis `./sandbox up`. Une liste remplace entièrement les valeurs par défaut.
`PORT` est prioritaire sur `preview.host_port` : si utilisé, l’exporter dans
chaque terminal et le désactiver avec `unset PORT` avant toute commande
multi-cible. Voir [SPEC.md](SPEC.md) pour les champs et limites.

Le projet n’a ni route externe ni DNS public direct. Un relais séparé
accepte uniquement des tunnels HTTPS `CONNECT` vers les noms autorisés
sur le port 443. Il refuse les adresses privées et non publiques. Le réseau
ne laisse pas passer Git SSH. Utiliser `./sandbox logs` pour voir les refus
et renseigner les domaines du fournisseur IA ou des dépendances nécessaires.
Les outils ignorant les variables proxy ne peuvent pas sortir directement.
`network.mode: offline` ou `allow_https: []` coupe le proxy, même pour l’IA.
Le relais de prévisualisation reste actif. La construction de l’image utilise
le réseau de Docker, indépendamment de cette politique d’exécution.

## Démarrer avec Vite

```bash
./sandbox up                    # construit l’image au premier lancement
./sandbox run npm create vite@latest . -- --template vanilla --no-interactive
./sandbox run npm install
./sandbox run npm run dev -- --host 0.0.0.0 --port 3000
```

Ouvrir http://127.0.0.1:3000. Laisser ce terminal ouvert et lancer les
missions depuis un deuxième terminal. Si le port est occupé, modifier
`preview.host_port` et ouvrir le port correspondant côté hôte.

Pour un projet existant, placer une copie de travail sans secrets dans
`workspace/` avant `up`, puis utiliser `./sandbox run npm ci` si le projet
a un `package-lock.json`. Pour Next.js : `./sandbox run npm run dev -- -H 0.0.0.0 -p 3000`.

## Travailler avec OpenCode

```bash
./sandbox agent
```

Dans l’interface, utiliser `/connect` pour connecter un fournisseur puis
`/models` pour choisir le modèle. L’agent travaille dans `/workspace`.
Pour une mission ponctuelle depuis un autre terminal :

```bash
./sandbox agent "Ajoute un thème sombre accessible et vérifie avec npm run build."
```

Avec des arguments, `agent` les transmet à `opencode run`.
Les sessions, préférences et connexions sont conservées dans un volume
Docker privé par UID et chemin réel du template. `./sandbox status` affiche
son nom. Déplacer le dossier change ce nom. `opencode.storage: ephemeral`
utilise un profil temporaire distinct jusqu’au prochain arrêt. Le retour à
`project` retrouve le volume initial. `./sandbox reset opencode` supprime
uniquement ce volume, à l’arrêt et après confirmation de son nom.
Utiliser un compte dédié : les scripts lancés dans le projet s’exécutent
avec les mêmes droits qu’OpenCode.

```bash
./sandbox check       # vérifie le runtime déclaré, les droits et les outils
./sandbox verify      # HTTP vers l’URL de prévisualisation
./sandbox shell       # Bash interactif
./sandbox run npm run build
./sandbox down        # arrête aussi OpenCode, conserve workspace/ et le profil
./sandbox build       # reconstruit l’image (empreinte des sources vérifiée)
```

## Playwright

Chromium headless est installé à la construction. Avec le serveur de dev
en marche, depuis un deuxième terminal, en mode `restricted` :

```bash
./sandbox run npm i -D -E @playwright/test@1.66.0
./sandbox init-test     # crée playwright.config.cjs et complète .gitignore
./sandbox init-test apps/web   # dans un sous-dossier
./sandbox test          # après ajout d’au moins un fichier .spec.js
./sandbox test --dir apps/web
./sandbox test -g 'accueil'
```

Exemple `workspace/accueil.spec.js` (projet ES modules) :

```js
import { test, expect } from '@playwright/test';
test('accueil', async ({page}) => {
  await page.goto('/');
  await expect(page.locator('body')).toBeVisible();
});
```

Avec une configuration existante, reprendre le bloc `use` de
[runtime/playwright.config.cjs](runtime/playwright.config.cjs) pour `baseURL`
et `proxy`. `test` utilise le runner du projet, impose la version livrée,
le nombre de workers, le rapport HTML et les traces sur échec. Le lanceur
importe la configuration existante dans un fichier voisin temporaire et
force `screenshot: 'only-on-failure'` au niveau global et dans chaque
projet Playwright, même si les captures étaient désactivées. Le fichier
original reste intact. Une capture nécessite une page ouverte ; une erreur
de chargement de configuration ne produit pas d’image.
Ignorer `test-results/` et `playwright-report/` dans Git :
ils peuvent contenir des données privées. Les tests locaux fonctionnent en
mode hors ligne une fois les dépendances installées. `./sandbox check` fait
un test autonome de Chromium, même sans projet. `playwright.enabled: false`
désactive cette vérification et les commandes de test.

## Périmètre d’isolation

- Démarrage obligatoire avec `runsc`, UID/GID de l’utilisateur, aucune
  capability Linux, privilèges supplémentaires interdits, racine en lecture seule.
- Seul `workspace/` est monté depuis le projet, en lecture-écriture.
  Les modifications et suppressions sont immédiates et persistantes, y compris
  dans `.git` et `node_modules`. Garder l’original à part, relire les changements
  et exécuter les scripts du projet dans la sandbox. Aucun quota disque sur ce dossier.
- Aucun socket Docker, trousseau SSH ou dossier personnel de l’hôte monté.
  Le HOME et `/tmp` sont temporaires. Limites : 2 CPU, 4 Gio de mémoire, 512 PID.
- Seul le port de prévisualisation est publié sur la boucle locale. Le proxy
  ne déchiffre pas TLS : un domaine autorisé peut recevoir des données.
  Les restrictions de la sandbox ne s’appliquent pas au navigateur de l’hôte.

## Recette

`bash tests/integration.sh` construit une copie temporaire (port 39148),
teste la migration, les refus réseau, la persistance et les artefacts
Playwright. Un échec de page est provoqué volontairement. Le script retire
ses propres conteneurs, réseaux, volume et fichiers à la fin.

Après `./sandbox build`, `python3 tests/projects.py` (Node 24+ sur l’hôte)
lance deux projets nommés sur une installation temporaire. Le test vérifie
le ciblage, les ports, la concurrence, les erreurs, Vite et le HMR, les refus entre
projets, la persistance d’une clé factice sur un serveur local hors ligne
et les captures avec des configurations existantes.
Il n’importe aucun identifiant de l’hôte ni de la sandbox active.

Pour tester le rechargement à chaud sur une instance de test avec les ports
par défaut, lancer dans un terminal :

```bash
./sandbox run sh -ec 'mkdir /run/opencode/vite-test
cd /run/opencode/vite-test
npm i vite@7
echo "<p>avant</p>" >index.html
exec node_modules/.bin/vite --host 0.0.0.0 --port 3000 --strictPort'
```

Puis `node tests/hmr.mjs` sur l’hôte (Node 24+) ; le test modifie ce fichier
temporaire et attend un événement WebSocket `full-reload` ou `update`.
Arrêter Vite avec Ctrl+C.
