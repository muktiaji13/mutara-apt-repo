# MutaraOS Official APT Repository

Signed APT repository serving native Jammy-compatible (`amd64`, `GLIBC <= 2.35`) packages for MutaraOS and Ubuntu 22.04+ derivatives.

## Quick Setup

```bash
curl -4fsSL https://muktiaji13.github.io/mutara-apt-repo/install-repo.sh | sudo bash
sudo apt update
sudo apt install mutara-app-center mutara-control-center
```

## Included Packages

- `mutara-control-center` - Native GTK4 Control Center & System Tuner
- `mutara-app-center` - Unified GTK4 App Center
- `mutara-remote` - Native GTK4 Remote Desktop Client & Host
- `mutara-files` - Optional lightweight GTK4 File Manager
- `mutara-pterodactyl` - On-Demand Local Pterodactyl Controller
- `rust-gravity` - Lightweight UI for Google Antigravity CLI
