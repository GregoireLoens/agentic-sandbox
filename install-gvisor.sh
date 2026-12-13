#!/usr/bin/env bash
# Installation manuelle Linux, d'après https://gvisor.dev/docs/user_guide/install/
set -euo pipefail
arch=$(uname -m)
case "$arch" in
    x86_64|aarch64) ;;
    *) echo "Architecture non prise en charge : $arch" >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cd "$tmp"
url="https://storage.googleapis.com/gvisor/releases/release/latest/$arch"
for file in gvisor.tar.bz2 gvisor.tar.bz2.sha512; do
    curl -fsSLo "$file" "$url/$file"
done
sha512sum -c gvisor.tar.bz2.sha512
sudo tar --no-same-owner -xjf gvisor.tar.bz2 -C /usr/local/bin
sudo /usr/local/bin/runsc install
sudo systemctl reload docker
docker run --rm --runtime=runsc hello-world
