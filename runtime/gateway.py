"""Passerelle sans accès au code ou au stockage OpenCode."""
import asyncio
import ipaddress
import json
import os
import socket
from pathlib import Path

allow = set(json.loads(os.environ["DOMAINS"]))
local = set(json.loads(os.environ["LOCAL_IPS"]))


def public(ip):
    addr = ipaddress.ip_address(ip)
    if addr.version == 6 and addr.ipv4_mapped:
        return public(str(addr.ipv4_mapped))
    # Plages spéciales encore classées globales par certaines versions de Python.
    if addr.version == 4 and any(addr in ipaddress.ip_network(cidr)
                                 for cidr in ("192.0.0.0/24", "192.88.99.0/24")):
        return False
    return (addr.is_global and not addr.is_multicast and not addr.is_reserved
            and not addr.is_loopback and not addr.is_link_local
            and str(addr) not in local)


async def pipe(reader, writer):
    try:
        while chunk := await reader.read(65536):
            writer.write(chunk)
            await writer.drain()
    finally:
        writer.close()


async def relay(reader, writer, proxy):
    remote = None
    try:
        async with asyncio.timeout(15):
            if proxy:
                header = await reader.readuntil(b"\r\n\r\n")
                request = header.split(b"\r\n", 1)[0].decode("ascii").split()
                if len(request) != 3 or request[0] != "CONNECT":
                    raise PermissionError
                host, _, port = request[1].lower().rpartition(":")
                if host not in allow or port != "443":
                    if host and all(c.isalnum() or c in ".-" for c in host):
                        print("Refus :", host[:253], flush=True)
                    raise PermissionError
                infos = await asyncio.get_running_loop().getaddrinfo(
                    host, 443, type=socket.SOCK_STREAM, flags=0)
                ips = [info[4][0] for info in infos]
                if not ips or not all(map(public, ips)):
                    print("Adresse interdite :", host, flush=True)
                    raise PermissionError
                # Le réseau externe est IPv4. Ne jamais résoudre le nom une seconde fois.
                target = next((ip for ip in ips if ":" not in ip), None)
                if not target:
                    raise OSError
                port = 443
            else:
                target, port = cfg["target"], cfg["port"]
            upstream, remote = await asyncio.open_connection(target, port)
            if proxy:
                writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                await writer.drain()
        await asyncio.gather(pipe(reader, remote), pipe(upstream, writer))
    except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError) as err:
        if remote is None:
            status = b"403 Forbidden" if isinstance(err, PermissionError) else b"502 Bad Gateway"
            writer.write(b"HTTP/1.1 " + status + b"\r\nConnection: close\r\n\r\n")
    finally:
        writer.close()
        if remote:
            remote.close()


async def main():
    global cfg
    while not Path("/tmp/ready.json").exists():
        await asyncio.sleep(.05)
    cfg = json.loads(Path("/tmp/ready.json").read_text())
    listeners = [(cfg["external"], 8080, False)]
    if allow:
        listeners.append((cfg["internal"], 3128, True))
    servers = [await asyncio.start_server(
        lambda r, w, p=proxy: relay(r, w, p), ip, port)
        for ip, port, proxy in listeners]
    Path("/tmp/listening").touch()
    await asyncio.gather(*(s.serve_forever() for s in servers))


if __name__ == "__main__":
    asyncio.run(main())
