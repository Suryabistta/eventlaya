#!/usr/bin/env bash
# Adds request timing to the Nginx access log (run as root; safe to re-run).
# Format "eventlaya_timed" = the standard "combined" line + rt=$request_time urt=$upstream_response_time
# uct=$upstream_connect_time, so existing log parsing (status = field 9) keeps working and slow requests show
# where the time went (rt high + urt "-" → never reached Django; urt high → Django was slow).
# A backup of nginx.conf is kept and restored if `nginx -t` fails.
set -euo pipefail

CONF=${NGINX_CONF:-/etc/nginx/nginx.conf}
grep -q 'log_format eventlaya_timed' "$CONF" && { echo "Nginx timed logs already in place."; exit 0; }

BACKUP="$CONF.bak-timedlogs-$(date +%Y%m%d%H%M%S)-$$"
cp "$CONF" "$BACKUP"

python3 - "$CONF" <<'PY'
import re
import sys

path = sys.argv[1]
text = open(path).read()
fmt = ("\tlog_format eventlaya_timed '$remote_addr - $remote_user [$time_local] \"$request\" $status "
       "$body_bytes_sent \"$http_referer\" \"$http_user_agent\" rt=$request_time "
       "urt=$upstream_response_time uct=$upstream_connect_time';\n")
pattern = re.compile(r'(?m)^([ \t]*)access_log\s+/var/log/nginx/access\.log\s*;')
if not pattern.search(text):
    sys.exit('access_log /var/log/nginx/access.log; not found in ' + path)
text = pattern.sub(lambda m: fmt + m.group(1) + 'access_log /var/log/nginx/access.log eventlaya_timed;', text, count=1)
open(path, 'w').write(text)
PY

if nginx -t; then
  systemctl reload nginx
  echo "Nginx access log now records request timing (backup: $BACKUP)"
else
  echo "nginx -t failed; restoring $BACKUP" >&2
  cp "$BACKUP" "$CONF"
  exit 1
fi
