# Journal des versions

## 1.0.0 — 13 décembre 2026

Consolidation de fiabilité après la revue critique. Aucune nouvelle brique
d’orchestration : les parcours existants sont sécurisés et testés.

### Corrigé

- **Arrêt OpenCode** : la détection du service est corrigée ; l’arrêt est
  progressif (service, SIGTERM, SIGKILL) et attend la fin du processus.
- **Diagnostic avec configuration invalide** : `down`, `status`, `logs`,
  `shell`, `run`, `test` et `reset` restent utilisables. `config` continue
  de signaler l’erreur.
- **Reprise après échec** : un relais ou des réseaux orphelins d’une
  tentative interrompue sont nettoyés avant un nouveau démarrage.
- **Image obsolète** : l’image porte une empreinte du Dockerfile et de
  `runtime/` ; une modification force la reconstruction. `status` signale
  aussi une image plus récente que le conteneur.

### Renforcé

- Masquage des secrets élargi (`.gitconfig`, `.config`, `.ssh`, `.aws`,
  `.gnupg`, `.kube`, `.docker`, `.yarnrc`, etc.).
- Les nouveaux fichiers sensibles apparus après le démarrage modifient
  l’empreinte de configuration ; `status` demande un `down`/`up`.
- Permissions de l’agent `sandbox-init` : lecture des secrets refusée,
  édition limitée à `.sandbox`, shell limité au lanceur et aux inspections
  Git, pas de répertoire externe ni de web.
- Installation de l’agent mise à jour sans écraser un fichier utilisateur
  différent (marqueur de gestion).

### Initialisation

- Détection des scripts `cross-env`, `npx` et `node_modules/.bin`.
- Remplacement explicite de `--host 127.0.0.1` par `0.0.0.0`.
- Avertissement sur les scripts composés, les gestionnaires Yarn sans
  `packageManager` et `engines.node` incompatible avec Node 24.
- Commandes de workspace npm, pnpm et Yarn pour les monorepos.
- Playwright : découverte de configuration vers le haut et dans les
  sous-dossiers, `init-test [DOSSIER]`, `test --dir DOSSIER`, message clair
  en cas de configurations multiples.
- Nouvelle commande `verify` : requête HTTP vers l’URL de prévisualisation,
  sans redirection ni accès réseau arbitraire.

### Validation

- `bash tests/integration.sh`
- `python3 tests/local.py`
- `python3 tests/projects.py`
- Parcours réel de l’agent `sandbox-init` sur un dépôt statique : `HTTP 200`
  vérifié, sources inchangées, commandes hors lanceur refusées.
- Clone GitHub réel (`git clone --depth 1`) : installation de l’agent,
  initialisation, `up --dev`, `verify` → `HTTP 200`, arrêt et suppression
  du volume de test.

## Suites planifiées

Les points restants de la revue sont spécifiés, sans être encore implémentés :

- [1.0.1 — sécurité et robustesse](SPEC-1.0.1.md) : arrêt garanti avec
  configuration absente ou illisible, masques non contournables, permissions
  de l’agent, installation sans écrasement, reprise après interruption.
- [1.0.2 — compatibilité et validation](SPEC-1.0.2.md) : version Node exacte,
  commandes de développement sans doublons, workspaces npm/pnpm/Yarn,
  cohérence CLI et documentation, hygiène Docker, matrice Next.js/Astro.
