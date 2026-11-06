#!/usr/bin/env bash
set -euo pipefail
export PGPASSWORD="${POSTGRES_PASSWORD:?}"
psql --no-psqlrc --set=ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
    --set=app_password="${RAG_APP_PASSWORD:?}" \
    --set=worker_password="${RAG_WORKER_PASSWORD:?}" \
    --set=migrator_password="${RAG_MIGRATOR_PASSWORD:?}" --set=db_name="$POSTGRES_DB" <<'SQL'
SELECT 'CREATE ROLE rag_app LOGIN' WHERE NOT EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname = 'rag_app'
) \gexec
SELECT 'CREATE ROLE rag_migrator LOGIN' WHERE NOT EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname = 'rag_migrator'
) \gexec
SELECT 'CREATE ROLE rag_worker LOGIN' WHERE NOT EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname = 'rag_worker'
) \gexec
ALTER ROLE rag_app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
    NOINHERIT PASSWORD :'app_password';
ALTER ROLE rag_migrator WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
    NOINHERIT PASSWORD :'migrator_password';
ALTER ROLE rag_worker WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
    NOINHERIT PASSWORD :'worker_password';
REVOKE ALL ON DATABASE :"db_name" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db_name" TO rag_app, rag_migrator, rag_worker;
GRANT CREATE ON DATABASE :"db_name" TO rag_migrator;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO rag_migrator;
GRANT USAGE ON SCHEMA public TO rag_app, rag_worker;
SQL
