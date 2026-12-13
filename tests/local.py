"""Vérifie le parcours de l'agent sur des dépôts temporaires sans profil utilisateur."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import urllib.request

import yaml

tool = Path(__file__).resolve().parents[1] / "sandbox"
os.environ.pop("PORT", None)


def command(*args, **kwargs):
    return subprocess.run(args, cwd=repo, check=True, text=True, timeout=100, **kwargs)


def local(*args, **kwargs):
    return command("./.sandbox/sandbox", *args, **kwargs)


with tempfile.TemporaryDirectory(prefix="sandbox projet ") as tmp:
    repo = Path(tmp)
    app = repo / "apps/web"
    app.mkdir(parents=True)
    (repo / ".git").mkdir()
    (repo / ".git/config").write_text("private")
    (repo / ".env").write_text("secret")
    (app / ".env.local").write_text("private")
    (repo / "package.json").write_text(json.dumps({"packageManager": "pnpm@9.15.9"}))
    (app / "package.json").write_text(json.dumps({"scripts": {"dev": "vite --port 5181"}}))
    (app / "index.html").write_text("<h1>Monorepo local</h1>")
    before = command(tool, "init", "--app", "apps/web", "--dry-run", stdout=subprocess.PIPE)
    assert not (repo / ".sandbox").exists()
    config = yaml.safe_load(before.stdout)
    assert config["dev"]["command"] == ["corepack", "pnpm", "--dir", "./apps/web", "run",
                                        "dev", "--host", "0.0.0.0", "--strictPort"]
    assert config["preview"]["app_port"] == 5181
    command(tool, "init", "--app", "apps/web")
    path = repo / ".sandbox/sandbox.yaml"
    path.write_text(path.read_text() + "\nopencode: {storage: ephemeral}\n")
    custom = path.read_bytes()
    command(tool, "init")
    assert path.read_bytes() == custom
    print("Détection monorepo, simulation et réinitialisation sans écrasement : OK", flush=True)
    try:
        local("up")
        local("run", "sh", "-ec", """
            test ! -s .env
            test ! -s apps/web/.env.local
            test ! -e .git/config
            test ! -e .sandbox/sandbox.yaml
            test ! -w .sandbox
            test -w apps/web/index.html
        """)
        local("run", "corepack", "pnpm", "--dir", "./apps/web", "add", "-D", "vite@7")
        local("dev")
        status = local("status", stdout=subprocess.PIPE).stdout
        url = next(word for word in status.split() if word.startswith("http://127.0.0.1:"))
        with urllib.request.urlopen(url, timeout=5) as response:
            assert b"Monorepo local" in response.read()
            print("Vite + pnpm :", url, response.status, flush=True)
        assert (repo / ".env").read_text() == "secret"
        assert (app / ".env.local").read_text() == "private"
    finally:
        local("down")
