#!/usr/bin/env bash
# Masks sign-in tokens in the Nginx access log (run as root after enable_timed_logs.sh; safe to re-run):
# "/ws/chat/?token=eyJ..." is logged as "/ws/chat/?token=[hidden]", in the request and the referer.
# A backup of nginx.conf is kept and restored if `nginx -t` fails.
set -euo pipefail

CONF=${NGINX_CONF:-/etc/nginx/nginx.conf}
grep -q 'eventlaya_safe_request' "$CONF" && { echo "Nginx log redaction already in place."; exit 0; }

BACKUP="$CONF.bak-redaction-$(date +%Y%m%d%H%M%S)-$$"
cp "$CONF" "$BACKUP"

python3 - "$CONF" <<'PY'
import re
import sys

path = sys.argv[1]
text = open(path).read()
m = re.search(r"(?m)^[ \t]*log_format eventlaya_timed '[^']*';\n", text)
if not m or '"$request"' not in m[0] or '"$http_referer"' not in m[0]:
    sys.exit('log_format eventlaya_timed not found in ' + path + ' (run enable_timed_logs.sh first)')
maps = ''.join(
    f'\tmap ${source} ${name} {{\n'
    f'\t\tdefault ${source};\n'
    f'\t\t"~*^(?<{p}_a>.*[?&][a-z_]*token=)[^& ]+(?<{p}_b>.*)$" "${p}_a[hidden]${p}_b";\n'
    '\t}\n'
    for source, name, p in (('request', 'eventlaya_safe_request', 'evq'), ('http_referer', 'eventlaya_safe_referer', 'evr')))
line = m[0].replace('"$request"', '"$eventlaya_safe_request"').replace('"$http_referer"', '"$eventlaya_safe_referer"')
open(path, 'w').write(text[:m.start()] + maps + line + text[m.end():])
PY

if nginx -t; then
  systemctl reload nginx
  echo "Nginx access log now masks tokens (backup: $BACKUP)"
else
  echo "nginx -t failed; restoring $BACKUP" >&2
  cp "$BACKUP" "$CONF"
  exit 1
fi
