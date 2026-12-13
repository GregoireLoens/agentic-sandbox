"""Initialisation locale : lecture des manifestes, sans exécuter le code du dépôt."""
import fnmatch
import json
import os
from pathlib import Path
import re
import shlex
import sys

import yaml

from engine import require, root
from settings import load_config

SECRET_NAMES = {
    ".git", ".sandbox", ".ssh", ".gnupg", ".kube", ".docker", ".aws", ".config",
    ".npmrc", ".yarnrc", ".yarnrc.yml", ".netrc", ".pypirc", ".authinfo",
    ".pgpass", ".my.cnf", ".gitconfig", ".git-credentials", ".password-store",
}
ENV_EXAMPLES = (".env.example", ".env.sample", ".env.template", ".env.dist")
FRAMEWORKS = {
    "vite": (5173, "--host", "--strictPort"),
    "next": (3000, "--hostname", None),
    "astro": (4321, "--host", None),
    "nuxt": (3000, "--host", None),
    "ng": (4200, "--host", None),
    "remix": (3000, "--host", None),
    "svelte-kit": (5173, "--host", None),
    "parcel": (1234, "--host", None),
    "webpack": (8080, "--host", None),
}
FRAMEWORK_RE = re.compile(
    r"(?:^|[\s;&|()])(?:env\s+)?"
    r"(?:cross-env(?:\s+[A-Za-z_][A-Za-z0-9_]*=\S*)*\s+)?"
    r"(?:npx\s+(?:--yes\s+|-y\s+)?)?(?:\./)?(?:node_modules/\.bin/)?"
    r"(vite|next|astro|nuxt|ng|remix|svelte-kit|parcel|webpack)(?=\s|$)"
)
HOST_RE = re.compile(r"(?:^|\s)(?:--host(?:name)?|-H)(?:=|\s+)(\S+)")
PORT_RE = re.compile(r"(?:^|\s)(?:--port|-p)(?:=|\s+)(\d+)(?=\s|$)")
ENV_PORT_RE = re.compile(r"(?:^|\s)PORT=(\d+)(?=\s|$)")
COMPOUND_RE = re.compile(r"[;&|\n]")


def repository(path):
    repo = Path(path).resolve(strict=True)
    require(repo.is_dir() and repo not in (Path.home(), Path("/")) and
            not root.is_relative_to(repo), "Choisir un dépôt applicatif distinct du template")
    require(not (repo / ".sandbox").is_symlink(), "Lien symbolique .sandbox interdit")
    require("," not in str(repo), "Virgule interdite dans le chemin du dépôt")
    return repo


def masked_entries(repo):
    """Chemins sensibles déjà présents, masqués au prochain démarrage."""
    repository(repo)
    result = []
    for base, directories, files in os.walk(repo):
        for item in list(directories) + files:
            path = Path(base) / item
            if item in ("node_modules", ".venv", "vendor") and item in directories:
                directories.remove(item)
                continue
            hidden = item in SECRET_NAMES
            hidden |= item.startswith(".env") and item not in ENV_EXAMPLES
            if not hidden:
                continue
            require(not path.is_symlink(), f"Fichier sensible sous forme de lien : {path}")
            result.append(path)
            if item in directories:
                directories.remove(item)
    return result


def masks(repo, state):
    """Masquer les fichiers locaux courants déjà présents au démarrage."""
    empty = state / "empty"
    if not empty.exists():
        try:
            empty.touch(mode=0o444, exist_ok=False)
        except FileExistsError:
            pass
    require(not empty.is_symlink() and empty.is_file() and empty.stat().st_size == 0,
            "Fichier de masquage invalide")
    mounts = []
    for path in masked_entries(repo):
        target = "/workspace/" + str(path.relative_to(repo))
        require(not any(c in target for c in ",:\n"), "Chemin sensible non montable")
        if path.is_dir():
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


def version_tuple(text):
    parts = [int(x) for x in re.findall(r"\d+", text)[:3]]
    return tuple(parts + [0] * (3 - len(parts)))


def node_satisfies(spec, current=(24, 0, 0)):
    if not spec or str(spec).strip() in ("*", "x", "latest", "node"):
        return True
    for alternative in str(spec).split("||"):
        checks = []
        for comparator in alternative.split():
            major = re.fullmatch(r"v?(\d+)\.(?:x|X|\*)", comparator)
            minor = re.fullmatch(r"v?(\d+)\.(\d+)\.(?:x|X|\*)", comparator)
            if major:
                checks.append(current[0] == int(major[1]))
                continue
            if minor:
                checks.append(current[:2] == (int(minor[1]), int(minor[2])))
                continue
            match = re.fullmatch(
                r"(>=|<=|>|<|=|\^|~)?\s*v?(\d+(?:\.\d+){0,2})", comparator)
            if not match:
                checks.append(True)
                continue
            operator, text = match.groups()
            wanted = version_tuple(text)
            depth = len(re.findall(r"\d+", text))
            if operator in (None, "="):
                checks.append(current[:depth] == wanted[:depth] if depth < 3 else current == wanted)
            elif operator == ">=":
                checks.append(current >= wanted)
            elif operator == "<=":
                checks.append(current <= wanted)
            elif operator == ">":
                checks.append(current > wanted)
            elif operator == "<":
                checks.append(current < wanted)
            elif operator == "^":
                checks.append(current[0] == wanted[0] and current >= wanted)
            elif operator == "~":
                checks.append(current[:2] == wanted[:2] and current >= wanted)
        if checks and all(checks):
            return True
    return False


def node_warning(pkg, top):
    engines = {}
    for data in (top, pkg):
        if isinstance(data.get("engines"), dict):
            engines.update(data["engines"])
    spec = engines.get("node")
    if spec and not node_satisfies(spec):
        print(f"Attention : engines.node {spec!r} n’est pas couvert par Node 24. "
              "Vérifier le runtime avant d’installer.", file=sys.stderr)
    return spec


def workspace_name(repo, application, top, pkg):
    if application == repo:
        return None
    declared = top.get("workspaces")
    patterns = declared if isinstance(declared, list) else (
        declared.get("packages", []) if isinstance(declared, dict) else [])
    relative = application.relative_to(repo).as_posix()
    name = pkg.get("name")
    if isinstance(name, str) and any(fnmatch.fnmatch(relative, str(pattern).rstrip("/"))
                                    for pattern in patterns):
        return name
    return None


def dev_command(manager, repo, application, script, workspace, extra):
    if workspace and manager == "npm":
        command = ["npm", "--workspace", workspace, "run", script]
    elif workspace and manager == "pnpm":
        command = ["corepack", "pnpm", "--filter", workspace, "run", script]
    elif workspace and manager == "yarn":
        command = ["corepack", "yarn", "workspace", workspace, "run", script]
    else:
        command = ["npm"] if manager == "npm" else ["corepack", manager]
        if application != repo:
            command.extend([{"npm": "--prefix", "pnpm": "--dir", "yarn": "--cwd"}[manager],
                            "./" + str(application.relative_to(repo))])
        command.extend(["run", script])
    if extra:
        if manager == "npm":
            command.append("--")
        command.extend(extra)
    return command


def detect(repo, app):
    application = (repo / app).resolve(strict=True)
    require(application.is_dir() and application.is_relative_to(repo), "--app doit rester dans le dépôt")
    config = {"version": 2, "preview": {"host_port": "auto"}}
    pkg, top = manifest(application), manifest(repo)
    node_warning(pkg, top)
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
        if manager == "yarn" and "packageManager" not in pkg and "packageManager" not in top:
            print("Attention : yarn.lock sans packageManager. Corepack peut choisir une "
                  "version incompatible ; déclarer packageManager.", file=sys.stderr)
        text = scripts[script]
        require(isinstance(text, str), f"Script {script} invalide")
        found = FRAMEWORK_RE.search(text)
        framework = found[1] if found else None
        default_port, host_flag, strict_flag = FRAMEWORKS.get(framework, (3000, "--host", None))
        explicit = PORT_RE.search(text)
        env_port = ENV_PORT_RE.search(text)
        port = int(explicit[1]) if explicit else int(env_port[1]) if env_port else default_port
        extra = []
        if framework:
            if COMPOUND_RE.search(text):
                print(f"Attention : script composé. Vérifier dev.command manuellement ; "
                      f"aucun argument {host_flag} ajouté.", file=sys.stderr)
            else:
                host = HOST_RE.search(text)
                if not host or host[1] in ("127.0.0.1", "localhost", "::1", "[::1]"):
                    extra += [host_flag, "0.0.0.0"]
                if not explicit and not env_port:
                    extra += ["--port", str(port)]
                if strict_flag and strict_flag not in text:
                    extra.append(strict_flag)
        workspace = workspace_name(repo, application, top, pkg)
        command = dev_command(manager, repo, application, script, workspace, extra)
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
    marker = "\n<!-- managed-by: agentic-sandbox -->\n"
    entries = {"agents/sandbox-init.md": "agent.md", "skills/sandbox-init/SKILL.md": "SKILL.md"}
    files = {}
    for target, source in entries.items():
        path = home / target
        require(not path.is_symlink(), f"Lien symbolique interdit : {path}")
        text = (root / "assistant" / source).read_text().replace(
            "{{launcher}}", shlex.quote(str(root / "sandbox"))) + marker
        if path.exists():
            current = path.read_text()
            ours = (marker.strip() in current or current == text or
                    ("sandbox-init" in current and
                     ("Docker + gVisor" in current or "Docker et gVisor" in current)))
            require(ours, f"Fichier existant différent : {path}")
        files[path] = text
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        print(path)
