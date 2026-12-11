#!/usr/bin/env bash
# Install from HelloShard's apt repository, upgrade from it, and opt out.
# Runs as root in a throwaway Ubuntu container (see .github/workflows/ci.yml),
# against a local copy of the repository signed with a throwaway key.
set -euo pipefail
cd "$(dirname "$0")/.."
work="$(mktemp -d)"
export GNUPGHOME="$work/gnupg"
mkdir -m 700 "$GNUPGHOME"

version="$(sed -n 's/^Version: //p' packaging/debian/control)"
newer="$version+test1"

# A newer build, the way a future release would look.
cp -r . "$work/next"
sed -i "s/^Version: .*/Version: $newer/" "$work/next/packaging/debian/control"
bash "$work/next/packaging/build-deb.sh" "$work/next-dist" >/dev/null

gpg --batch --quiet --passphrase '' --quick-generate-key "Test <test@example.invalid>" ed25519 sign never
key="$(gpg --list-keys --with-colons | awk -F: '/^fpr/ {print $10; exit}')"
python3 packaging/apt/build-repo.py "$work/site/apt" "$work/next-dist"/*.deb --key "$key" >/dev/null
gpg --armor --export "$key" > "$work/test-key.asc"
(cd "$work/site" && exec python3 -m http.server 8765 --bind 127.0.0.1 >/dev/null 2>&1) &
server=$!
trap 'kill $server' EXIT
sleep 1

# 1. Installing the package adds the repository and its key.
apt-get install -y --no-install-recommends ./dist/*.deb >/dev/null
sources=/etc/apt/sources.list.d/helloshard.sources
grep -q "^URIs: https://spiderx09.github.io/helloshard-linux/apt$" "$sources"
test -s /usr/share/keyrings/helloshard-archive-keyring.asc

# Point it at the local copy, as if the published site were here.
sed -i "s#https://spiderx09.github.io/helloshard-linux/apt#http://127.0.0.1:8765/apt#" "$sources"
cp "$work/test-key.asc" /usr/share/keyrings/helloshard-archive-keyring.asc

# 2. A normal update finds the newer version and upgrades to it.
apt-get update >/dev/null
apt-get install -y --only-upgrade helloshard-linux >/dev/null
test "$(dpkg-query -W -f '${Version}' helloshard-linux)" = "$newer"
helloshard --version | grep -qF "$version"

# 3. A tampered repository is refused. The upgrade put the real key back, so
#    trust the test key again: the only fault left is the edited file.
cp "$work/test-key.asc" /usr/share/keyrings/helloshard-archive-keyring.asc
sed -i 's/^Label: HelloShard/Label: Tampered/' "$work/site/apt/dists/stable/InRelease"
# Make apt fetch it again: the test server compares times to the second.
touch -d "+1 minute" "$work/site/apt/dists/stable/InRelease"
rm -f /var/lib/apt/lists/127.0.0.1*
output="$(apt-get update 2>&1 || true)"
if ! grep -q "BADSIG" <<<"$output"; then
    printf '%s\n' "$output" >&2
    echo "a tampered repository was accepted" >&2
    exit 1
fi

# 4. Deleting the sources file stops updates, and reinstalling keeps it gone.
rm "$sources"
apt-get install -y --reinstall --allow-downgrades ./dist/*.deb >/dev/null
test ! -e "$sources"

echo "apt repository test passed"
