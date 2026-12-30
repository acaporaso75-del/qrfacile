#!/usr/bin/env bash
set -euo pipefail

umask 077

usage() {
  cat <<'EOF'
Usage: deploy_staging.sh --sha SHA --root PATH --service UNIT --port PORT --environment staging

Creates and verifies a fresh database/filesystem backup, builds an isolated
release from SHA, swaps only the requested application root, verifies /healthz,
and automatically restores the previous release if any post-swap check fails.
Before the backup and again before the swap, it stops without touching the
service unless the running service is the release installed in PATH.
The main process must not redirect Python, templates, static files or uploads
outside the layout that this script swaps. Requires system python3 on Linux.
EOF
}

die() {
  printf 'DEPLOY_ERROR %s\n' "$*" >&2
  exit 1
}

staging_root() {
  local physical logical
  [[ "$1" == /* && -d "$1" ]] || die "--root deve indicare una directory assoluta esistente"
  physical="$(realpath -e -- "$1")" || die "directory staging non risolvibile"
  logical="$(realpath -s -- "$1")" || die "percorso staging non valido"
  [[ "$physical" != "/" && "$physical" == "$logical" ]] || die "directory staging radice o collegata simbolicamente"
  printf '%s\n' "$physical"
}

release_healthy() {
  "$root/venv/bin/python" "$root/scripts/verify_release_health.py" \
    --url "http://127.0.0.1:${port}/healthz" \
    --expected-environment "$environment" --expected-release "$1"
}

wait_for_release() {
  local attempt
  for ((attempt=0; attempt<30; attempt++)); do
    if release_healthy "$1"; then return 0; fi
    sleep 1
  done
  return 1
}

refuse_rollback_source() {
  die "$1. Servizio e cartella attiva non sono stati toccati. $2, poi rilancia lo script"
}

runtime_paths_match() {
  # Never echo command lines or environment values. Read only the service's
  # MainPID, without importing code from the application or its virtualenv.
  python3 -I -S -B - "$root" "/proc/$1" <<'PY'
import os
from pathlib import Path
import shlex
import sys

root, process = sys.argv[1], Path(sys.argv[2])


def fields(name):
    with (process / name).open("rb") as stream:
        data = stream.read(2097153)
    if not data or len(data) > 2097152 or not data.endswith(b"\0"):
        raise ValueError
    return [os.fsdecode(item) for item in data[:-1].split(b"\0")]


def check_args(args):
    values = iter(args)
    for arg in values:
        key, sep, value = arg.partition("=")
        if key not in ("--pythonpath", "--app-dir", "--chdir"):
            continue
        if not sep:
            value = next(values, "")
        if value.rstrip("/") != root:
            raise ValueError


def verify():
    args = fields("cmdline")
    if not args[0]:
        raise ValueError
    check_args(args[1:])
    paths = {"APP_ROOT": root, "STATIC_DIR": root + "/static",
             "TEMPLATES_DIR": root + "/templates", "UPLOADS_DIR": root + "/uploads"}
    for item in fields("environ"):
        key, sep, value = item.partition("=")
        if not sep:
            raise ValueError
        if key in paths and value.rstrip("/") != paths[key]:
            raise ValueError
        if key == "APP_ENV" and value != "staging":
            raise ValueError
        if key == "PYTHONPATH" and value:
            if any(part.rstrip("/") != root for part in value.split(":")):
                raise ValueError
        if key == "GUNICORN_CMD_ARGS":
            check_args(shlex.split(value))


try:
    verify()
except (OSError, ValueError):
    sys.exit(1)
PY
}

# The rollback puts back $root at $old_sha: check that this is what is running.
# Call it only before the cutover trap, so that a refusal never stops the service.
require_rollback_source() {
  local pid cwd current changes final_pid
  current="$(as_repo_owner git -C "$root" rev-parse HEAD)" || die "SHA installato non leggibile in $root"
  [[ "$current" == "$old_sha" ]] || refuse_rollback_source \
    "la versione in $root è cambiata durante la preparazione: era $old_sha, ora è $current" \
    "Controlla chi altro sta lavorando sullo staging"

  # Empty stdout alone does not mean clean: an unreadable index also prints
  # nothing there. A warning can mean Git could not enumerate a directory.
  changes="$(as_repo_owner git --no-optional-locks -C "$root" status --porcelain=v1 --untracked-files=normal 2>&1)" || \
    refuse_rollback_source "stato del checkout staging non verificabile in $root" \
      "Controlla i permessi di lettura dell'indice e della cartella per l'utente del repository"
  [[ -z "$changes" ]] || refuse_rollback_source "checkout staging non pulito o verifica incompleta in $root" \
    "Esamina le modifiche locali e gli eventuali avvisi di Git"

  pid="$(systemctl show --property=MainPID --value "$service")" || die "stato di $service non leggibile"
  [[ "$pid" =~ ^[1-9][0-9]*$ ]] || refuse_rollback_source \
    "$service non è attivo, quindi la versione di ritorno non è verificabile" \
    "Avvialo con 'systemctl start $service'; se non parte, rimetti prima in $root l'ultima versione funzionante"

  # A matching directory alone cannot rule out command-line or environment overrides.
  cwd="$(readlink -- "/proc/$pid/cwd")" || refuse_rollback_source \
    "la cartella del processo $pid di $service non è leggibile" \
    "Controlla con 'systemctl status $service' che il servizio resti attivo"
  if [[ "$cwd" != "$root" ]]; then
    if [[ ! -d "$cwd" || -d "$cwd/qrfacile_app" ]]; then
      refuse_rollback_source "$service lavora in $cwd e non in $root" \
        "Controlla 'systemctl show -p WorkingDirectory,DropInPaths $service'. Prima porta $root alla versione in uso, per non rimettere codice vecchio; poi togli il drop-in che cambia cartella o QRFACILE_RELEASE_SHA, esegui 'systemctl daemon-reload' e riavvia il servizio"
    fi
    # The unit is not in this repository and may use absolute paths instead.
    printf 'DEPLOY_AVVISO %s lavora in %s: vale solo la versione dichiarata da /healthz\n' "$service" "$cwd" >&2
  fi

  runtime_paths_match "$pid" || refuse_rollback_source \
    "percorsi del processo di $service diversi o non verificabili" \
    "Verifica configurazione e percorsi effettivi prima di pianificare lo scambio"
  release_healthy "$old_sha" || refuse_rollback_source \
    "/healthz sulla porta $port non conferma la versione installata $old_sha" \
    "Se dichiara un'altra versione, allinea $root e QRFACILE_RELEASE_SHA e riavvia; se non risponde o dà errore, ripara prima il servizio"
  final_pid="$(systemctl show --property=MainPID --value "$service")" || die "stato di $service non leggibile"
  [[ "$final_pid" == "$pid" ]] || refuse_rollback_source \
    "processo di $service cambiato durante la verifica dei percorsi" \
    "Attendi che il servizio sia stabile"
}

# Keep configuration fingerprints in this shell only, never in the log.
# The active file is ignored by git and can change during the build.
env_digest() {
  [[ -f "$1/.env" && ! -L "$1/.env" ]] || return 1
  sha256sum < "$1/.env"
}

environment_matches() {
  local actual
  actual="$(env_digest "$1")" || return 1
  [[ -n "$actual" && "$actual" == "$2" ]]
}

prepared_environments_match() {
  environment_matches "$root" "$old_env_sha" &&
    environment_matches "$candidate" "$candidate_env_sha"
}

restore_after_cutover_failure() {
  local rc=$1
  trap - EXIT
  printf 'ROLLBACK_BEGIN target=%s previous=%s\n' "$sha" "$old_sha" >&2
  # The paths show which atomic renames completed, including on interruption.
  if [[ -d "$rollback" ]]; then
    if [[ -d "$root" ]]; then
      systemctl stop "$service" || die "rollback: arresto candidato fallito"
      mv -T -- "$root" "$failed" || die "rollback: conservazione candidato fallita"
    fi
    mv -T -- "$rollback" "$root" || die "rollback: ripristino directory fallito"
  fi
  systemctl start "$service" || die "rollback: riavvio servizio fallito"
  wait_for_release "$old_sha" || die "rollback: verifica release precedente fallita"
  printf 'ROLLBACK_OK previous=%s\n' "$old_sha" >&2
  exit "$rc"
}

activate_candidate() (
  local persistent
  [[ ! -e "$rollback" && ! -L "$rollback" && ! -e "$failed" && ! -L "$failed" ]] || die "destinazione rollback occupata"
  prepared_environments_match || refuse_rollback_source \
    "configurazione di staging cambiata durante la preparazione" \
    "Verifica la configurazione attiva e prepara una nuova copia"
  trap 'restore_after_cutover_failure "$?"' EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  systemctl stop "$service"
  # Copy the final state while the staging service cannot write to these paths.
  for persistent in uploads logs invoices qr; do
    rm -rf -- "${candidate:?}/${persistent:?}"
    if [[ -e "$root/$persistent" || -L "$root/$persistent" ]]; then
      cp -a -- "$root/$persistent" "$candidate/$persistent"
    fi
  done
  prepared_environments_match || die "configurazione di staging cambiata durante l'arresto"
  mv -T -- "$root" "$rollback"
  mv -T -- "$candidate" "$root"
  systemctl start "$service"
  wait_for_release "$sha" || die "health check non superato entro 30 secondi"
  trap - EXIT
)

# The cutover fixture sources the functions above without running a deployment.
if [[ ${BASH_SOURCE[0]} != "$0" ]]; then return 0; fi

sha=""
root=""
service=""
port=""
environment=""
while (( $# )); do
  case "$1" in
    --sha) sha="${2:-}"; shift 2 ;;
    --root) root="${2:-}"; shift 2 ;;
    --service) service="${2:-}"; shift 2 ;;
    --port) port="${2:-}"; shift 2 ;;
    --environment) environment="${2:-}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) die "argomento sconosciuto: $1" ;;
  esac
done

[[ ${EUID} -eq 0 ]] || die "eseguire come root"
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || die "--sha deve essere uno SHA Git completo"
[[ "$service" =~ ^[A-Za-z0-9_.@-]+\.service$ ]] || die "--service non valido"
if [[ ! "$port" =~ ^[0-9]+$ ]] || (( port < 1 || port > 65535 )); then
  die "--port non valida"
fi
[[ "$environment" == "staging" ]] || die "questo script accetta esclusivamente --environment staging"

root="$(staging_root "$root")"
parent="$(dirname "$root")"
name="$(basename "$root")"
exec 9>>"$parent/.${name}.deploy.lock"
flock -n 9 || die "deploy già in corso per $root"
[[ -d "$root/.git" ]] || die "repository Git assente in $root"
[[ -f "$root/.env" ]] || die ".env staging assente"
[[ -x "$root/venv/bin/python" ]] || die "virtualenv staging assente"
command -v git >/dev/null || die "git assente"
command -v runuser >/dev/null || die "runuser assente"
command -v pg_dump >/dev/null || die "pg_dump assente"
command -v pg_restore >/dev/null || die "pg_restore assente"
command -v sha256sum >/dev/null || die "sha256sum assente"
command -v systemctl >/dev/null || die "systemctl assente"

# Git refuses repositories owned by another user ("dubious ownership"), so
# every git command runs as the owner of the staging checkout instead of root.
repo_user="$(stat -c '%U' "$root/.git")"
repo_group="$(stat -c '%G' "$root/.git")"
[[ "$repo_user" != "UNKNOWN" && "$repo_group" != "UNKNOWN" ]] || die "proprietario del repository non risolvibile"
as_repo_owner() {
  if [[ "$repo_user" == "root" ]]; then
    "$@"
  else
    runuser -u "$repo_user" -- "$@"
  fi
}

old_sha="$(as_repo_owner git -C "$root" rev-parse HEAD)"
[[ "$old_sha" =~ ^[0-9a-f]{40}$ ]] || die "SHA installato non valido"
as_repo_owner git -C "$root" cat-file -e "$sha^{commit}" || die "SHA target non presente nel repository"
require_rollback_source

timestamp="$(date +%Y%m%d_%H%M%S)"
old_env_sha="$(env_digest "$root")" || die "configurazione attiva assente, collegata o non leggibile"
backup_root="${parent}/qrfacile-backups/staging"
backup_dir="${backup_root}/${timestamp}_staging_${old_sha:0:12}"
candidate="${parent}/.${name}.release-${timestamp}-${sha:0:12}"
rollback="${root}.rollback-${timestamp}-${old_sha:0:12}"
failed="${root}.failed-${timestamp}-${sha:0:12}"
[[ ! -e "$candidate" && ! -L "$candidate" && ! -e "$backup_dir" ]] || die "directory di preparazione già presente"

# shellcheck disable=SC2329 # invoked through the EXIT trap
cleanup() {
  rc=$?
  if (( rc != 0 )) && [[ -d "$candidate" ]]; then
    rm -rf -- "$candidate"
  fi
  exit "$rc"
}
trap cleanup EXIT

install -d -m 0700 "$backup_root" "$backup_dir"
dump_file="${backup_dir}/${timestamp}_staging_${old_sha:0:12}_database.dump"
archive_file="${backup_dir}/${timestamp}_staging_${old_sha:0:12}_filesystem.tar.gz"

"$root/venv/bin/python" - "$root/.env" "$dump_file" "$old_sha" <<'PY'
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

env_path, dump_path, old_sha = sys.argv[1:]
values = {}
release_key = "QRFACILE_RELEASE_SHA"
for raw in Path(env_path).read_text(encoding="utf-8-sig").splitlines():
    line = raw.strip()
    # A process override can mask an obsolete declaration until rollback.
    # Absent/empty values use the application's Git fallback.
    if re.match(r"^(?:export\s+)?QRFACILE_RELEASE_SHA(?:\s|=|$)", line):
        if line.partition("=")[0].strip() != release_key or "=" not in line or release_key in values:
            raise SystemExit("QRFACILE_RELEASE_SHA ambiguo nella configurazione di staging")
    if not line or line.startswith("#") or "=" not in line:
        continue
    key, value = line.split("=", 1)
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    values[key.strip()] = value

configured = values.get(release_key, "").strip().lower()
if configured and configured != old_sha:
    raise SystemExit("QRFACILE_RELEASE_SHA nel file di staging diverso dalla versione di ritorno")

parsed = urlsplit(values.get("DATABASE_URL", ""))
if not parsed.hostname or not parsed.path.lstrip("/") or not parsed.username:
    raise SystemExit("DATABASE_URL staging non valida")
child_env = os.environ.copy()
child_env.update(
    PGHOST=parsed.hostname,
    PGPORT=str(parsed.port or 5432),
    PGUSER=unquote(parsed.username),
    PGPASSWORD=unquote(parsed.password or ""),
    PGDATABASE=unquote(parsed.path.lstrip("/")),
)
query = parse_qs(parsed.query)
if query.get("sslmode"):
    child_env["PGSSLMODE"] = query["sslmode"][0]
subprocess.run(
    ["pg_dump", "--format=custom", "--compress=9", "--no-password", "--file", dump_path],
    env=child_env,
    check=True,
)
PY

chmod 0600 "$dump_file"
pg_restore --list "$dump_file" > "${dump_file}.list"
[[ -s "${dump_file}.list" ]] || die "elenco pg_restore vuoto"
pg_restore --exit-on-error --file=/dev/null "$dump_file"
tar --acls --xattrs --numeric-owner -C "$parent" -czf "$archive_file" "$name"
chmod 0600 "$archive_file"
gzip -t "$archive_file"
tar -tzf "$archive_file" >/dev/null
(
  cd "$backup_dir"
  sha256sum "$(basename "$dump_file")" "$(basename "$archive_file")" > SHA256SUMS
  sha256sum -c SHA256SUMS
)
environment_matches "$root" "$old_env_sha" || die "configurazione di staging cambiata durante il backup"
touch "$backup_dir/BACKUP_COMPLETE"

install -d -m 0700 -o "$repo_user" -g "$repo_group" "$candidate"
as_repo_owner git clone --no-hardlinks --no-checkout "$root" "$candidate"
as_repo_owner git -C "$candidate" checkout --detach "$sha"
[[ "$(as_repo_owner git -C "$candidate" rev-parse HEAD)" == "$sha" ]] || die "checkout candidato non corrisponde allo SHA richiesto"
[[ ! -e "$candidate/.env" && ! -L "$candidate/.env" ]] || die "configurazione già presente nel candidato"
cp -a "$root/.env" "$candidate/.env"
environment_matches "$candidate" "$old_env_sha" || die "copia della configurazione diversa dal backup"
cp -a "$root/venv" "$candidate/venv"
if [[ -f "$root/gunicorn.conf.py" ]]; then
  cp -a "$root/gunicorn.conf.py" "$candidate/gunicorn.conf.py"
fi

"$candidate/venv/bin/python" - "$candidate/.env" "$sha" <<'PY'
import os
import sys
from pathlib import Path

path = Path(sys.argv[1])
release = sys.argv[2]
lines = path.read_text(encoding="utf-8-sig").splitlines()
result = []
seen = False
for line in lines:
    if line.partition("=")[0].strip() == "QRFACILE_RELEASE_SHA":
        result.append(f"QRFACILE_RELEASE_SHA={release}")
        seen = True
    else:
        result.append(line)
if not seen:
    result.append(f"QRFACILE_RELEASE_SHA={release}")
mode = path.stat().st_mode & 0o777
temporary = path.with_name(".env.deploy-tmp")
temporary.write_text("\n".join(result) + "\n", encoding="utf-8", newline="\n")
os.chmod(temporary, mode)
os.replace(temporary, path)
PY

candidate_env_sha="$(env_digest "$candidate")" || die "configurazione candidata non leggibile"
owner="$(stat -c '%u:%g' "$root")"
chown -R "$owner" "$candidate"
(
  cd "$candidate"
  as_repo_owner "$candidate/venv/bin/python" -m pip install --disable-pip-version-check -r requirements.txt
  as_repo_owner "$candidate/venv/bin/python" -m compileall -q qrfacile_app scripts tests main.py
  as_repo_owner "$candidate/venv/bin/python" -c 'from qrfacile_app.gs1 import workbook_rows; from qrfacile_app.gs1_print import crossed_codes; import zxingcpp'
  as_repo_owner "$candidate/venv/bin/python" scripts/project_security_audit.py --fail-on critical
  as_repo_owner "$candidate/venv/bin/python" scripts/check_sql_transactions.py
)

cat > "$backup_dir/ROLLBACK_PLAN.txt" <<EOF
Previous release: $old_sha
Rollback directory: $rollback
Failed target directory: $failed
The EXIT trap stops only $service, restores $rollback to $root, restarts it,
and verifies /healthz on port $port against the previous SHA.
EOF
chmod 0600 "$backup_dir/ROLLBACK_PLAN.txt"

# The preparation takes minutes: check again while cleanup can still remove the candidate.
require_rollback_source
trap - EXIT
activate_candidate
printf 'DEPLOY_OK environment=%s release=%s backup=%s rollback=%s\n' \
  "$environment" "$sha" "$backup_dir" "$rollback"
