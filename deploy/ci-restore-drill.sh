#!/bin/sh
# Never run against production. Requires the isolated CI metadata service.
set -eu
test "${SQL_AGENT_BACKUP_DRILL:-}" = "1"
test "$PGHOST" = metadata
test "$PGDATABASE" = sqlagent
umask 077
archive="$(mktemp)"
trap 'rm -f "$archive"' EXIT
# Verify the initial automatic backup exists and has a valid archive directory.
set -- /backups/sqlagent-*.dump
test -f "$1"
pg_restore --list "$1" >/dev/null
# Fresh backup after CI wrote a test account; restore to a new database.
pg_dump --format=custom --no-owner --no-acl --file="$archive"
createdb sqlagent_restore_ci
pg_restore --exit-on-error --no-owner --no-acl --dbname=sqlagent_restore_ci "$archive"
test "$(psql -X -At -d sqlagent_restore_ci -c "SELECT count(*) FROM users WHERE username='smoketest'")" = "1"
test "$(psql -X -At -d sqlagent_restore_ci -c "SELECT count(*) FROM user_connections")" -ge 1
printf '%s\n' "Disposable metadata backup and restore drill passed"
