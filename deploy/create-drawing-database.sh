#!/bin/sh
# Add the drawing guide database to the existing local PostgreSQL installation.
set -eu
umask 077
[ "$(id -u)" = 0 ] || { echo 'Run this command with sudo.' >&2; exit 1; }
config=/etc/postgresql/17/main
credentials=/etc/orangepi-tutor/database.env
[ -f "$credentials" ] && [ -f "$config/pg_hba.conf" ] || {
    echo 'Install and configure PostgreSQL with deploy/install-postgres.sh first.' >&2
    exit 1
}
grep -q '^# BEGIN ORANGEPI TUTOR$' "$config/pg_hba.conf" || {
    echo 'Tutor authentication block is missing; refusing to modify unrelated rules.' >&2
    exit 1
}
backup=/var/backups/orangepi-tutor-postgresql/drawing-guide-$(date +%Y%m%d-%H%M%S)
install -d -m 0700 "$backup"
cp -p "$config/pg_hba.conf" "$backup/"
scratch=$(mktemp -d /run/drawing-postgres.XXXXXXXX)
trap 'rm -rf "$scratch"' EXIT HUP INT TERM
cd /tmp
runuser -u postgres -- psql -X -v ON_ERROR_STOP=1 -d postgres <<'SQL'
SELECT 'CREATE DATABASE drawing_guide OWNER tutor_app'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'drawing_guide')
\gexec
REVOKE ALL ON DATABASE drawing_guide FROM PUBLIC;
SQL
runuser -u postgres -- psql -X -v ON_ERROR_STOP=1 -d drawing_guide <<'SQL'
CREATE SCHEMA IF NOT EXISTS drawings AUTHORIZATION tutor_app;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER ROLE tutor_app IN DATABASE drawing_guide SET search_path = drawings, public;
SQL
# Preserve the existing peer map and password rules, adding just the new DB.
sed '/^# BEGIN ORANGEPI TUTOR$/,/^# END ORANGEPI TUTOR$/s/ai_tutor[[:space:]]/ai_tutor,drawing_guide /' "$config/pg_hba.conf" >"$scratch/hba"
install -o postgres -g postgres -m 0640 "$scratch/hba" "$config/pg_hba.conf"
pg_ctlcluster 17 main reload
sed 's/^PGDATABASE=ai_tutor$/PGDATABASE=drawing_guide/' "$credentials" >"$scratch/drawing.env"
install -o root -g root -m 0600 "$scratch/drawing.env" /etc/orangepi-tutor/drawing-guide-database.env
database_password=$(sed -n 's/^PGPASSWORD=//p' "$credentials")
printf '127.0.0.1:5432:drawing_guide:tutor_app:%s\n' "$database_password" >"$scratch/pgpass"
unset database_password
chmod 0711 "$scratch"
chown orangepi:orangepi "$scratch/pgpass"
chmod 0600 "$scratch/pgpass"
runuser -u orangepi -- env PGPASSFILE="$scratch/pgpass" psql -X -w -h 127.0.0.1 -U tutor_app -d drawing_guide -v ON_ERROR_STOP=1 -c 'SELECT current_database(), current_user;'
runuser -u orangepi -- psql -X -w -h /var/run/postgresql -U tutor_app -d drawing_guide -v ON_ERROR_STOP=1 <<'SQL'
SHOW search_path;
SELECT schema_name, schema_owner FROM information_schema.schemata WHERE schema_name = 'drawings';
BEGIN;
CREATE TABLE drawings.__installation_check (value integer NOT NULL);
INSERT INTO drawings.__installation_check VALUES (42);
SELECT value AS successful_write_read FROM drawings.__installation_check;
ROLLBACK;
SQL
runuser -u postgres -- psql -X -d postgres -v ON_ERROR_STOP=1 -c 'SELECT count(*) AS hba_errors FROM pg_hba_file_rules WHERE error IS NOT NULL;'
echo 'drawing_guide database and drawings schema are ready.'
