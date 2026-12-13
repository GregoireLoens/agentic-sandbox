import os
import re
from pathlib import Path

import yaml


class StrictLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node)
            if not isinstance(key, str) or key in result:
                raise ValueError(f"Clé invalide ou dupliquée : {key}")
            result[key] = self.construct_object(value_node, deep=True)
        return result


def load_config(directory=None, *, use_port=True):
    root = Path(__file__).resolve().parent
    directory = directory or root
    defaults = yaml.safe_load((root / "sandbox.example.yaml").read_text())
    path = directory / "sandbox.yaml"
    if path.is_symlink():
        raise ValueError("sandbox.yaml ne doit pas être un lien symbolique")
    data = yaml.load(path.read_text(), Loader=StrictLoader) if path.exists() else {}
    if not isinstance(data, dict):
        raise ValueError("configuration : objet attendu")
    version = data.get("version", 1 if directory == root else 2)
    if type(version) is not int or version not in (1, 2):
        raise ValueError("version : 1 ou 2 attendue")
    if version == 2:
        defaults["version"] = 2
        defaults["preview"]["host_port"] = "auto"
        defaults["dev"] = {"command": [], "ready_timeout_seconds": 30}

    def merge(base, changes, prefix=""):
        if not isinstance(changes, dict):
            raise ValueError(f"{prefix or 'configuration'} : objet attendu")
        for k, v in changes.items():
            field = prefix + k
            if field == "preview.host_port" and version == 2 and type(v) is int:
                base[k] = v
                continue
            if k not in base or type(v) is not type(base[k]):
                raise ValueError(f"{field} : clé inconnue ou type invalide")
            if isinstance(v, dict):
                merge(base[k], v, field + ".")
            else:
                base[k] = v

    merge(defaults, data)
    cfg = defaults
    preview, pw, net = cfg["preview"], cfg["playwright"], cfg["network"]
    if version == 2:
        command = cfg["dev"]["command"]
        if "command" in data.get("dev", {}) and (not command or not all(
                isinstance(s, str) and s.strip() and "\0" not in s for s in command)):
            raise ValueError("dev.command : liste non vide de chaînes non vides attendue")
        if not command:
            del cfg["dev"]["command"]
        if not 1 <= cfg["dev"]["ready_timeout_seconds"] <= 300:
            raise ValueError("dev.ready_timeout_seconds : entier de 1 à 300")
    if use_port and "PORT" in os.environ:
        if not re.fullmatch("[0-9]{1,5}", os.environ["PORT"]):
            raise ValueError("PORT invalide")
        preview["host_port"] = int(os.environ["PORT"])
    for k, v in preview.items():
        if k == "host_port" and v == "auto":
            continue
        if type(v) is not int or not 1024 <= v <= 65535:
            raise ValueError(f"preview.{k} : port invalide")
    for k, v in cfg["resources"].items():
        if v < 1:
            raise ValueError(f"resources.{k} doit être positif")
    if "base_url" not in data.get("playwright", {}):
        pw["base_url"] = f"http://127.0.0.1:{preview['app_port']}"
    if not re.fullmatch(r"http://(?:127\.0\.0\.1|localhost|\[::1\]):"
                        + str(preview["app_port"]) + r"/?", pw["base_url"]):
        raise ValueError("playwright.base_url : boucle locale et preview.app_port requis")
    if not 1 <= pw["workers"] <= 8:
        raise ValueError("playwright.workers : entier de 1 à 8")
    if cfg["opencode"]["storage"] not in ("project", "ephemeral"):
        raise ValueError("opencode.storage : project ou ephemeral")
    if net["mode"] not in ("restricted", "offline"):
        raise ValueError("network.mode : restricted ou offline")
    for host in net["allow_https"]:
        if (not isinstance(host, str) or len(host) > 253 or not re.fullmatch(
                r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host)):
            raise ValueError("network.allow_https : nom DNS exact en minuscules requis")
    if net["mode"] == "offline":
        net["allow_https"] = []
    return cfg
