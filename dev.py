"""Superviseur exécuté par Python dans la sandbox, jamais sur l'hôte."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

state = Path("/tmp/sandbox-server.json")
log = Path("/tmp/sandbox-server.log")


def save(data):
    tmp = state.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(state)


def current():
    if not state.exists():
        return {"state": "arrêté"}
    data = json.loads(state.read_text())
    if data.get("pid"):
        try:
            stat = Path(f"/proc/{data['pid']}/stat").read_text().rsplit(")", 1)[1].split()
            if stat[0] != "Z" and stat[19] == data["start"]:
                return data
        except FileNotFoundError:
            pass
        return {"state": "erreur"}
    return data


def serve(args):
    with log.open("w") as stream:
        try:
            task = subprocess.Popen(args, start_new_session=True, stdin=subprocess.DEVNULL,
                                    stdout=stream, stderr=subprocess.STDOUT)
        except OSError as err:
            print(err, file=stream)
            save({"state": "erreur"})
            return
        start = Path(f"/proc/{task.pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
        save({"state": "démarrage", "pid": task.pid, "start": start})
        code = task.wait()
        print(f"\nProcessus terminé (code {code})", file=stream)
        save({"state": "erreur", "exit_code": code})


if __name__ == "__main__":
    action = sys.argv[1]
    data = current()
    if action == "start":
        serve(sys.argv[2:])
    elif action == "prepare":
        save({"state": "démarrage"})
    elif action == "ready" and data.get("pid"):
        save({**data, "state": "prêt"})
    elif action == "stop" or action == "timeout":
        pid = data.get("pid")
        if pid and pid > 1:
            try:
                os.killpg(pid, signal.SIGTERM)
                for _ in range(30):
                    if not current().get("pid"):
                        break
                    time.sleep(.1)
                else:
                    os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if action == "timeout":
            with log.open("a") as stream:
                print("Délai de démarrage dépassé", file=stream)
            save({"state": "erreur"})
    elif action == "status":
        print(json.dumps(data))
