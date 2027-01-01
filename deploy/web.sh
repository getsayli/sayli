#!/usr/bin/env bash
# Puts the SAYLI website online with nginx. Run as root: bash deploy/web.sh [domain]
# Takes the first free port of the list below, so whatever already runs here is left alone.
# Take it down again: rm /etc/nginx/conf.d/sayli.conf && systemctl reload nginx
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run this as root." >&2; exit 1; }
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONF=/etc/nginx/conf.d/sayli.conf WEB=/var/www/sayli
domain="${1:-}"
[[ "$domain" =~ ^([A-Za-z0-9-]+\.)*[A-Za-z0-9-]*$ ]] || { echo "Not a domain: $domain" >&2; exit 1; }
busy() { ss -Hltn "sport = :$1" | grep . >/dev/null; }
if [ -f "$CONF" ]; then
  port=$(awk '$1=="listen"{print $2+0; exit}' "$CONF")     # keep the port of an earlier run
else
  port=""
  for p in 80 8080 8090 8181 8282 8686 9080 9090; do busy "$p" || { port=$p; break; }; done
  [ -n "$port" ] || { echo "No free port found; nothing was changed." >&2; exit 1; }
fi
if ! command -v nginx >/dev/null; then
  echo "Installing nginx"
  taken=no; ! busy 80 || taken=yes
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq nginx >/dev/null
  # Its sample site wants port 80. Where another program has that port, nginx could not start.
  [ $taken = no ] || rm -f /etc/nginx/sites-enabled/default
elif [ ! -f "$CONF" ] && ! systemctl is-active -q nginx; then
  echo "nginx is installed but switched off, maybe on purpose. Nothing was changed." >&2; exit 1
fi
ip=$(hostname -I | awk '{print $1}')
# Only the website is copied: reports and code stay in the SAYLI folder.
mkdir -p "$WEB"
cp -r "$HERE"/site/. "$WEB"/
chmod -R u=rwX,go=rX "$WEB"
old=""; [ ! -f "$CONF" ] || old=$(cat "$CONF")
cat > "$CONF" <<NGINX
server {
    listen $port;
    server_name $ip${domain:+ $domain www.$domain};
    root $WEB;
    server_tokens off;
    gzip on;
    gzip_types image/svg+xml;
    add_header X-Content-Type-Options nosniff;
    add_header X-Frame-Options DENY;
    add_header Referrer-Policy no-referrer;
    add_header Content-Security-Policy "default-src 'none'; script-src 'unsafe-inline'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:";
    location / { try_files \$uri \$uri/ =404; }
}
NGINX
if ! nginx -t 2>/tmp/sayli-nginx.$$; then
  cat /tmp/sayli-nginx.$$ >&2; rm -f /tmp/sayli-nginx.$$
  if [ -n "$old" ]; then printf '%s\n' "$old" > "$CONF"; else rm -f "$CONF"; fi
  echo "nginx refused the settings; they were taken back out." >&2; exit 1
fi
rm -f /tmp/sayli-nginx.$$
systemctl enable -q nginx
systemctl reload-or-restart nginx
if command -v ufw >/dev/null && ufw status | grep -q '^Status: active'; then ufw allow "$port/tcp" >/dev/null; echo "Firewall: port $port opened"; fi
sleep 1
curl -fsS -o /dev/null -H "Host: $ip" "http://127.0.0.1:$port/" || { echo "nginx runs, but the page does not answer." >&2; exit 1; }
[ "$port" = 80 ] && p="" || p=":$port"
echo "SAYLI is online: http://$ip$p"
