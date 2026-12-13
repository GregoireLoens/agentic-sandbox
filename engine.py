"""Opérations Docker. Chaque opération reçoit explicitement son projet."""
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import sys

root = Path(__file__).resolve().parent
source_fingerprint = "webagent.source"
service_pattern = r'^[0-9]+ \(opencode(\.exe)?\) [^Z]'
uid, gid = os.getuid(), os.getgid()
user = f"{uid}:{gid}"
installation = f"web-agent-{uid}-{hashlib.sha256((str(root)+chr(10)).encode()).hexdigest()[:12]}"
image = installation + ":local"
label = "webagent.config"
owner = "webagent.owner"
migration_label = "webagent.migrated-from"
secure = ["--runtime=runsc", "--read-only", "--cap-drop=ALL",
          "--security-opt=no-new-privileges"]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def docker(*args, **kwargs):
    return sp.run(["docker", *args], check=True, **kwargs)


def output(*args):
    return docker(*args, stdout=sp.PIPE, text=True).stdout.strip()


def info(kind, obj):
    result = sp.run(["docker", kind, "inspect", obj], capture_output=True, text=True)
    if result.returncode:
        require("no such" in result.stderr.lower() or "not found" in result.stderr.lower(), result.stderr.strip())
        return None
    return json.loads(result.stdout)[0]


def doctor():
    require(uid != 0, "Exécuter sans sudo")
    require("runsc" in json.loads(output("info", "-f", "{{json .Runtimes}}")),
            "Runtime runsc absent : bash install-gvisor.sh")
    print("Docker : runsc déclaré", flush=True)


def build():
    docker("build", *image_labels(), "-t", image, str(root))


def image_digest():
    digest = hashlib.sha256()
    for path in [root / "Dockerfile", *sorted((root / "runtime").rglob("*"))]:
        if path.is_file() and not path.is_symlink():
            digest.update(str(path.relative_to(root)).encode() + b"\0")
            digest.update(path.read_bytes())
    return digest.hexdigest()


def image_labels():
    return ["--label", f"{source_fingerprint}={image_digest()}"]


def init_volume(p, source=None):
    if not p.inspect("volume", p.volume):
        flags = ["--label", f"{migration_label}={source}"] if source else []
        output("volume", "create", *p.labels, *flags, p.volume)
    docker("run", "--rm", *secure, "--network=none", "--user=0",
           "--cap-add=CHOWN", "--cap-add=FOWNER", *p.profile, image,
           "sh", "-ec", f"chmod 700 /profile; chown {user} /profile")


def stop_service(name):
    docker("exec", name, "sh", "-ec", r"""
        alive() { grep -Eq '^[0-9]+ \(opencode\.exe\) [^Z]' /proc/[0-9]*/stat; }
        alive || exit 0
        opencode service stop >/dev/null 2>&1 || true
        for _ in 1 2 3 4 5 6 7 8 9 10; do alive || exit 0; sleep .2; done
        pids=$(grep -El '^[0-9]+ \(opencode\.exe\) [^Z]' /proc/[0-9]*/stat |
            sed -E 's#/proc/([0-9]+)/stat#\1#')
        test -n "$pids" || exit 0
        kill -TERM $pids 2>/dev/null || true
        for _ in 1 2 3 4 5 6 7 8 9 10; do alive || exit 0; sleep .2; done
        kill -KILL $pids 2>/dev/null || true
        sleep .5
        alive && { echo "Service OpenCode toujours actif" >&2; exit 1; }
        exit 0
    """)


def migrate(p):
    name, volume = p.name, p.volume
    doctor()
    old = p.inspect("container", name)
    require(old and old["State"]["Running"] and label not in old["Config"]["Labels"],
            "Une ancienne instance active est requise")
    require(not info("volume", volume), f"Volume déjà présent : {volume}")
    stop_service(name)
    docker("exec", name, "sh", "-ec",
           "grep -Eq '" + service_pattern + "' /proc/[0-9]*/stat && "
           "{ echo 'Fermer OpenCode' >&2; exit 1; } || true")
    try:
        init_volume(p, old["Id"])
        sources = [p + "/opencode" for p in (".local/share", ".local/state", ".config")
                   if not sp.call(["docker", "exec", name, "test", "-d", "/home/agent/" + p + "/opencode"])]
        require(sources, "Aucune donnée OpenCode à migrer")
        verify = """
import sqlite3, os, pathlib
for p in pathlib.Path('.').rglob('*'):
    if p.is_symlink() or p.stat().st_uid != os.getuid():
        raise ValueError('Entrée de profil invalide')
    if p.is_dir(): p.chmod(0o700)
pathlib.Path('.local/state/opencode/service.json').unlink(missing_ok=True)
for db in pathlib.Path('.local/share/opencode').rglob('*.db'):
    with sqlite3.connect(db) as con:
        assert con.execute('pragma integrity_check').fetchall() == [('ok',)]
        print(db.name, 'SQLite OK')
"""
        with sp.Popen(["docker", "exec", name, "tar", "-C", "/home/agent", "-cf", "-", *sources],
                      stdout=sp.PIPE) as src:
            docker("run", "--rm", "-i", *secure, "--network=none", "--user", user,
                   *p.profile, image, "sh", "-ec",
                   'cd /profile; umask 077; tar --no-same-owner -xf -; python3 -c "$1"',
                   "verify", verify, stdin=src.stdout)
            require(src.wait() == 0, "Copie incomplète")
    except BaseException:
        if p.inspect("volume", volume):
            docker("volume", "rm", volume)
        raise
    print("Migration vérifiée :", volume, "— ancien conteneur conservé")


def cleanup(p):
    for obj in [p.name, p.gateway]:
        if p.inspect("container", obj):
            docker("rm", "-f", obj)
    for net in [p.internal, p.external]:
        if p.inspect("network", net):
            docker("network", "rm", net)


def address(obj, net):
    return info("container", obj)["NetworkSettings"]["Networks"][net]["IPAddress"]


def environment(values):
    return [arg for k, v in values.items() for arg in ("-e", f"{k}={v}")]


def publish(p, port):
    addresses = json.loads(sp.check_output(["ip", "-j", "addr"]))
    local = [a["local"] for dev in addresses for a in dev["addr_info"]]
    docker("run", "-d", "--name", p.gateway, *p.labels, *secure, "--user", user,
           "--network", p.external, "--network", p.internal,
           "--memory=256m", "--pids-limit=64", "--cpus=1",
           "--tmpfs=/tmp:noexec,nosuid,nodev,size=8m",
           "--mount=type=bind,src=/etc/resolv.conf,dst=/etc/resolv.conf,readonly",
           "-p", f"127.0.0.1:{port}:8080",
           *environment({"DOMAINS": json.dumps(p.cfg["network"]["allow_https"]), "LOCAL_IPS": json.dumps(local)}),
           image, "python3", "/opt/sandbox/gateway.py", capture_output=True, text=True)


def start(p, reservation):
    cfg, name, gateway = p.cfg, p.name, p.gateway
    internal, external = p.internal, p.external
    net, ports, limits = cfg["network"], cfg["preview"], cfg["resources"]
    output("network", "create", *p.labels, "--internal", "-o",
           "com.docker.network.bridge.gateway_mode_ipv4=isolated", internal)
    output("network", "create", *p.labels, external)
    while True:
        try:
            publish(p, reservation.port)
            break
        except sp.CalledProcessError as error:
            message = error.stderr.lower()
            if not any(s in message for s in ("port is already allocated", "address already in use")):
                raise
            if p.inspect("container", gateway):
                output("rm", "-f", gateway)
            reservation.retry()
    port = reservation.port
    reservation.release()
    relay = address(gateway, internal)
    persistent = cfg["opencode"]["storage"] == "project"
    home = "/profile" if persistent else "/home/agent"
    env = {"TMPDIR": "/run/opencode", "XDG_DATA_HOME": home + "/.local/share",
           "XDG_CONFIG_HOME": home + "/.config", "XDG_STATE_HOME": home + "/.local/state",
           "PLAYWRIGHT_BASE_URL": cfg["playwright"]["base_url"],
           "PW_WORKERS": cfg["playwright"]["workers"]}
    if net["allow_https"]:
        proxy = f"http://{relay}:3128"
        env.update(HTTP_PROXY=proxy, HTTPS_PROXY=proxy, http_proxy=proxy, https_proxy=proxy,
                   NO_PROXY="localhost,127.0.0.1,::1", no_proxy="localhost,127.0.0.1,::1",
                   NODE_USE_ENV_PROXY="1")
    private = f"nosuid,nodev,mode=0700,uid={uid},gid={gid}"
    output("run", "-d", "--name", name, *p.labels, "--label", f"{label}={p.digest}",
           "--label", f"webagent.image={image_digest()}", "--label", f"webagent.port={port}",
           "--label", f"webagent.mode={net['mode']}",
           *secure, "--init", "--user", user, "--network", internal, "--dns=127.0.0.1",
           f"--memory={limits['memory_mib']}m", f"--memory-swap={limits['memory_mib']}m",
           f"--cpus={limits['cpus']}", f"--pids-limit={limits['pids']}", "--shm-size=512m",
           "--tmpfs", f"/home/agent:{private},size=1g,noexec",
           "--tmpfs", "/tmp:nosuid,nodev,noexec,size=512m,mode=1777",
           "--tmpfs", f"/run/opencode:{private},size=256m,exec",
           *(p.profile if persistent else []), *environment(env),
           *p.workspace_mounts(), image,
           "sh", "-ec", 'umask 077; mkdir -p "$XDG_DATA_HOME" "$XDG_CONFIG_HOME" "$XDG_STATE_HOME"; '
           'rm -f "$XDG_STATE_HOME/opencode/service.json"; exec sleep infinity')
    conf = {"internal": relay, "external": address(gateway, external),
            "target": address(name, internal), "port": ports["app_port"]}
    docker("exec", "-i", gateway, "sh", "-ec",
           "cat >/tmp/config; mv /tmp/config /tmp/ready.json; "
           "timeout 6 sh -c 'until test -e /tmp/listening; do sleep .05; done'",
           input=json.dumps(conf).encode())
    check(p)
    p.save_port(port)


def check(p):
    name, gateway, internal = p.name, p.gateway, p.internal
    app = p.inspect("container", name)
    require(app and app["State"]["Running"], "Sandbox arrêtée")
    require(app["Config"]["Labels"].get(label) == p.digest, "Configuration différente : voir status")
    net = p.inspect("network", internal)
    require(net and net["Internal"] and not net["EnableIPv6"] and
            net["Options"].get("com.docker.network.bridge.gateway_mode_ipv4") == "isolated"
            and set(app["NetworkSettings"]["Networks"]) == {internal}
            and {c["Name"] for c in net["Containers"].values()} == {name, gateway},
            "Réseau non isolé")
    for obj in (app, p.inspect("container", gateway)):
        require(obj and obj["State"]["Running"] and obj["HostConfig"]["Runtime"] == "runsc"
                and obj["HostConfig"]["ReadonlyRootfs"], "Runtime ou relais incorrect")
    docker("exec", name, "python3", "/opt/sandbox/check.py")
    docker("exec", name, "node", "--version")
    docker("exec", name, "opencode", "--version")
    if p.cfg["playwright"]["enabled"]:
        docker("exec", name, "node", "/opt/sandbox/browser.cjs")


def up(p, reservation):
    if p.inspect("container", p.name):
        check(p)
        return
    # Une tentative interrompue peut laisser un relais ou des réseaux : ils
    # appartiennent à ce projet puisque nous tenons son verrou.
    cleanup(p)
    if not p.repo:
        (p.directory / "workspace").mkdir(exist_ok=True)
    if p.cfg["opencode"]["storage"] == "project":
        init_volume(p)
    try:
        start(p, reservation)
    except BaseException:
        cleanup(p)
        raise


def down(p):
    app = p.inspect("container", p.name)
    if app and app["State"]["Running"]:
        if label not in app["Config"]["Labels"]:
            stored = p.inspect("volume", p.volume)
            require(stored and (stored["Labels"] or {}).get(migration_label) == app["Id"],
                    "Migrer d’abord : ./sandbox migrate opencode")
        else:
            p.stop_dev()
        stop_service(p.name)
    cleanup(p)


def execute(p, action, args):
    name, cfg = p.name, p.cfg
    app = p.inspect("container", name)
    require(app and app["State"]["Running"] and label in app["Config"]["Labels"],
            "Démarrer le projet avec up (ancienne instance : ./sandbox migrate opencode)")
    if p.config_error:
        print(f"Attention : configuration invalide ({p.config_error}). "
              "La sandbox utilise sa configuration précédente.", file=sys.stderr)
    else:
        require(app["Config"]["Labels"][label] == p.digest,
                "Configuration modifiée : down puis up")
    if action == "agent":
        args = ["opencode", *(["run", *args] if args else [])]
    elif action == "shell":
        args = ["bash"]
    elif action in ("test", "init-test"):
        require(cfg["playwright"]["enabled"], "Activer playwright.enabled dans sandbox.yaml")
        if action == "test":
            args = ["node", "/opt/sandbox/test.cjs", *args]
        else:
            require(len(args) <= 1, "Usage : init-test [DOSSIER]")
            args = ["sh", "-ec", """dir=$(cd "$1" 2>/dev/null && pwd -P) || {
                    echo "Dossier absent : $1" >&2; exit 1; }
                case "$dir" in /workspace|/workspace/*) ;;
                    *) echo "Dossier hors /workspace : $1" >&2; exit 1;; esac
                for file in "$dir"/playwright.config.*; do
                    if test -e "$file"; then
                        echo "Configuration déjà présente : $file" >&2; exit 1
                    fi
                done
                cp /opt/sandbox/playwright.config.cjs "$dir/playwright.config.cjs"
                touch "$dir/.gitignore"
                for pattern in /test-results/ /playwright-report/; do
                    grep -Fqx "$pattern" "$dir/.gitignore" ||
                        printf '%s\\n' "$pattern" >>"$dir/.gitignore"
                done""", "init-test", args[0] if args else "."]
    require(args, "Commande manquante")
    tty = "-it" if sys.stdin.isatty() and sys.stdout.isatty() else "-i"
    if tty == "-it":
        print(f"Projet : {p.key}", file=sys.stderr, flush=True)
    os.execvp("docker", ["docker", "exec", tty, name, *args])
