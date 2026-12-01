#!/bin/sh
# Debian 13 / Orange Pi: local PostgreSQL for the tutor, without changing its app.
set -eu
umask 077
[ "$(id -u)" = 0 ] || { echo 'Run this installer with sudo.' >&2; exit 1; }
script_dir=$(CDPATH= cd "$(dirname "$0")" && pwd)
[ -f "$script_dir/create-drawing-database.sh" ] || { echo 'Keep create-drawing-database.sh beside this installer.' >&2; exit 1; }
id orangepi >/dev/null
log=/var/log/orangepi-tutor-postgres-install.log
touch "$log"
chmod 0600 "$log"
echo 'POSTGRES_STAGE: Updating Debian package indexes'
if ! DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=2 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30 update >>"$log" 2>&1; then
    echo "Package index update failed; see $log" >&2; exit 1
fi
echo 'POSTGRES_STAGE: Installing PostgreSQL 17 and client tools'
if ! DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends postgresql-17 postgresql-client-17 openssl >>"$log" 2>&1; then
    echo "Package installation failed; see $log" >&2; exit 1
fi
config=/etc/postgresql/17/main
[ -f "$config/postgresql.conf" ] || pg_createcluster 17 main
[ -f "$config/postgresql.conf" ] || { echo 'PostgreSQL cluster was not created.' >&2; exit 1; }
backup=/var/backups/orangepi-tutor-postgresql/config-$(date +%Y%m%d-%H%M%S)
install -d -m 0700 "$backup"
cp -p "$config/postgresql.conf" "$config/pg_hba.conf" "$config/pg_ident.conf" "$backup/"
if [ -f "$config/conf.d/orangepi-tutor.conf" ]; then cp -p "$config/conf.d/orangepi-tutor.conf" "$backup/"; fi
install -d -o postgres -g postgres -m 0755 "$config/conf.d"
cat >"$config/conf.d/orangepi-tutor.conf" <<'CONF'
# Keep this device database on loopback; remote administration uses SSH.
listen_addresses = '127.0.0.1,::1'
port = 5432
password_encryption = 'scram-sha-256'
max_connections = 30
shared_buffers = '128MB'
work_mem = '4MB'
maintenance_work_mem = '64MB'
CONF
chown postgres:postgres "$config/conf.d/orangepi-tutor.conf"
chmod 0644 "$config/conf.d/orangepi-tutor.conf"
scratch=$(mktemp -d /run/tutor-postgres.XXXXXXXX)
trap 'rm -rf "$scratch"' EXIT HUP INT TERM
# Replace only our own marked blocks and preserve Debian's administrative rules.
cat >"$scratch/hba" <<'HBA'
# BEGIN ORANGEPI TUTOR
local ai_tutor,drawing_guide postgres peer
local ai_tutor,drawing_guide tutor_app peer map=orangepi_tutor
local ai_tutor,drawing_guide all reject
local all tutor_app reject
host ai_tutor,drawing_guide tutor_app 127.0.0.1/32 scram-sha-256
host ai_tutor,drawing_guide tutor_app ::1/128 scram-sha-256
host ai_tutor,drawing_guide all 127.0.0.1/32 reject
host ai_tutor,drawing_guide all ::1/128 reject
host all tutor_app 127.0.0.1/32 reject
host all tutor_app ::1/128 reject
# END ORANGEPI TUTOR
HBA
awk '/^# BEGIN ORANGEPI TUTOR$/{skip=1;next} /^# END ORANGEPI TUTOR$/{skip=0;next} !skip{print}' "$config/pg_hba.conf" >>"$scratch/hba"
cat >"$scratch/ident" <<'IDENT'
# BEGIN ORANGEPI TUTOR
orangepi_tutor orangepi tutor_app
# END ORANGEPI TUTOR
IDENT
awk '/^# BEGIN ORANGEPI TUTOR$/{skip=1;next} /^# END ORANGEPI TUTOR$/{skip=0;next} !skip{print}' "$config/pg_ident.conf" >>"$scratch/ident"
install -o postgres -g postgres -m 0640 "$scratch/hba" "$config/pg_hba.conf"
install -o postgres -g postgres -m 0640 "$scratch/ident" "$config/pg_ident.conf"
echo auto >"$config/start.conf"
systemctl enable postgresql >/dev/null
pg_ctlcluster 17 main restart
echo 'POSTGRES_STAGE: Creating dedicated application role and database'
cd /tmp
runuser -u postgres -- psql -X -v ON_ERROR_STOP=1 -d postgres <<'SQL'
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'tutor_app') THEN
        CREATE ROLE tutor_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
    END IF;
END $$;
ALTER ROLE tutor_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
SELECT 'CREATE DATABASE ai_tutor OWNER tutor_app'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'ai_tutor')
\gexec
ALTER DATABASE ai_tutor OWNER TO tutor_app;
REVOKE ALL ON DATABASE ai_tutor FROM PUBLIC;
SQL
runuser -u postgres -- psql -X -v ON_ERROR_STOP=1 -d ai_tutor <<'SQL'
CREATE SCHEMA IF NOT EXISTS app AUTHORIZATION tutor_app;
ALTER SCHEMA app OWNER TO tutor_app;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER ROLE tutor_app IN DATABASE ai_tutor SET search_path = app, public;
SQL
install -d -o root -g root -m 0700 /etc/orangepi-tutor
credentials=/etc/orangepi-tutor/database.env
if [ -f "$credentials" ]; then
    cp -p "$credentials" "$backup/"
    database_password=$(sed -n 's/^PGPASSWORD=//p' "$credentials")
    # Installer-owned hex credential only; do not execute configuration as shell.
    case "$database_password" in ''|*[!0-9a-f]*) echo 'Invalid saved database credential; refusing to rotate it.' >&2; exit 1;; esac
else
    database_password=$(openssl rand -hex 32)
fi
# psql hashes the password client-side; neither plaintext nor a verifier is put
# into process arguments, SQL files, shell tracing or normal server query logs.
printf '%s\n%s\n' "$database_password" "$database_password" |
    runuser -u postgres -- psql -X -q -v ON_ERROR_STOP=1 -d postgres -c '\password tutor_app' >/dev/null
cat >"$scratch/database.env" <<EOF
PGHOST=127.0.0.1
PGPORT=5432
PGDATABASE=ai_tutor
PGUSER=tutor_app
PGPASSWORD=$database_password
EOF
install -o root -g root -m 0600 "$scratch/database.env" "$credentials"
# Verify password authentication using a temporary private passfile.
printf '127.0.0.1:5432:ai_tutor:tutor_app:%s\n' "$database_password" >"$scratch/pgpass"
unset database_password
chmod 0711 "$scratch"
chown orangepi:orangepi "$scratch/pgpass"
chmod 0600 "$scratch/pgpass"
echo 'POSTGRES_STAGE: Verifying authentication and database writes'
runuser -u orangepi -- env PGPASSFILE="$scratch/pgpass" psql -X -w -h 127.0.0.1 -U tutor_app -d ai_tutor -v ON_ERROR_STOP=1 -c 'SELECT current_database(), current_user;'
runuser -u orangepi -- psql -X -w -h /var/run/postgresql -U tutor_app -d ai_tutor -v ON_ERROR_STOP=1 <<'SQL'
BEGIN;
CREATE TABLE app.installation_check (value integer NOT NULL);
INSERT INTO app.installation_check VALUES (42);
SELECT value AS successful_write_read FROM app.installation_check;
ROLLBACK;
SQL
runuser -u postgres -- psql -X -w -d ai_tutor -v ON_ERROR_STOP=1 <<'SQL'
SELECT version();
SELECT name, setting FROM pg_settings WHERE name IN ('listen_addresses', 'port', 'password_encryption', 'max_connections');
SELECT count(*) AS hba_errors FROM pg_hba_file_rules WHERE error IS NOT NULL;
SELECT count(*) AS ident_errors FROM pg_ident_file_mappings WHERE error IS NOT NULL;
SQL
pg_isready -h 127.0.0.1 -p 5432 -d ai_tutor
systemctl is-active postgresql@17-main
sh "$script_dir/create-drawing-database.sh"
echo 'POSTGRES_STAGE: PostgreSQL installation and connection checks complete'
