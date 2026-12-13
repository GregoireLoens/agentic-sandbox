"""Interface locale de gestion des projets, indépendante du parsing de la CLI."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import time

import yaml
import engine
from engine import docker, info, output, require, root
from settings import load_config

projects = root / "projects"
state = root / ".sandbox-state"
dev_program = (root / "dev.py").read_text()


def validate_key(key):
    require(re.fullmatch(r"[a-z][a-z0-9-]{0,39}", key), f"Nom de projet invalide : {key}")


def private_directory(path):
    require(not path.is_symlink(), f"Lien symbolique interdit : {path}")
    path.mkdir(mode=0o700, exist_ok=True)


@contextmanager
def locked(path, *, wait=True):
    private_directory(state)
    fd = os.open(state / path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        yield
    finally:
        os.close(fd)


def create(key):
    validate_key(key)
    require(key != "default", "default est réservé")
    private_directory(projects)
    directory = projects / key
    with locked(f"project-{key}"):
        directory.mkdir(mode=0o700)
        (directory / "workspace").mkdir()
        (directory / "sandbox.yaml").write_text("version: 2\npreview:\n  host_port: auto\n")
    return directory


class Project:
    def __init__(self, key, *, use_port=True, repo=None, lax=False):
        validate_key(key)
        directory = root
        self.repo = None
        if repo is not None:
            self.repo = Path(repo).resolve(strict=True)
            directory = self.repo / ".sandbox"
            require(directory.is_dir() and not directory.is_symlink() and
                    (directory / "sandbox.yaml").is_file(),
                    "Sandbox locale absente : exécuter sandbox init dans le dépôt")
            key = "local-" + hashlib.sha256(os.fsencode(self.repo)).hexdigest()[:20]
        elif key != "default":
            directory = projects / key
            require(not projects.is_symlink() and not directory.is_symlink(),
                    "Lien symbolique de projet interdit")
            require(directory.is_dir(), f"Projet inconnu : {key}")
        workspace = self.repo or directory / "workspace"
        self.workspace = workspace
        require(not workspace.is_symlink() and (not workspace.exists() or workspace.is_dir()),
                f"{key} : workspace invalide")
        require(not state.is_symlink(), "Lien symbolique d’état interdit")
        self.key, self.directory = key, directory
        self.config_error = None
        try:
            self.cfg = load_config(directory, use_port=use_port)
        except (ValueError, OSError, yaml.YAMLError) as err:
            if not lax:
                raise
            self.config_error = str(err)
            self.cfg = yaml.safe_load((root / "sandbox.example.yaml").read_text())
            self.cfg.update(version=2, preview={"host_port": "auto", "app_port": 3000},
                            dev={"ready_timeout_seconds": 30})
        self.masked = []
        if self.repo:
            from bootstrap import masked_entries
            self.masked = [str(p.relative_to(self.repo)) for p in masked_entries(self.repo)]
        self.digest = hashlib.sha256(json.dumps(
            {"config": self.cfg, "masked": self.masked}, sort_keys=True).encode()).hexdigest()
        suffix = "" if key == "default" else "-p-" + hashlib.sha256(key.encode()).hexdigest()[:16]
        if self.repo:
            suffix = "-" + key
        self.name = engine.installation + suffix
        self.labels = ["--label", f"{engine.owner}={self.name}", "--label", f"webagent.project={key}"]
        self.gateway = self.name + "-relay"
        self.internal, self.external = self.name + "-private", self.name + "-out"
        self.volume = self.name + "-opencode"
        self.profile = ["--mount", f"type=volume,src={self.volume},dst=/profile,volume-nocopy"]
        self.lock_id = f"repo.{key}" if self.repo else key
        self.port_file = state / f"{self.lock_id}.port"
        self.transition = state / f"{self.lock_id}.starting"
        self.dev = self.cfg.get("dev", {})

    def workspace_mounts(self):
        require("," not in str(self.workspace), "Virgule interdite dans le chemin du dépôt")
        mounts = ["--mount", f"type=bind,src={self.workspace},dst=/workspace"]
        if self.repo:
            from bootstrap import masks
            mounts.extend(masks(self.repo, state))
        return mounts

    def inspect(self, kind, name):
        obj = info(kind, name)
        if obj:
            labels = obj.get("Config", obj).get("Labels") or {}
            legacy = self.key == "default" and engine.owner not in labels
            require(legacy or (labels.get(engine.owner) == self.name and
                               labels.get("webagent.project") == self.key),
                    f"{name} : propriétaire Docker incorrect")
        return obj

    def save_port(self, port):
        tmp = self.port_file.with_suffix(".new")
        tmp.unlink(missing_ok=True)
        tmp.write_text(str(port))
        tmp.replace(self.port_file)

    def last_port(self):
        require(not self.port_file.is_symlink(), "Lien symbolique de port interdit")
        return int(self.port_file.read_text()) if self.port_file.exists() else None

    def server(self, action, *args):
        flags = ["-d"] if action == "start" else []
        result = output("exec", *flags, self.name, "python3", "-c", dev_program, action, *args)
        if action == "status":
            return json.loads(result)

    def stop_dev(self):
        self.server("stop")

    def reachable(self):
        probe = """import json, socket
with open('/tmp/ready.json') as f:
    cfg = json.load(f)
try:
    socket.create_connection((cfg['target'], cfg['port']), timeout=.3).close()
except OSError:
    raise SystemExit(1)
"""
        return subprocess.run(["docker", "exec", self.gateway, "python3", "-c", probe],
                              capture_output=True).returncode == 0

    def start_dev(self):
        app = self.inspect("container", self.name)
        require(app and app["State"]["Running"], f"{self.key} : exécuter up avant dev")
        require(app["Config"]["Labels"].get(engine.label) == self.digest,
                "Configuration différente : down puis up")
        gateway = self.inspect("container", self.gateway)
        require(gateway and gateway["State"]["Running"], "Relais indisponible")
        current = self.server("status")
        if current.get("pid") and current["state"] == "prêt" and self.reachable():
            return
        if not current.get("pid"):
            require(not self.reachable(), "Port applicatif déjà occupé dans la sandbox")
            self.server("prepare")
            self.server("start", *self.dev["command"])
        deadline = time.monotonic() + self.dev["ready_timeout_seconds"]
        hint = "./.sandbox/sandbox logs dev" if self.repo else f"./sandbox -p {self.key} logs dev"
        while time.monotonic() < deadline:
            task = self.server("status")
            require(task["state"] != "erreur", "Serveur arrêté : " + hint)
            if task.get("pid") and self.reachable():
                self.server("ready")
                require(self.server("status").get("pid"), "Serveur arrêté : " + hint)
                return
            time.sleep(.1)
        self.server("timeout")
        raise ValueError("Délai de démarrage dépassé : " + hint)

    def status(self):
        app = self.inspect("container", self.name)
        labels = app["Config"]["Labels"] if app else {}
        running = bool(app and app["State"]["Running"])
        gateway = self.inspect("container", self.gateway)
        active = running and gateway and gateway["State"]["Running"]
        phase = "active" if active else ("erreur" if app or gateway else "arrêtée")
        if self.transition.exists():
            phase = "démarrage"
        service = {"state": "arrêté" if self.dev else "non configuré"}
        if running and self.dev:
            service = self.server("status")
        port = int(labels.get("webagent.port", 3000)) if app else self.last_port()
        return {
            "project": self.key, "sandbox": phase, "server": service["state"],
            "pid": service.get("pid"), "port": port,
            "url": f"http://127.0.0.1:{port}" if active else None,
            "network": labels.get("webagent.mode", self.cfg["network"]["mode"]),
            "runtime": app["HostConfig"]["Runtime"] if app else None,
            "storage": ("project" if any(m.get("Name") == self.volume for m in app["Mounts"])
                        else "ephemeral") if app else self.cfg["opencode"]["storage"],
            "volume": self.volume, "changed": bool(app and labels.get(engine.label) != self.digest),
            "image_changed": bool(app and labels.get("webagent.image") != engine.image_digest()),
            "legacy": bool(app and engine.label not in labels),
            "config_error": self.config_error,
        }


def list_projects():
    require(not projects.is_symlink(), "Lien symbolique projects interdit")
    keys = ["default"]
    if projects.is_dir():
        keys += sorted(p.name for p in projects.iterdir() if p.is_dir() and p.name != "default")
    rows = []
    for key in keys:
        try:
            rows.append(Project(key, use_port=False).status())
        except (ValueError, OSError, yaml.YAMLError, subprocess.CalledProcessError) as err:
            rows.append({"project": key, "sandbox": "erreur", "error": str(err)})
    return rows


class Reservation:
    """Un bail par port jusqu'à la publication Docker, même entre deux CLI."""
    def __init__(self, project):
        requested = project.cfg["preview"]["host_port"]
        self.auto = requested == "auto"
        previous = project.last_port()
        if self.auto:
            ports = range(3000, 4000)
            candidates = ([previous] if previous in ports else []) + [n for n in ports if n != previous]
        else:
            candidates = [requested]
        self.candidates = iter(candidates)
        self.lock = ExitStack()
        self.retry()

    def release(self):
        self.lock.close()

    def retry(self):
        self.release()
        for port in self.candidates:
            self.port = port
            try:
                self.lock.enter_context(locked(f"port-{port}", wait=False))
                with socket.socket() as sock:
                    # Les connexions de la prévisualisation précédente peuvent être en TIME_WAIT.
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    sock.bind(("127.0.0.1", port))
                    sock.listen()
                return
            except OSError as err:
                self.release()
                if err.errno not in (errno.EAGAIN, errno.EADDRINUSE, errno.EACCES):
                    raise
        raise ValueError("Aucun port disponible (3000–3999)" if self.auto
                         else f"Port fixe {self.port} indisponible")


def ensure_image():
    with locked("image"):
        current = info("image", engine.image)
        labels = (current or {}).get("Config", {}).get("Labels") or {}
        if labels.get(engine.source_fingerprint) != engine.image_digest():
            engine.build()


def batch(action, keys, *, dev=False, repo=None):
    """Validation de tout le lot, puis bilan individuel même après échec partiel."""
    require(action in ("up", "dev", "down"), "Action de lot invalide")
    require(keys and len(set(keys)) == len(keys), "Liste de projets vide ou dupliquée")
    require(len(keys) == 1 or "PORT" not in os.environ, "PORT est réservé à une cible unique")
    require(repo is None or keys == ["default"], "Une seule cible locale est autorisée")
    targets = [Project(k, repo=repo, lax=action == "down") for k in keys]
    keys = [p.key for p in targets]
    if action == "dev" or dev:
        for p in targets:
            require(p.dev.get("command"), f"{p.key} : définir dev.command dans sandbox.yaml (version: 2)")
    if action == "up":
        fixed = [p.cfg["preview"]["host_port"] for p in targets
                 if p.cfg["preview"]["host_port"] != "auto"]
        require(len(fixed) == len(set(fixed)), "Deux projets demandent le même port fixe")
        engine.doctor()
        ensure_image()

    failures, reservations = {}, {}

    def worker(p):
        try:
            if action == "down":
                engine.down(p)
            if action == "up":
                p.transition.touch()
                try:
                    engine.up(p, reservations.get(p.key))
                finally:
                    p.transition.unlink(missing_ok=True)
            if action == "dev" or dev:
                p.start_dev()
            return p.status()
        except (ValueError, OSError, subprocess.CalledProcessError) as err:
            return {"project": p.key, "error": getattr(err, "stderr", None) or str(err)}

    with ExitStack() as stack:
        for key in sorted(p.lock_id for p in targets):
            stack.enter_context(locked(f"project-{key}"))
        if action == "up":
            for p in sorted(targets, key=lambda x: x.cfg["preview"]["host_port"] == "auto"):
                try:
                    if not p.inspect("container", p.name):
                        reservations[p.key] = Reservation(p)
                        stack.callback(reservations[p.key].release)
                except (ValueError, OSError) as err:
                    failures[p.key] = {"project": p.key, "error": str(err)}
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = {p.key: pool.submit(worker, p) for p in targets if p.key not in failures}
            return [failures[k] if k in failures else jobs[k].result() for k in keys]
