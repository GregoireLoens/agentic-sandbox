"""Initialisation locale : lecture des manifestes, sans exécuter le code du dépôt."""
import json
import os
from pathlib import Path
import re
import shlex
import sys

import yaml

from engine import require, root
from settings import load_config


def repository(path):
    repo = Path(path).resolve(strict=True)
    require(repo.is_dir() and repo not in (Path.home(), Path("/")) and
            not root.is_relative_to(repo), "Choisir un dépôt applicatif distinct du template")
    require(not (repo / ".sandbox").is_symlink(), "Lien symbolique .sandbox interdit")
    require("," not in str(repo), "Virgule interdite dans le chemin du dépôt")
    return repo


def masks(repo, state):
    """Masquer les fichiers locaux courants déjà présents au démarrage."""
    repository(repo)
    empty = state / "empty"
    if not empty.exists():
        try:
            empty.touch(mode=0o444, exist_ok=False)
        except FileExistsError:
            pass
    require(not empty.is_symlink() and empty.is_file() and empty.stat().st_size == 0,
            "Fichier de masquage invalide")
    mounts = []
    for base, directories, files in os.walk(repo):
        for item in list(directories) + files:
            path = Path(base) / item
            if item in ("node_modules", ".venv", "vendor") and item in directories:
                directories.remove(item)
                continue
            hidden = item in (".git", ".sandbox", ".ssh", ".npmrc", ".netrc", ".env",
                              ".pypirc", ".git-credentials", ".docker", ".aws")
            hidden |= item.startswith(".env.") and item not in (".env.example", ".env.sample")
            if not hidden:
                continue
            require(not path.is_symlink(), f"Fichier sensible sous forme de lien : {path}")
            target = "/workspace/" + str(path.relative_to(repo))
            require(not any(c in target for c in ",:\n"), "Chemin sensible non montable")
            if item in directories:
                directories.remove(item)
                mounts.extend(["--tmpfs", target + ":ro,nosuid,nodev,noexec,size=4k"])
            else:
                require(path.is_file(), f"Fichier spécial non pris en charge : {path}")
                mounts.extend(["--mount", f"type=bind,src={empty},dst={target},readonly"])
    return mounts


def manifest(directory):
    path = directory / "package.json"
    if not path.exists():
        return {}
    require(not path.is_symlink() and path.is_file(), "package.json invalide")
    data = json.loads(path.read_text())
    require(isinstance(data, dict), "package.json : objet attendu")
    return data


def detect(repo, app):
    application = (repo / app).resolve(strict=True)
    require(application.is_dir() and application.is_relative_to(repo), "--app doit rester dans le dépôt")
    config = {"version": 2, "preview": {"host_port": "auto"}}
    pkg, top = manifest(application), manifest(repo)
    scripts = pkg.get("scripts", {})
    require(isinstance(scripts, dict), "package.json : scripts invalides")
    script = next((s for s in ("dev", "start", "serve") if s in scripts), None)
    if script:
        lockfiles = {"pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn", "package-lock.json": "npm",
                     "bun.lockb": "bun", "bun.lock": "bun"}
        managers = {manager for file, manager in lockfiles.items()
                    if (application / file).is_file() or (repo / file).is_file()}
        declared = pkg.get("packageManager") or top.get("packageManager")
        if declared:
            manager = str(declared).split("@", 1)[0]
        else:
            require(len(managers) <= 1, "Plusieurs gestionnaires : vérifier packageManager")
            manager = next(iter(managers), "npm")
        require(manager in ("npm", "pnpm", "yarn"),
                f"Gestionnaire {manager} non fourni par l’image : adapter le runtime")
        command = ["npm"] if manager == "npm" else ["corepack", manager]
        if application != repo:
            command.extend([{"npm": "--prefix", "pnpm": "--dir", "yarn": "--cwd"}[manager],
                            "./" + str(application.relative_to(repo))])
        command.extend(["run", script])
        text = scripts[script]
        require(isinstance(text, str), f"Script {script} invalide")
        framework = re.search(r"^(?:npx\s+)?(vite|next|astro|nuxt|ng)(?:\s|$)", text)
        ports = {"vite": 5173, "next": 3000, "astro": 4321, "nuxt": 3000, "ng": 4200}
        port = ports.get(framework[1] if framework else "", 3000)
        explicit = re.search(r"(?:^|\s)(?:--port|-p)(?:=|\s+)(\d+)(?:\s|$)", text)
        if explicit:
            port = int(explicit[1])
        extra = []
        if framework:
            if not re.search(r"(?:^|\s)(?:--host(?:name)?|-H)(?:=|\s|$)", text):
                extra += ["--hostname" if framework[1] == "next" else "--host", "0.0.0.0"]
            if not explicit:
                extra += ["--port", str(port)]
            if framework[1] == "vite" and "--strictPort" not in text:
                extra.append("--strictPort")
        if extra and manager == "npm":
            command.append("--")
        command.extend(extra)
        if manager == "yarn":
            allowed = load_config(repo / ".sandbox")["network"]["allow_https"]
            config["network"] = {"allow_https": [*allowed, "registry.yarnpkg.com"]}
        print(f"Script {script} : {manager}. Vérifier la commande et le port.", file=sys.stderr)
    elif (application / "index.html").is_file() and not pkg:
        port = 8000
        command = ["python3", "-m", "http.server", str(port), "--bind", "0.0.0.0",
                   "--directory", str(application.relative_to(repo))]
    else:
        print("Aucun serveur détecté. Définir dev.command après inspection du projet.", file=sys.stderr)
        return config
    require(1024 <= port <= 65535, "Port applicatif incompatible : utiliser un port non privilégié")
    config["preview"]["app_port"] = port
    config["dev"] = {"command": command, "ready_timeout_seconds": 30}
    return config


def initialize(path, app=".", dry_run=False):
    repo = repository(path)
    directory = repo / ".sandbox"
    config = directory / "sandbox.yaml"
    launcher = directory / "sandbox"
    require(not launcher.is_symlink() and not config.is_symlink(), "Lien symbolique dans .sandbox")
    if config.exists():
        load_config(directory, use_port=False)
        print("Configuration existante conservée.", file=sys.stderr)
        contents = config.read_text()
    else:
        contents = yaml.safe_dump(detect(repo, app), sort_keys=False)
    if dry_run:
        print(contents, end="")
        return
    script = ('#!/bin/sh\nset -eu\n'
              'repo=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)\n'
              f'exec {shlex.quote(str(root / "sandbox"))} -C "$repo" "$@"\n')
    if launcher.exists():
        require(launcher.is_file() and launcher.read_text() == script,
                "Lanceur existant différent : aucun écrasement")
    directory.mkdir(mode=0o700, exist_ok=True)
    if not config.exists():
        with config.open("x") as stream:
            stream.write(contents)
    if not launcher.exists():
        with launcher.open("x") as stream:
            stream.write(script)
        launcher.chmod(0o755)
    ignore = directory / ".gitignore"
    if not ignore.exists() and not ignore.is_symlink():
        with ignore.open("x") as stream:
            stream.write("/sandbox\n")
    print(f"Configuration : {config}\nDepuis le dépôt : ./.sandbox/sandbox up")


def install_agent():
    home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "opencode"
    entries = {"agents/sandbox-init.md": "agent.md", "skills/sandbox-init/SKILL.md": "SKILL.md"}
    files = {}
    for target, source in entries.items():
        path = home / target
        text = (root / "assistant" / source).read_text().replace("{{launcher}}", shlex.quote(str(root / "sandbox")))
        require(not path.is_symlink() and (not path.exists() or path.read_text() == text),
                f"Fichier existant différent : {path}")
        files[path] = text
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            with path.open("x") as stream:
                stream.write(text)
        print(path)
