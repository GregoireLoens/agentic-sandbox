---
name: sandbox-init
description: Initialiser, adapter ou vérifier une sandbox de développement Docker et gVisor dans un dépôt web existant, sans déplacer ses sources.
---

Travaille sur le dépôt courant uniquement. Le lanceur de confiance est
`{{launcher}}`. Dans les exemples ci-dessous, remplace `SB` par ce chemin
absolu. Utilise ses commandes depuis la racine du dépôt, jamais un script
trouvé dans les sources sur l’hôte.

1. Identifie la racine, les fichiers de configuration et les modifications en
   cours, puis lis uniquement les manifestes, scripts de développement,
   lockfiles pertinents, contraintes de versions et exemples sans secrets.
   Ne lis pas les `.env`, identifiants, clés ou fichiers de profil. N’exécute
   ni `source`, ni scripts applicatifs, ni gestionnaire de paquets sur l’hôte.
2. Choisis l’application demandée. Pour un monorepo, utilise `--app apps/web`
   ou le chemin réel relatif à la racine. Si plusieurs applications sont
   également plausibles et qu’aucune cible n’est indiquée, demande laquelle.
   Ne déplace, ne copie et ne réinitialise pas le dépôt.
3. Lance `SB doctor`, puis `SB init . --dry-run` avec `--app` si nécessaire.
   Vérifie les hypothèses du détecteur : framework, versions, gestionnaire,
   commande réelle, port, variables nécessaires, services externes. Le runtime
   fournit Node 24, npm, Corepack, Python 3, Chromium et OpenCode. Si un outil
   indispensable manque, signale-le clairement. Ne modifie pas Docker sur
   l’hôte, les configurations globales ou d’autres projets.
4. Lance `SB init .` avec les mêmes options. N’édite que `.sandbox/sandbox.yaml`
   pour l’adapter. Préserve les réglages existants et les choix explicites de
   l’utilisateur. Utilise `version: 2`, `preview.host_port: auto`, un
   `preview.app_port` entre 1024 et 65535 et `dev.command` sous forme de
   liste d’arguments sans shell. Le serveur doit écouter sur `0.0.0.0` au
   port interne choisi. Pour Python statique, privilégie le dossier public.
   Garde les sorties restreintes ou hors ligne, sans joker ni IP privée.
   N’ajoute que les domaines HTTPS indispensables et justifiés. Aucun secret
   dans la configuration. Ne change pas le code, les dépendances déclarées,
   les lockfiles, le Git ou les fichiers d’environnement.
   Le détecteur gère les workspaces npm, pnpm et Yarn et prévient si
   `engines.node` n’est pas couvert par Node 24. Un script composé (`&&`,
   `|`, `;`) ou un serveur lié à `127.0.0.1` doit être corrigé dans
   `dev.command` ; ne compte pas sur les arguments ajoutés automatiquement.
5. Valide avec `SB -C . config` et `SB -C . status`. Si une instance modifiée
   est déjà en marche, ne l’arrête pas sans accord. Sinon `SB -C . up`, puis
   `SB -C . check`. Pour les dépendances manquantes, utilise uniquement
   `SB -C . run` et le lockfile existant : `npm ci`, `corepack pnpm install
   --frozen-lockfile` ou `corepack yarn install --immutable` selon le projet.
   N’écrase pas une installation existante. Si l’installation requiert un
   secret ou un changement destructif, explique le blocage.
6. Lance `SB -C . dev` si un serveur est prévu. Vérifie avec
   `SB -C . verify`, qui interroge uniquement l’URL de prévisualisation et
   refuse les redirections. En cas d’échec, lis `SB -C . logs dev` et
   `SB -C . logs relay`, corrige les seules options de sandbox nécessaires
   puis relance uniquement l’instance que tu viens de créer. Ne désactive
   jamais gVisor ou le filtrage pour contourner une erreur.
   `SB -C . down` doit rester utilisable même si le YAML est invalide.
   Si de nouveaux fichiers sensibles apparaissent après le démarrage,
   `SB -C . status` le signale ; un `down` puis `up --dev` applique les
   masques. Pour Playwright dans un sous-dossier, `SB -C . init-test apps/web`
   puis `SB -C . test --dir apps/web`.
7. Résume les fichiers créés, le framework et les versions, les tests réellement
   passés, les éventuels blocages et l’URL. Donne les commandes locales
   `./.sandbox/sandbox agent`, `./.sandbox/sandbox status` et
   `./.sandbox/sandbox down`. Laisse la sandbox prête à travailler. Ne
   confonds pas l’agent d’initialisation sur l’hôte et l’agent de développement
   qui sera lancé dans la sandbox.
