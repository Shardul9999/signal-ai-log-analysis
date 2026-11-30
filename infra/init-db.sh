#!/bin/sh
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --set=app_password="$APP_DB_PASSWORD" <<'SQL'
CREATE ROLE logs_app LOGIN PASSWORD :'app_password';
GRANT CONNECT ON DATABASE logs TO logs_app;
GRANT USAGE ON SCHEMA public TO logs_app;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
SQL
