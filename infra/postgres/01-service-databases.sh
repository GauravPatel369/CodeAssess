#!/bin/sh
# Runs once, on the Postgres container's first boot (docker-entrypoint-initdb.d).
#
# One database per service, each owned by its own login, and PUBLIC stripped
# of CONNECT. So the submission service's login cannot even open the auth
# database: "a service owns its data" is enforced by Postgres, not by
# convention. Production would put each on its own server; locally they share
# one to keep the laptop alive.
set -eu

for svc in auth question submission assessment rating ai room; do
  role="codeassess_${svc}"
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<SQL
CREATE ROLE ${role} LOGIN PASSWORD '${role}';
CREATE DATABASE ${role} OWNER ${role};
REVOKE ALL ON DATABASE ${role} FROM PUBLIC;
SQL
done
