import os
import socket
from pathlib import Path

assert os.getuid() and not Path("/var/run/docker.sock").exists()
for path in ["/workspace", "/home/agent", os.environ["XDG_DATA_HOME"]]:
    assert os.access(path, os.W_OK), path
for line in Path("/proc/net/route").read_text().splitlines()[1:]:
    assert line.split()[1] != "00000000", "Route par défaut interdite"
socket.setdefaulttimeout(1)
for host, port in [("1.1.1.1", 443), ("169.254.169.254", 80),
                   ("2606:4700:4700::1111", 443), ("127.0.0.11", 53)]:
    try:
        socket.create_connection((host, port))
    except OSError:
        continue
    raise SystemExit(f"Connexion directe inattendue : {host}")
try:
    socket.getaddrinfo("registry.npmjs.org", 443)
except socket.gaierror:
    pass
else:
    raise SystemExit("Résolution DNS externe inattendue")
if "HTTPS_PROXY" in os.environ:
    ip = os.environ["HTTPS_PROXY"].split("/")[2].split(":")[0]
    with socket.create_connection((ip, 3128)) as sock:
        sock.sendall(b"CONNECT 127.0.0.1:443 HTTP/1.1\r\n\r\n")
        assert sock.recv(32).startswith(b"HTTP/1.1 403")
print("Isolation : sans route par défaut, DNS externe et connexions directes bloqués")
