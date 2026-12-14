#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Ubuntu 24.04 VPS Hardening Script for llamaxia (UFW + DOCKER-USER + Fail2ban + SSH + Updates)
# Safe to re-run (idempotent). Review SSH_PORT and PUB_IFACE before executing.
# ==============================================================================

if [[ $EUID -ne 0 ]]; then
   echo "ERROR: Run this script as root (or with sudo)."
   exit 1
fi

# --- Configurable Variables ---
SSH_PORT="${SSH_PORT:-22}"
# Auto-detect the primary public network interface (e.g., eth0, ens3, enp1s0)
PUB_IFACE="${PUB_IFACE:-$(ip route show default | awk '/default/ {print $5; exit}')}"

if [[ -z "$PUB_IFACE" ]]; then
    echo "ERROR: Could not detect default network interface. Set PUB_IFACE manually."
    exit 1
fi

echo "==> Detected public interface: $PUB_IFACE | SSH Port: $SSH_PORT"

# 1. Safety Check: Refuse to disable SSH password auth if no authorized_keys exist
HAS_KEYS=false
for keyfile in /root/.ssh/authorized_keys /home/*/.ssh/authorized_keys; do
    if [[ -s "$keyfile" ]]; then
        HAS_KEYS=true
        break
    fi
done

if [[ "$HAS_KEYS" == "false" ]]; then
    echo "ERROR: No non-empty authorized_keys found for root or any /home/* user."
    echo "Add your SSH public key first so you don't lock yourself out."
    exit 1
fi

# 2. Install UFW, Fail2ban, and Unattended Upgrades
echo "==> Installing ufw, fail2ban, and unattended-upgrades..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq ufw fail2ban unattended-upgrades apt-listchanges

# 3. Enable Automatic Security Updates
echo "==> Configuring unattended-upgrades..."
cat <<'EOF' > /etc/apt/apt.conf.d/20auto-upgrades
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";
EOF
# L-14: the config file alone does not enable the service — enable it
# explicitly so the timer actually runs.
systemctl enable unattended-upgrades

# 4. Harden SSH Daemon (Drop-in file so upgrades don't overwrite)
echo "==> Applying SSH hardening drop-in (/etc/ssh/sshd_config.d/99-hardening.conf)..."
cat <<EOF > /etc/ssh/sshd_config.d/99-hardening.conf
Port ${SSH_PORT}
PermitRootLogin prohibit-password
PasswordAuthentication no
KbdInteractiveAuthentication no
ChallengeResponseAuthentication no
PubkeyAuthentication yes
MaxAuthTries 3
X11Forwarding no
AllowAgentForwarding no
ClientAliveInterval 300
ClientAliveCountMax 2
EOF

sshd -t
systemctl reload ssh

# 5. Configure UFW Defaults & Allow Rules
echo "==> Configuring UFW rules..."
ufw default deny incoming
ufw default allow outgoing

# Allow SSH, HTTP, and HTTPS (for Caddy)
ufw allow "${SSH_PORT}/tcp" comment 'SSH'
ufw allow 80/tcp comment 'HTTP (Caddy ACME/Redirect)'
ufw allow 443/tcp comment 'HTTPS (Caddy)'
ufw allow 443/udp comment 'HTTP/3 QUIC (Caddy)'

# Optional: Uncomment if your Razr Ollama tunnel uses Tailscale or WireGuard on this VPS
# ufw allow in on tailscale0 to any port 11434 proto tcp comment 'Tailscale Ollama'
# ufw allow 51820/udp comment 'WireGuard'

# 6. Prevent Docker from Bypassing UFW via DOCKER-USER Chain
# M-22 (verified Dec 9, 2026 against a real after.rules structure):
# the old version of this step APPENDED a second "*filter" table +
# COMMIT after the file's existing COMMIT, re-declaring
# ":ufw-user-input - [0:0]" — a chain the file already declares.
# A duplicate chain definition in one iptables-restore run is an
# error (or, at best, a flush of the chain that holds the user's own
# `ufw allow` rules), so `ufw reload` would fail — or silently wipe
# user rules — and the Docker-bypass protection would never apply.
# The rules now go INSIDE the file's existing *filter table, before
# its final COMMIT, declaring only the new :DOCKER-USER chain.
# NOTE: this VM has no netfilter, so iptables-restore could not be
# executed here to prove the failure; the live check stays a HIS TAP
# (ufw reload must succeed + `iptables -S DOCKER-USER` shows the
# DROP rule — see the pen-test report's VPS list).
echo "==> Patching /etc/ufw/after.rules for DOCKER-USER isolation..."
AFTER_RULES="/etc/ufw/after.rules"
MARKER="# BEGIN DOCKER-USER HARDENING"

if ! grep -q "$MARKER" "$AFTER_RULES"; then
    python3 - "$AFTER_RULES" "$PUB_IFACE" <<'PYEOF'
import sys
path, iface = sys.argv[1], sys.argv[2]
text = open(path, encoding="utf-8").read()
block = (
    "\n# BEGIN DOCKER-USER HARDENING\n"
    ":DOCKER-USER - [0:0]\n"
    "\n"
    "# Allow internal Docker bridge/container traffic and established connections\n"
    "-A DOCKER-USER -m conntrack --ctstate RELATED,ESTABLISHED -j RETURN\n"
    "-A DOCKER-USER -i br-+ -j RETURN\n"
    "-A DOCKER-USER -i docker0 -j RETURN\n"
    "\n"
    "# Allow public web traffic (80/443) to reach Caddy container\n"
    f"-A DOCKER-USER -i {iface} -p tcp -m multiport --dports 80,443 -j RETURN\n"
    f"-A DOCKER-USER -i {iface} -p udp --dport 443 -j RETURN\n"
    "\n"
    "# Drop all other unsolicited external traffic hitting Docker published ports\n"
    f"-A DOCKER-USER -i {iface} -j DROP\n"
    "-A DOCKER-USER -j RETURN\n"
    "# END DOCKER-USER HARDENING\n"
)
idx = text.rfind("COMMIT")
if idx < 0:
    sys.exit("ERROR: no COMMIT line in %s — refusing to patch" % path)
open(path, "w", encoding="utf-8").write(text[:idx] + block + text[idx:])
print("Inserted DOCKER-USER rules before the final COMMIT in", path)
PYEOF
fi

ufw --force enable
ufw reload
# ufw reload flushes DOCKER-USER; Docker re-adds its own jump rules
# only when the daemon (re)starts, so restart it if it is running —
# otherwise the chain holds our rules but Docker's own entries are
# missing until the next Docker restart.
if systemctl is-active --quiet docker; then
    echo "==> Restarting Docker so it re-adds its DOCKER-USER entries..."
    systemctl restart docker
fi

# 7. Configure Fail2ban (Using systemd journal backend for Ubuntu 24.04)
echo "==> Configuring Fail2ban (/etc/fail2ban/jail.local)..."
cat <<EOF > /etc/fail2ban/jail.local
[DEFAULT]
bantime  = 1h
findtime = 10m
maxretry = 5
backend  = systemd
banaction = ufw

[sshd]
enabled  = true
port     = ${SSH_PORT}
mode     = aggressive
EOF

# L-14: Caddy 401 jail — bans IPs hammering basic-auth on the public
# entry point. The filter matches Caddy's JSON access log
# ({"request":{"remote_ip":"1.2.3.4",...},"status":401,...}); the
# Caddyfile writes that log to /var/log/caddy/access.log inside the
# Caddy container, shared via the caddy_logs Docker volume. On the
# host the file lives under the volume's mountpoint — resolve it with:
#   docker volume inspect crocbot-x_caddy_logs -f '{{ .Mountpoint }}'
# and pass it as CADDY_LOG_PATH if it differs from the default below.
# The jail is only added when the log file (or its directory) exists,
# so a first run before any deploy does not ship a broken jail —
# re-run this script after the first `docker compose up` to enable it.
CADDY_LOG_PATH="${CADDY_LOG_PATH:-/var/lib/docker/volumes/crocbot-x_caddy_logs/_data/access.log}"
cat <<'EOF' > /etc/fail2ban/filter.d/caddy-401.conf
[Definition]
# Caddy JSON access log: 401 responses carry the client IP in
# request.remote_ip and the status later in the same line.
failregex = "remote_ip":"<HOST>".*"status":401
# Caddy's "ts" is a Unix epoch float; fail2ban's Epoch template
# matches the 10-digit seconds part.
datepattern = Epoch
ignoreregex =
EOF

if [[ -d "$(dirname "$CADDY_LOG_PATH")" ]]; then
    touch "$CADDY_LOG_PATH"
    if ! grep -q "^\[caddy-401\]" /etc/fail2ban/jail.local; then
        cat <<EOF >> /etc/fail2ban/jail.local

[caddy-401]
enabled  = true
port     = http,https
filter   = caddy-401
logpath  = ${CADDY_LOG_PATH}
maxretry = 10
findtime = 10m
bantime  = 1h
backend  = auto
EOF
    fi
    echo "==> Caddy 401 jail enabled (logpath ${CADDY_LOG_PATH})."
else
    echo "NOTE: Caddy log directory $(dirname "$CADDY_LOG_PATH") does not exist yet —"
    echo "      the [caddy-401] jail was NOT added. Deploy Crocbot first, then"
    echo "      re-run this script (or set CADDY_LOG_PATH) to enable it."
fi

systemctl enable fail2ban
systemctl restart fail2ban

echo "==> Done! Current UFW and Fail2ban status:"
ufw status verbose
fail2ban-client status sshd
if fail2ban-client status caddy-401 >/dev/null 2>&1; then
    fail2ban-client status caddy-401
fi
