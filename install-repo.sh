#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Configures the official MutaraOS APT repository on Ubuntu 22.04+ / MutaraOS
set -euo pipefail

REPO_URL="${MUTARA_APT_URL:-https://muktiaji13.github.io/mutara-apt-repo}"
KEYRING_DEST="/usr/share/keyrings/mutara-archive-keyring.gpg"
LIST_DEST="/etc/apt/sources.list.d/mutara.list"

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  echo "Please run as root (e.g. curl -4fsSL ${REPO_URL}/install-repo.sh | sudo bash)." >&2
  exit 1
fi

install -d -m 0755 /usr/share/keyrings /etc/apt/sources.list.d
curl -4fsSL "${REPO_URL}/mutara-archive-keyring.gpg" -o "${KEYRING_DEST}"
chmod 0644 "${KEYRING_DEST}"

cat > "${LIST_DEST}" <<EOF
deb [arch=amd64 signed-by=${KEYRING_DEST}] ${REPO_URL} stable main
EOF
chmod 0644 "${LIST_DEST}"

apt-get update
echo "[Mutara APT] Repository configured cleanly (${REPO_URL})."
