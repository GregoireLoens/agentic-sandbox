"""Parcours réel sur une copie des fichiers suivis, comme après un clone."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.request

import yaml

source = Path(__file__).resolve().parents[1]
os.environ.pop("PORT", None)


def run(*args, cwd=None, **kwargs):
    return subprocess.run(args, cwd=cwd, check=True, text=True, timeout=120, **kwargs)


def cli(*args, **kwargs):
    return run("./sandbox", *args, cwd=install, **kwargs)


def local(*args, **kwargs):
    return run("./.sandbox/sandbox", *args, cwd=repo, **kwargs)


with tempfile.TemporaryDirectory(prefix="agentic-clone-") as tmp:
    install = Path(tmp) / "agentic-sandbox"
    install.mkdir()
    for relative in subprocess.check_output(
            ["git", "ls-files", "-z"], cwd=source, text=True).split("\0"):
        if relative:
            target = install / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / relative, target)
    for extra in ("VERSION",):
        if not (install / extra).exists():
            shutil.copy2(source / extra, install / extra)
    config_home = Path(tmp) / "config"
    env = {**os.environ, "XDG_CONFIG_HOME": str(config_home)}
    run("./sandbox", "install-agent", cwd=install, env=env)
    agent = config_home / "opencode/agents/sandbox-init.md"
    skill = config_home / "opencode/skills/sandbox-init/SKILL.md"
    assert "permissions:" in agent.read_text()
    assert "managed-by: agentic-sandbox" in agent.read_text()
    assert "name: sandbox-init" in skill.read_text()
    assert "managed-by: agentic-sandbox" in skill.read_text()
    run("./sandbox", "install-agent", cwd=install, env=env)
    other = Path(tmp) / "other"
    other.mkdir()
    (other / "opencode/agents").mkdir(parents=True)
    (other / "opencode/agents/sandbox-init.md").write_text("personnalisé")
    try:
        run("./sandbox", "install-agent", cwd=install,
            env={**os.environ, "XDG_CONFIG_HOME": str(other)})
    except subprocess.CalledProcessError:
        pass
    else:
        raise AssertionError("Écrasement d’un fichier utilisateur accepté")
    print("Installation depuis un clone, permissions et refus d’écrasement : OK", flush=True)

    repo = Path(tmp) / "monorepo"
    app = repo / "apps/web"
    app.mkdir(parents=True)
    (repo / ".git").mkdir()
    (repo / ".git/config").write_text("private")
    (repo / ".env").write_text("secret")
    (repo / ".gitconfig").write_text("token")
    (app / ".env.local").write_text("private")
    (repo / "package.json").write_text(json.dumps({"packageManager": "pnpm@9.15.9"}))
    (app / "package.json").write_text(json.dumps({"scripts": {"dev": "vite --port 5181"}}))
    (app / "index.html").write_text("<h1>Monorepo local</h1>")
    before = run(str(install / "sandbox"), "init", ".", "--app", "apps/web", "--dry-run",
                 cwd=repo, stdout=subprocess.PIPE)
    assert not (repo / ".sandbox").exists()
    config = yaml.safe_load(before.stdout)
    assert config["dev"]["command"] == ["corepack", "pnpm", "--dir", "./apps/web", "run",
                                        "dev", "--host", "0.0.0.0", "--strictPort"]
    assert config["preview"]["app_port"] == 5181
    run(str(install / "sandbox"), "init", ".", "--app", "apps/web", cwd=repo)
    path = repo / ".sandbox/sandbox.yaml"
    path.write_text(path.read_text() + "\nopencode: {storage: ephemeral}\n")
    custom = path.read_bytes()
    run(str(install / "sandbox"), "init", cwd=repo)
    assert path.read_bytes() == custom
    print("Détection monorepo, simulation et réinitialisation sans écrasement : OK", flush=True)
    try:
        local("up")
        local("run", "sh", "-ec", """
            test ! -s .env
            test ! -s .gitconfig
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
        verification = local("verify", stdout=subprocess.PIPE).stdout
        assert "HTTP 200" in verification, verification
        print("Verify :", verification.strip(), flush=True)
        with urllib.request.urlopen(url, timeout=5) as response:
            assert b"Monorepo local" in response.read()
            print("Vite + pnpm :", url, response.status, flush=True)
        assert (repo / ".env").read_text() == "secret"
        assert (app / ".env.local").read_text() == "private"

        local("run", "corepack", "pnpm", "--dir", "./apps/web", "add", "-D", "-E",
              "@playwright/test@1.66.0")
        local("init-test", "apps/web")
        (app / "e2e.spec.js").write_text("""
            const {test, expect} = require('@playwright/test');
            test('monorepo', async ({page}) => {
              await page.goto('/');
              await expect(page.locator('h1')).toHaveText('Monorepo local');
            });
        """)
        local("test", "--dir", "apps/web")
        print("Playwright depuis un sous-dossier : OK", flush=True)
    finally:
        # Le prochain démarrage doit détecter un nouveau fichier sensible.
        (repo / ".env.production").write_text("private")
        info = local("status", stdout=subprocess.PIPE).stdout
        assert "down puis up" in info, info
        local("down")
        print("Nouveau fichier sensible détecté avant arrêt : OK", flush=True)

    path.write_text("version: 2\nnetwork: {mode: [invalide}\n")
    local("down")
    output = local("status", stdout=subprocess.PIPE).stdout
    assert "configuration invalide" in output, output
    print("Arrêt et diagnostic avec YAML invalide : OK", flush=True)
    volume_line = next(line for line in
                       local("status", stdout=subprocess.PIPE).stdout.splitlines()
                       if line.startswith("Volume projet :"))
    if "(présent)" in volume_line:
        local("reset", "opencode", input=volume_line.split(":", 1)[1].strip().split()[0] + "\n")
    else:
        print("Profil éphémère : aucun volume à supprimer", flush=True)
