"""Prima dello scambio, deploy_staging.sh controlla quale versione è davvero in uso.

Lo script gira per intero su cartelle temporanee: git è vero, il servizio è un
processo locale e systemctl, pg_dump e simili sono sostituiti. Nessun server.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "deploy_staging.sh"
CONTROLLO_ROOT = "[[ ${EUID} -eq 0 ]]"

pytestmark = pytest.mark.skipif(os.name == "nt", reason="servono flock, /proc e i permessi di Linux")

SYSTEMCTL = r'''#!/usr/bin/env bash
echo "$1" >> "$STATO/systemctl"
case "$1" in
  show) cat "$STATO/pid" ;;
  # Mai "kill 0": colpirebbe tutto il gruppo di processi, prove comprese.
  stop) pid="$(cat "$STATO/pid")"; if (( pid > 1 )); then kill "$pid"; fi; echo 0 > "$STATO/pid" ;;
  start) avvia "$(cat "$STATO/unit")" ;;
esac
'''
# Il servizio finto: un processo nella cartella indicata, che dichiara la versione di quella cartella.
AVVIA = r'''#!/usr/bin/env bash
cd "$1" || exit 1
# The fake service must not inherit the CI runner's test paths or APP_ENV.
unset PYTHONPATH APP_ROOT STATIC_DIR TEMPLATES_DIR UPLOADS_DIR GUNICORN_CMD_ARGS
APP_ENV=staging sleep 120 >/dev/null 2>&1 9>&- &
echo $! > "$STATO/pid"
echo $! >> "$STATO/tutti"
git -C "$1" rev-parse HEAD > "$STATO/dichiarata" 2>/dev/null || true
'''
PYTHON = r'''#!/usr/bin/env bash
case "$*" in
  *verify_release_health.py*) [[ "$(cat "$STATO/pid")" != 0 && "${@: -1}" == "$(cat "$STATO/dichiarata")" ]] ;;
  "- "*.dump\ *) [[ $# == 4 && "$4" == "$(git -C "$(dirname "$2")" rev-parse HEAD)" ]] && echo dump > "$3" ;;
  *"pip install"*) if [[ -x "$STATO/durante" ]]; then "$STATO/durante"; fi ;;
esac
'''


def _eseguibile(percorso: Path, testo: str) -> None:
    percorso.write_text(testo, encoding="utf-8", newline="\n")
    percorso.chmod(0o755)


class Staging:
    def __init__(self, base: Path):
        self.base = base
        self.root = base / "opt" / "qrfacile-staging"
        self.altra = base / "opt" / "release-altra"
        self.stato = base / "stato"
        comandi = base / "comandi"
        for cartella in (self.root / "qrfacile_app", self.stato, comandi):
            cartella.mkdir(parents=True)
        self.env = {**os.environ, "STATO": str(self.stato), "PATH": f"{comandi}:{os.environ['PATH']}"}

        self.git("init", "-q")
        (self.root / ".gitignore").write_text(".env\nvenv/\nuploads/\n")
        self.vecchia = self._versione("vecchia")
        self.nuova = self._versione("nuova")
        self.git("checkout", "-q", "--detach", self.vecchia)
        (self.root / ".env").write_text("APP_ENV=staging\n")
        (self.root / "venv" / "bin").mkdir(parents=True)
        _eseguibile(self.root / "venv" / "bin" / "python", PYTHON)

        _eseguibile(comandi / "systemctl", SYSTEMCTL)
        _eseguibile(comandi / "avvia", AVVIA)
        _eseguibile(comandi / "runuser", '#!/usr/bin/env bash\nshift 3\nexec "$@"\n')
        _eseguibile(comandi / "pg_dump", "#!/usr/bin/env bash\n")
        _eseguibile(comandi / "pg_restore", "#!/usr/bin/env bash\necho voce\n")
        _eseguibile(comandi / "sleep", '#!/usr/bin/env bash\n[[ $1 == 1 ]] || exec /usr/bin/sleep "$@"\n')

        testo = SCRIPT.read_text(encoding="utf-8")
        assert testo.count(CONTROLLO_ROOT) == 1
        self.script = base / "deploy.sh"
        self.script.write_text(testo.replace(CONTROLLO_ROOT, "[[ 0 -eq 0 ]]"), encoding="utf-8", newline="\n")

    def git(self, *argomenti: str) -> str:
        identita = ("-c", "user.name=prova", "-c", "user.email=prova@example.invalid")
        return subprocess.run(
            ["git", *identita, "-C", str(self.root), *argomenti], check=True, capture_output=True, text=True,
        ).stdout.strip()

    def _versione(self, nome: str) -> str:
        (self.root / "qrfacile_app" / "versione").write_text(nome)
        self.git("add", ".")
        self.git("commit", "-q", "-m", nome)
        return self.git("rev-parse", "HEAD")

    def servizio(self, cartella: Path) -> None:
        """Il servizio lavora in `cartella`, e lì riparte a ogni avvio."""
        (self.stato / "unit").write_text(str(cartella))
        subprocess.run(["avvia", str(cartella)], env=self.env, check=True)

    def dichiara(self, sha: str) -> None:
        (self.stato / "dichiarata").write_text(sha + "\n")

    def rilascia(self) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(self.script), "--sha", self.nuova, "--root", str(self.root),
             "--service", "prova.service", "--port", "8001", "--environment", "staging"],
            env=self.env, capture_output=True, text=True, timeout=60, start_new_session=True,
        )

    def verifica_intatto(self) -> None:
        comandi = self.stato / "systemctl"
        chiamate = comandi.read_text().split() if comandi.exists() else []
        assert set(chiamate) <= {"show"}, "il servizio non va fermato né riavviato"
        assert self.git("rev-parse", "HEAD") == self.vecchia
        assert (self.root / "qrfacile_app" / "versione").read_text() == "vecchia"
        avanzi = [p.name for p in self.root.parent.iterdir()
                  if ".release-" in p.name or ".rollback-" in p.name or ".failed-" in p.name]
        assert avanzi == []

    def chiudi(self) -> None:
        elenco = self.stato / "tutti"
        for pid in elenco.read_text().split() if elenco.exists() else []:
            subprocess.run(["kill", pid], capture_output=True)


@pytest.fixture
def staging(tmp_path):
    ambiente = Staging(tmp_path.resolve())
    yield ambiente
    ambiente.chiudi()


def _rifiutato(staging: Staging, esito: subprocess.CompletedProcess, *parole: str) -> None:
    assert esito.returncode == 1, esito.stdout + esito.stderr
    assert "DEPLOY_ERROR" in esito.stderr
    for parola in (*parole, "Servizio e cartella attiva non sono stati toccati", "rilancia"):
        assert parola in esito.stderr
    staging.verifica_intatto()


def _senza_backup(staging: Staging) -> bool:
    return not (staging.root.parent / "qrfacile-backups").exists()


def test_rilascio_legittimo_arriva_in_fondo(staging):
    staging.servizio(staging.root)
    esito = staging.rilascia()
    assert esito.returncode == 0, esito.stdout + esito.stderr
    assert "DEPLOY_OK" in esito.stdout
    assert staging.git("rev-parse", "HEAD") == staging.nuova
    assert (staging.stato / "dichiarata").read_text().strip() == staging.nuova


def test_si_ferma_se_il_processo_lavora_in_un_altra_versione(staging):
    # /healthz dichiara lo SHA giusto, ma il processo usa un'altra cartella (per esempio per un drop-in).
    (staging.altra / "qrfacile_app").mkdir(parents=True)
    staging.servizio(staging.altra)
    staging.dichiara(staging.vecchia)
    _rifiutato(staging, staging.rilascia(), str(staging.altra), "DropInPaths")
    assert _senza_backup(staging)


def test_si_ferma_se_la_cartella_del_processo_non_esiste_piu(staging):
    staging.altra.mkdir()
    staging.servizio(staging.altra)
    staging.dichiara(staging.vecchia)
    staging.altra.rmdir()
    _rifiutato(staging, staging.rilascia(), str(staging.altra))
    assert _senza_backup(staging)


def test_si_ferma_se_la_versione_dichiarata_e_diversa(staging):
    staging.servizio(staging.root)
    staging.dichiara("c" * 40)
    _rifiutato(staging, staging.rilascia(), staging.vecchia, "QRFACILE_RELEASE_SHA")
    assert _senza_backup(staging)


def test_si_ferma_se_il_servizio_e_spento(staging):
    (staging.stato / "pid").write_text("0\n")
    staging.dichiara(staging.vecchia)
    _rifiutato(staging, staging.rilascia(), "systemctl start prova.service")
    assert _senza_backup(staging)


def test_ricontrolla_subito_prima_dello_scambio(staging):
    # Un'altra persona sposta il servizio mentre la nuova versione viene preparata.
    (staging.altra / "qrfacile_app").mkdir(parents=True)
    staging.servizio(staging.root)
    _eseguibile(staging.stato / "durante", f'#!/usr/bin/env bash\navvia "{staging.altra}"\n'
                f'echo {staging.vecchia} > "$STATO/dichiarata"\n')
    _rifiutato(staging, staging.rilascia(), str(staging.altra))
    assert not _senza_backup(staging)


def test_cartella_di_lavoro_generica_avvisa_ma_non_blocca(staging):
    # Un'unità può usare percorsi assoluti e lavorare altrove: decide la versione dichiarata.
    neutra = staging.base / "neutra"
    neutra.mkdir()
    staging.servizio(neutra)
    staging.dichiara(staging.vecchia)
    (staging.stato / "unit").write_text(str(staging.root))
    esito = staging.rilascia()
    assert esito.returncode == 0, esito.stdout + esito.stderr
    assert "DEPLOY_AVVISO" in esito.stderr and str(neutra) in esito.stderr
