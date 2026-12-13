"""Deux projets nommés sur une seule installation jetable."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.request
import socket
import yaml


ROOT = Path(__file__).resolve().parents[1]


def name(path):
    digest = hashlib.sha256(f"{path}\n".encode()).hexdigest()[:12]
    return f"web-agent-{os.getuid()}-{digest}"


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def cli(*args, **kwargs):
    return subprocess.run(["./sandbox", *args], cwd=install, text=True,
                          timeout=90, check=True, **kwargs)


def expect_error(*args):
    try:
        cli(*args)
    except subprocess.CalledProcessError:
        return
    raise AssertionError(args)


def rows():
    return {r["project"]: r for r in json.loads(cli("list", "--json", stdout=subprocess.PIPE).stdout)}


class Project:
    def __init__(self, key):
        self.key = key
        self.path = install / "projects" / key
        cli("create", key)
        self.workspace = self.path / "workspace"
        self.name = rows()[key]["volume"].removesuffix("-opencode")
        (self.workspace / "index.html").write_text(f"<button>{key}</button>")
        self.configure()

    def run(self, *args, **kwargs):
        return cli("-p", self.key, *args, **kwargs)

    def configure(self, mode="restricted", port="auto", command=None):
        data = {"version": 2, "network": {"mode": mode}, "preview": {"host_port": port},
                "dev": {"command": command or ["python3", "-m", "http.server", "3000"],
                        "ready_timeout_seconds": 2 if command == ["sleep", "60"] else 15}}
        (self.path / "sandbox.yaml").write_text(yaml.safe_dump(data))

    def verify(self):
        self.ip = docker("inspect", "-f",
                         "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", self.name)
        row = rows()[self.key]
        assert row["server"] == "prêt", row
        self.port = row["port"]
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=4) as response:
            assert (self.workspace / "index.html").read_bytes() in response.read()

    def credentials(self):
        # La sortie brute (secrets) ne doit jamais apparaître dans les journaux.
        data = self.run("run", "opencode", "auth", "export", "--standalone",
                        stdout=subprocess.PIPE).stdout
        return json.loads(data)

    def close(self):
        self.run("down")
        volume = self.name + "-opencode"
        if volume in docker("volume", "ls", "-q").splitlines():
            self.run("reset", "opencode", input=volume + "\n")


def assert_isolated(source, target):
    script = """
import errno, socket, sys
with socket.socket() as sock:
    sock.settimeout(3)
    code = sock.connect_ex((sys.argv[1], int(sys.argv[2])))
    expected = errno.ECONNREFUSED if sys.argv[1] == "127.0.0.1" else errno.ENETUNREACH
    assert code == expected, code
"""
    for host, port in [(target.ip, 3000), ("127.0.0.1", target.port)]:
        source.run("run", "python3", "-c", script, host, str(port))
    print(f"IP privée {source.ip} → {target.ip}:3000 : ENETUNREACH", flush=True)


def check_screenshots(project):
    (project.workspace / "failure.spec.js").write_text("""
        const {test, expect} = require('@playwright/test');
        test('échec de page', async ({page}) => {
          await page.goto('/');
          expect(await page.textContent('button')).toBe('impossible');
        });
    """)
    for ext, prefix in [("cjs", "module.exports ="), ("ts", "export default")]:
        config = project.workspace / f"playwright.config.{ext}"
        original = prefix + """ {
            use: {baseURL: process.env.PLAYWRIGHT_BASE_URL, screenshot: 'off'},
            projects: [{name: 'existant', use: {screenshot: {mode: 'off'}}}]
        };"""
        config.write_text(original)
        try:
            project.run("test", "--project=existant", stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT)
        except subprocess.CalledProcessError as err:
            assert err.returncode == 1 and "1 failed" in err.stdout, err.stdout
        else:
            raise AssertionError("Échec du test attendu")
        results = project.workspace / "test-results"
        assert any(p.read_bytes().startswith(b"\x89PNG\r\n\x1a\n") for p in results.rglob("*.png"))
        assert any(p.stat().st_size for p in results.rglob("trace.zip"))
        assert config.read_text() == original
        assert not list(project.workspace.glob(".sandbox-*.config.mts"))
        config.unlink()
        print(f"Config {ext} existante, screenshot désactivé : PNG + trace, original intact", flush=True)


def exercise(project):
    project.run("run", "npm", "i", "--no-audit", "--fetch-retries=0", "-D", "-E",
                "@playwright/test@1.66.0", "vite@7")
    check_screenshots(project)


with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
    os.environ.pop("PORT", None)
    install = Path(tmp)
    for file in ("sandbox", "settings.py", "control.py", "engine.py", "dev.py",
                 "bootstrap.py", "sandbox.example.yaml", "VERSION", "Dockerfile", ".dockerignore"):
        shutil.copy(ROOT / file, install)
    shutil.copytree(ROOT / "runtime", install / "runtime")
    docker("tag", name(ROOT) + ":local", name(install) + ":local")
    stack.callback(docker, "image", "rm", name(install) + ":local")
    a = Project("boutique")
    stack.callback(a.close)
    b = Project("blog")
    stack.callback(b.close)
    expect_error("up", "boutique", "inconnu")
    expect_error("up", "../blog")
    expect_error("-p", "blog", "down", "boutique")
    (install / "projects/alias").symlink_to(b.path)
    expect_error("up", "alias")
    (install / "projects/alias").unlink()
    a.configure(port=39149)
    b.configure(port=39149)
    expect_error("up", "boutique", "blog")
    assert all(r["sandbox"] == "arrêtée" for r in rows().values())
    a.configure()
    b.configure()
    cli("up", "--dev", "boutique", "blog")
    cli("down")
    a.verify()
    b.verify()
    assert a.ip != b.ip and a.port != b.port
    pid = rows()["boutique"]["pid"]
    cli("dev", "boutique", "blog")
    assert rows()["boutique"]["pid"] == pid
    a.run("run", "sh", "-ec", f"kill -TERM {pid}")
    assert rows()["boutique"]["server"] == "erreur"
    a.run("dev")
    a.verify()
    assert rows()["boutique"]["pid"] != pid
    assert_isolated(a, b)
    assert_isolated(b, a)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(exercise, [a, b]))
    b.run("run", "opencode", "service", "start")
    def identity():
        return (docker("inspect", "-f", "{{.Id}}", b.name), rows()["blog"]["pid"],
                docker("exec", b.name, "sh", "-ec", "grep -l '^opencode.exe$' /proc/[0-9]*/comm"))
    identity_before = identity()
    a.run("down")
    a.configure("offline")
    a.run("up", "--dev")
    previous = a.port
    a.verify()
    assert a.port == previous
    b.run("run", "npm", "ping", "--fetch-retries=0")
    fixture = {"id": "cred_27158aced001dQcT3BaUWy21os", "integrationID": "openai",
               "label": "Fixture", "active": True, "value": {"type": "key", "key": "sk-factice-uniquement"}}
    a.run("run", "opencode", "auth", "import", "--standalone", input=json.dumps([fixture]))
    before = a.credentials()
    assert len(before) == 1 and before[0]["active"] and before[0]["value"] == fixture["value"]
    a.run("down")
    a.run("up")
    assert before == a.credentials()
    assert not b.credentials()
    print("OpenCode : même identifiant actif après recréation de A, aucun identifiant dans B", flush=True)
    a.run("run", "python3", "-c", (ROOT / "tests/mock_provider.py").read_text())
    assert identity() == identity_before
    print("Blog inchangé : conteneur, serveur, OpenCode", flush=True)
    a.run("down")
    with socket.socket() as busy:
        busy.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        busy.bind(("127.0.0.1", previous))
        busy.listen()
        a.configure(port=previous)
        expect_error("up", "boutique", "blog")
        assert identity() == identity_before
        a.configure()
        a.run("up", "--dev")
        a.verify()
        assert a.port != previous
        a.run("down")
    for cmd in [["false"], ["sleep", "60"]]:
        a.configure(command=cmd)
        expect_error("up", "--dev", "boutique")
        assert rows()["boutique"]["server"] == "erreur"
        a.run("logs", "dev")
        a.run("down")
    assert identity() == identity_before
    b.run("down")
    for p in (a, b):
        p.configure(command=["node_modules/.bin/vite", "--host", "0.0.0.0", "--port", "3000", "--strictPort"])
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda p: p.run("up", "--dev"), [a, b, a]))
    for p in (a, b):
        p.verify()
        subprocess.run(["node", str(ROOT / "tests/hmr.mjs"), p.key], check=True, cwd=install,
                       env={**os.environ, "HMR_PORT": str(p.port)}, timeout=20)
    assert a.port != b.port
    print("Recette multi-projets OK")
