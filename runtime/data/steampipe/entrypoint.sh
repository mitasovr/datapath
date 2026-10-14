#!/bin/sh
set -eu

if [ "$(id -u)" = 0 ]; then
  chown steampipe:steampipe /home/steampipe/.steampipe/plugins
  exec gosu steampipe "$0" "$@"
fi

: "${STEAMPIPE_DATABASE_PASSWORD:?Missing STEAMPIPE_DATABASE_PASSWORD}"
: "${NDC_DATABASE_PASSWORD:?Missing NDC_DATABASE_PASSWORD}"

mkdir -p "$HOME/.steampipe/config"

while IFS= read -r plugin; do
  [ -n "$plugin" ] || continue
  steampipe plugin install "$plugin"
done < /runtime/plugins.txt

rm -f "$HOME/.steampipe/config"/*.spc

python3 - <<'PY'
import json
import os
from pathlib import Path

connections = json.loads(Path('/runtime/connections.json').read_text())
target = Path.home() / '.steampipe/config'

def resolve(value):
    if isinstance(value, dict) and set(value) == {'$env'}:
        name = value['$env']
        if not os.environ.get(name):
            raise SystemExit(f'Missing required environment variable: {name}')
        return os.environ[name]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    raise SystemExit('Steampipe connection values must be scalar values or $env references')

for connection in connections:
    lines = [
        f'connection {json.dumps(connection["name"])} {{',
        f'  plugin = {json.dumps(connection["plugin"])}',
    ]
    for key, value in sorted(connection.get('config', {}).items()):
        lines.append(f'  {key} = {json.dumps(resolve(value))}')
    lines.append('}')
    path = target / f'{connection["name"]}.spc'
    path.write_text('\n'.join(lines) + '\n')
    path.chmod(0o600)
PY

rm -f /tmp/datapath-ready
steampipe service stop --force >/dev/null 2>&1 || true
steampipe service start --foreground --database-listen network &
service_pid=$!
trap 'kill "$service_pid" 2>/dev/null || true' INT TERM EXIT

sql() {
  psql -X -h 127.0.0.1 -p 9193 -U root -d steampipe -v ON_ERROR_STOP=1 "$@"
}

ready=0
for attempt in $(seq 1 90); do
  if sql -Atc 'select 1' >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
[ "$ready" = 1 ] || { echo 'Steampipe PostgreSQL endpoint did not become ready' >&2; exit 1; }

while IFS= read -r schema; do
  [ -n "$schema" ] || continue
  ready=0
  for attempt in $(seq 1 90); do
    count=$(sql -Atc "select count(*) from information_schema.foreign_tables where foreign_table_schema = '$schema'" 2>/dev/null || true)
    if [ "${count:-0}" -gt 0 ] 2>/dev/null; then
      ready=1
      break
    fi
    sleep 1
  done
  [ "$ready" = 1 ] || { echo "Steampipe schema did not become ready: $schema" >&2; exit 1; }
done < /runtime/ready-schemas.txt

sql -q -f /runtime/bootstrap.sql >/dev/null
sql -q -c "do \$\$ begin if not exists (select 1 from pg_roles where rolname = 'api_reader') then create role api_reader login; end if; end \$\$;" >/dev/null
printf '%s\n' "alter role api_reader password :'ndc_password';" \
  | sql -q -v ndc_password="$NDC_DATABASE_PASSWORD" >/dev/null
sql -q -c 'grant connect on database steampipe to api_reader; grant usage on schema public to api_reader; grant select on all tables in schema public to api_reader;' >/dev/null

hba=$(sql -Atc 'show hba_file')
rule='host steampipe api_reader all scram-sha-256'
if ! grep -Fxq "$rule" "$hba"; then
  printf '\n%s\n' "$rule" >> "$hba"
fi
sql -Atc 'select pg_reload_conf()' >/dev/null

touch /tmp/datapath-ready
echo 'Datapath Steampipe runtime is ready.'
wait "$service_pid"
