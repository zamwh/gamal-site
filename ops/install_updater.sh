#!/bin/bash
# One time, on the server:   sudo bash /home/ubuntu/gamal/ops/install_updater.sh
# Puts the safe updater in place (every minute), and turns off the old plain «git pull» so the two never fight.
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
DATA="$REPO/data"; mkdir -p "$DATA"
STAMP=$(date +%Y%m%d-%H%M%S)
echo "المجلد: $REPO"
# 1) the old puller: crontab lines that pull this folder
for U in root $(stat -c %U "$REPO"); do
  OLD=$(crontab -u "$U" -l 2>/dev/null) || continue
  echo "$OLD" > "$DATA/crontab-$U-$STAMP.bak"
  # only lines about THIS site (its folder or the word gamal): other projects on the server are never touched
  NEW=$(echo "$OLD" | awk -v r="$REPO" '{ l=tolower($0); if ((index($0, r) || index(l, "gamal")) && (l ~ /git .*(pull|fetch|reset)/ || l ~ /(pull|update)[^ ]*\.sh/) && l !~ /safe_update/) next; print }')
  if [ "$OLD" != "$NEW" ]; then echo "$NEW" | crontab -u "$U" - && echo "✔ أوقفت السحب القديم في جدول $U (نسخة محفوظة)"; fi
done
# 2) the old puller: services / timers that run git pull on this folder
for F in /etc/systemd/system/*.service; do
  N=$(basename "$F" .service); [ "$N" = "gamal-site" ] && continue
  if grep -q -E "git .*pull|pull.*\.sh" "$F" 2>/dev/null && grep -q -i -E "gamal|$REPO" "$F" 2>/dev/null; then
    systemctl disable --now "$N.timer" "$N.service" >/dev/null 2>&1; echo "✔ أوقفت $N"
  fi
done
for P in $(pgrep -f "gamal.*(git pull|pull)" 2>/dev/null); do [ "$P" != "$$" ] && kill "$P" 2>/dev/null && echo "✔ أوقفت عملية سحب قديمة ($P)"; done
# 3) the safe updater, every minute
cat > /etc/cron.d/gamal-update <<EOF
* * * * * root /usr/bin/python3 $REPO/ops/safe_update.py >/dev/null 2>&1
EOF
chmod 644 /etc/cron.d/gamal-update
systemctl restart cron 2>/dev/null || service cron restart 2>/dev/null
# 4) first run now
/usr/bin/python3 "$REPO/ops/safe_update.py"
echo
echo "✅ التحديث الآمن شغّال: كل دقيقة يفحص، يجرّب التحديث على جنب، وما يركّبه إلا إذا نجح، ويرجع تلقائياً لو تعطل الموقع."
tail -3 "$DATA/update.log" 2>/dev/null
