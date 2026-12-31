#!/bin/sh
# Back up only SQL Agent metadata, never connected user databases.
set -eu
umask 077
mkdir -p /backups
backup() {
  timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
  file="/backups/sqlagent-${timestamp}.dump"
  tmp="$(mktemp /backups/.sqlagent-XXXXXX)"
  if pg_dump --format=custom --no-owner --no-acl --file="$tmp" && pg_restore --list "$tmp" >/dev/null; then
    mv "$tmp" "$file"
    find /backups -maxdepth 1 -name 'sqlagent-????????T??????Z.dump' -type f -mtime +14 -exec rm -f {} \;
    printf '{"event":"metadata_backup_completed","timestamp":"%s"}\n' "$timestamp"
  else
    rm -f "$tmp"
    printf '{"event":"metadata_backup_failed","timestamp":"%s"}\n' "$timestamp" >&2
    return 1
  fi
}
while true; do
  if backup; then sleep 86400; else sleep 300; fi
done
