# Sandbox 1.0.1 — sécurité et robustesse

**Statut : spécifiée, non implémentée.** Base : tag `v1.0.0` (`f18b33e`).
Cette version corrige les défauts confirmés lors de la revue du 13 décembre
2026. Elle n’ajoute aucune fonctionnalité d’orchestration.

Objectif : garantir qu’une sandbox peut toujours être arrêtée, qu’un fichier
sensible ne peut pas être exposé par une configuration invalide, qu’une
personnalisation utilisateur n’est jamais écrasée et qu’un démarrage
interrompu peut être repris.

## 1. Arrêt garanti

### Constat

`Project.__init__` exige la présence de `.sandbox/sandbox.yaml`
([control.py](control.py#L62)) et scanne les fichiers sensibles
([control.py](control.py#L91)) avant toute action. Conséquences reproduites
par simulation :

| État du dépôt | `down` |
|---|---|
| YAML valide | fonctionne |
| YAML syntaxiquement invalide | fonctionne depuis 1.0.0 |
| YAML supprimé | échoue avant l’arrêt |
| `.env` remplacé par un lien symbolique | échoue avant l’arrêt |

### Exigences

- **R1.1** — L’identité Docker d’une sandbox locale est calculée à partir du
  chemin réel du dépôt, sans lire `sandbox.yaml` ni parcourir les fichiers
  sensibles.
- **R1.2** — `down` arrête le serveur de développement et OpenCode, puis
  supprime le conteneur, le relais et les réseaux du projet lorsque le YAML
  est absent, illisible ou incohérent. Le volume OpenCode est conservé.
- **R1.3** — Avant toute suppression, les labels `webagent.owner` et
  `webagent.project` sont vérifiés. Une ressource non possédée n’est jamais
  supprimée.
- **R1.4** — Un second `down` est idempotent : code de sortie `0`, aucun
  message d’erreur.
- **R1.5** — `status` et `logs` restent disponibles en mode dégradé. `config`
  continue de signaler l’erreur de configuration.
- **R1.6** — Si le dépôt lui-même n’existe plus, `down` échoue avec un message
  explicite, sans supprimer de ressource.

### Critères d’acceptation

1. Sandbox active, puis suppression de `.sandbox/sandbox.yaml` : `down`
   réussit, `docker ps` ne montre plus le conteneur ni le relais, le volume
   est présent.
2. Sandbox active, puis `.env` remplacé par un lien symbolique : `down`
   réussit dans les mêmes conditions.
3. Ressource portant un label étranger : `down` refuse de la supprimer et
   laisse le conteneur intact.
4. Deux `down` consécutifs : le second retourne `0`.
5. `status` et `logs` fonctionnent avec un YAML absent ; `config` retourne une
   erreur.

### Piste d’implémentation

Séparer l’identité et le cycle de vie d’un projet de sa configuration :
calculer `name`, `gateway`, `internal`, `external`, `volume` et `lock_id`
avant `load_config`, puis ne charger la configuration que pour `up`, `dev`,
`check` et `run`. Le mode `lax` actuel ne suffit pas, car il intervient après
les validations de chemin et de masques.

## 2. Contrôle des masques non contournable

### Constat

Dans [engine.py](engine.py#L280), une configuration invalide affiche un
avertissement puis saute la comparaison d’empreinte. Simulation reproduite :

| Configuration | Nouveau fichier sensible | `agent` |
|---|---|---|
| YAML valide | oui | refusé |
| YAML invalide | oui | **autorisé** |

Le mode de récupération permet donc de contourner la vérification qui protège
les secrets.

### Exigences

- **R2.1** — En cas de configuration invalide, `agent`, `run`, `shell`,
  `test` et `init-test` refusent de s’exécuter avec un message demandant de
  corriger `.sandbox/sandbox.yaml`.
- **R2.2** — Restent autorisés en mode dégradé : `status`, `logs`, `down`,
  `reset` et `verify` (lecture seule).
- **R2.3** — L’empreinte des masques est calculée même si la configuration est
  invalide. Un nouveau fichier sensible est donc détecté indépendamment du
  YAML.
- **R2.4** — Le conteneur porte un label dédié à l’empreinte des masques
  (`webagent.masks`), distinct de l’empreinte de configuration, afin que
  `status` puisse comparer les deux même lorsque le YAML est cassé.
- **R2.5** — Après correction du YAML, `status` indique toujours `down puis
  up` si les masques ont changé.

### Critères d’acceptation

1. YAML invalide + nouveau `.env` : `agent` et `run` retournent un code non nul
   sans exécuter `docker exec`.
2. Dans le même état, `down` réussit et `status` affiche l’erreur de
   configuration ainsi que le changement de masques.
3. YAML valide + nouveau `.env` : comportement actuel conservé (refus).
4. Après correction du YAML, un `down` puis `up` applique le masque et
   `status` revient à « Configuration à jour ».

## 3. Permissions de l’agent hôte

### Constat

Le profil installé correspond au modèle, mais plusieurs fichiers sensibles
restent autorisés en lecture. Dernière règle applicable pour le modèle actuel :

| Fichier | Effet |
|---|---|
| `.env` | refusé |
| `.npmrc` | autorisé |
| `.netrc` | autorisé |
| `.git-credentials` | autorisé |
| `.pypirc` | autorisé |

L’agent peut également modifier tout `.sandbox/*` et appeler le lanceur avec
n’importe quel chemin `-C`.

### Exigences

- **R3.1** — Refuser la lecture de : `.npmrc`, `.yarnrc`, `.yarnrc.yml`,
  `.netrc`, `.pypirc`, `.authinfo`, `.pgpass`, `.my.cnf`, `.gitconfig`,
  `.git-credentials`, `.docker/config.json`, `.kube/*`, `.aws/*`, `.ssh/*`,
  `.gnupg/*`, `.config/gh/*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`.
- **R3.2** — Autoriser uniquement les exemples : `.env.example`,
  `.env.sample`, `.env.template`, `.env.dist`.
- **R3.3** — L’édition est limitée à `.sandbox/sandbox.yaml`. Toute autre
  édition, y compris `.sandbox/sandbox`, est refusée.
- **R3.4** — Le shell est limité à `SB doctor`, `SB init …`, `SB -C . …` et
  aux inspections Git en lecture (`status`, `diff`, `log`). Un appel
  `SB -C /autre/chemin …` est refusé.
- **R3.5** — Le test des permissions utilise la même sémantique de motifs
  qu’OpenCode (dernière règle applicable) et échoue si un fichier sensible
  obtient `allow`.
- **R3.6** — La documentation rappelle que ces permissions ne constituent pas
  une frontière OS.

### Critères d’acceptation

1. Table de fixtures : chaque chemin sensible obtient `deny` ; chaque exemple
   obtient `allow`.
2. `edit README.md` refusé ; `edit .sandbox/sandbox.yaml` autorisé.
3. `SB -C . up` autorisé ; `SB -C /tmp/autre down` refusé.
4. `SB init .` et `SB doctor` autorisés.
5. Le profil chargé par OpenCode contient les nouvelles règles.

### Piste d’implémentation

Ajouter les règles `read` manquantes dans [assistant/agent.md](assistant/agent.md),
remplacer `resource: ".sandbox/*"` par `.sandbox/sandbox.yaml`, et remplacer
`{{launcher}} *` par des motifs exacts. Ajouter un test qui extrait le
frontmatter YAML et applique `fnmatchcase` dans l’ordre.

## 4. Installation sans écrasement

### Constat

[install_agent](bootstrap.py#L299) considère un fichier comme géré s’il
contient le marqueur **ou** les mots-clés `sandbox-init` et `Docker + gVisor`.
Un fichier personnalisé sans marqueur mais contenant ces mots est donc
remplacé. Simulation reproduite sur l’agent et la compétence.

### Exigences

- **R4.1** — Seul le marqueur `<!-- managed-by: agentic-sandbox -->` identifie
  un fichier géré.
- **R4.2** — Un fichier existant sans marqueur n’est jamais modifié :
  message explicite, code non nul, proposition d’utiliser `--adopt`.
- **R4.3** — `install-agent --adopt` crée une sauvegarde horodatée
  (`<fichier>.bak-AAAAMMJJ-HHMMSS`, mode `0600`) avant d’écrire.
- **R4.4** — Les liens symboliques sont refusés, y compris sur les parents
  immédiats.
- **R4.5** — Une installation répétée reste idempotente.
- **R4.6** — Les fichiers écrits ont le mode `0644` et les dossiers parents
  sont créés sans permission excessive.

### Critères d’acceptation

1. Fichier personnalisé sans marqueur : contenu inchangé, code non nul.
2. Fichier géré avec ancien contenu : remplacé par la version courante.
3. `--adopt` : sauvegarde présente avec l’ancien contenu, nouveau fichier avec
   marqueur.
4. Lien symbolique : refus, cible inchangée.
5. Double installation : même contenu, aucune sauvegarde supplémentaire.

## 5. Reprise après interruption

### Constat

- Un conteneur existant mais arrêté fait échouer `up` dans `check()` au lieu
  d’être recréé.
- Un marqueur `.sandbox-state/*.starting` résiduel maintient `status` sur
  « démarrage » alors qu’aucun conteneur n’existe.
- Un démarrage interrompu peut laisser un relais ou un réseau sans conteneur.

### Exigences

- **R5.1** — `up` sur un conteneur possédé mais arrêté supprime le conteneur,
  le relais et les réseaux, conserve le volume, puis recrée l’ensemble.
- **R5.2** — `up` sur un conteneur actif dont la configuration a changé
  conserve le comportement actuel : refus avec demande de `down`.
- **R5.3** — Un état partiel (relais absent, réseau manquant) est nettoyé puis
  reconstruit.
- **R5.4** — Un marqueur de transition sans conteneur ni relais est ignoré et
  supprimé ; `status` affiche `arrêtée`. Avec un conteneur, il affiche
  `démarrage`.
- **R5.5** — `down` supprime le marqueur de transition.
- **R5.6** — Aucune ressource non possédée n’est supprimée.

### Critères d’acceptation

1. `docker stop` sur une sandbox active, puis `up` : sandbox active, volume
   conservé, même port si libre.
2. Processus interrompu pendant `up` (réseaux et relais laissés) : le `up`
   suivant réussit.
3. Marqueur `.starting` seul : `status` affiche `arrêtée`, `up` réussit.
4. Relais portant un label étranger : `up` refuse de le supprimer.
5. `down` puis `status` : aucun marqueur résiduel.

## 6. Recette de sortie

- Ajouter `tests/robustness.py` (ou étendre `tests/local.py`) avec les cas
  des sections 1, 2, 4 et 5.
- Conserver `tests/integration.sh` et `tests/projects.py` sans régression.
- Mettre à jour `README.md`, `CHANGELOG.md` et `SPEC.md`.
- Publier `v1.0.1` uniquement lorsque tous les critères ci-dessus sont
  automatisés et passent sur une image `runsc`.

## 7. Fichiers concernés

`control.py`, `engine.py`, `sandbox`, `bootstrap.py`, `assistant/agent.md`,
`assistant/SKILL.md`, `tests/local.py`, `tests/robustness.py`, `README.md`,
`CHANGELOG.md`.
