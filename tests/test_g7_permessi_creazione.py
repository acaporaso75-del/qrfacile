"""Nuova etichetta e nuovo lotto mentre la cantina cambia i permessi della stessa persona (PostgreSQL, due connessioni)."""
import threading
import time

import psycopg
import pytest
from test_g4_accesso_vino_nuovo import PERSONE, assegnazioni, mondo  # noqa: F401 - mondo e' una fixture condivisa
from test_g5_admin_cantina import attiva, conta

from qrfacile_app import premium_ui
from qrfacile_app.services import collaboration_management as servizio

pytestmark = [pytest.mark.integration, pytest.mark.parametrize("ruolo", PERSONE)]


class Richiesta(threading.Thread):
    """Una seconda richiesta contemporanea: conserva la risposta oppure l'errore."""

    def __init__(self, azione):
        super().__init__(daemon=True)
        self.azione, self.risposta, self.errore = azione, None, None
        self.start()

    def run(self):
        try:
            self.risposta = self.azione()
        except Exception as errore:  # noqa: BLE001 - controllato da chi aspetta
            self.errore = errore

    def fine(self):
        self.join(30)
        assert not self.is_alive() and self.errore is None, self.errore
        return self.risposta


def ferma(mondo, richiesta):  # noqa: F811
    """Prosegue quando PostgreSQL segnala una richiesta in attesa, oppure quando questa ha già finito."""
    limite = time.monotonic() + 20
    while richiesta.is_alive() and not mondo.uno(
        "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND cardinality(pg_blocking_pids(pid))>0"
    ):
        assert time.monotonic() < limite, "nessuna richiesta in attesa"
        time.sleep(0.02)


@pytest.fixture
def altra(mondo, local_test_database_url):  # noqa: F811
    """La seconda connessione: ogni passaggio resta aperto fino a commit()."""
    with psycopg.connect(local_test_database_url) as conn:
        yield conn


def crea_etichetta(mondo, vino, persona, chi="winery"):  # noqa: F811
    autore = mondo.mia["titolare"] if chi == "winery" else mondo.persona("admin")
    if chi == "admin":
        attiva(mondo, autore, mondo.mia)
    return mondo.invia(autore, "/app/new-label/create", wine_id=vino["id"], studio_work_mode="connected",
                       assigned_studio_user_id=persona["id"], title_override="Retro")


# ---------------------------------------------------------------- nuova etichetta affidata a qualcuno


@pytest.mark.parametrize("chi", ["winery", "admin"])
def test_the_new_label_follows_the_permissions_just_saved(mondo, altra, ruolo, chi):  # noqa: F811
    persona, vino = mondo.persona(ruolo), mondo.vino(mondo.mia)
    legame = mondo.collega(persona, mondo.mia)
    altra.execute("UPDATE studio_clients SET can_edit=FALSE,can_create=FALSE WHERE id=%s", (legame,))
    creazione = Richiesta(lambda: crea_etichetta(mondo, vino, persona, chi))
    ferma(mondo, creazione)
    altra.commit()
    assert creazione.fine().status_code == 303
    assert assegnazioni(mondo, vino) == [(persona["id"], True, False, False)]


def test_the_new_label_is_not_given_to_who_is_being_disconnected(mondo, altra, ruolo):  # noqa: F811
    persona, vino = mondo.persona(ruolo), mondo.vino(mondo.mia)
    altra.execute("DELETE FROM studio_clients WHERE id=%s", (mondo.collega(persona, mondo.mia),))
    creazione = Richiesta(lambda: crea_etichetta(mondo, vino, persona))
    ferma(mondo, creazione)
    altra.commit()
    risposta = creazione.fine()
    assert risposta.status_code == 422 and 'value="Retro"' in risposta.text
    assert conta(mondo, "wine_labels") == 0 and assegnazioni(mondo, vino) == []


@pytest.mark.parametrize("cambio", ["profilo", "revoca"])
def test_a_change_during_the_creation_reaches_the_new_label(mondo, monkeypatch, ruolo, cambio):  # noqa: F811
    """Il servizio vero arriva quando l'etichetta è già affidata ma non ancora salvata."""
    persona, vino, titolare = mondo.persona(ruolo), mondo.vino(mondo.mia), mondo.mia["titolare"]
    legame = mondo.collega(persona, mondo.mia)
    assegna, richieste = premium_ui._assign_connected_studio_to_label, []

    def con_incontro(*valori):
        esito = assegna(*valori)
        richieste.append(Richiesta(
            (lambda: servizio.update_studio_connection_profile(actor=titolare, studio_client_id=legame, profile="view"))
            if cambio == "profilo" else (lambda: servizio.revoke_studio_connection(actor=titolare, studio_client_id=legame))))
        ferma(mondo, richieste[0])
        return esito

    monkeypatch.setattr(premium_ui, "_assign_connected_studio_to_label", con_incontro)
    assert crea_etichetta(mondo, vino, persona).status_code == 303
    richieste[0].fine()
    assert conta(mondo, "wine_labels") == 1
    assert assegnazioni(mondo, vino) == ([(persona["id"], True, False, False)] if cambio == "profilo" else [])


# ---------------------------------------------------------------- nuovo lotto creato da chi collabora


@pytest.mark.parametrize("cambio", ["UPDATE studio_clients SET can_create=FALSE WHERE id=%s", "DELETE FROM studio_clients WHERE id=%s"],
                         ids=["permesso-tolto", "scollegato"])
def test_the_new_lot_follows_the_permissions_just_saved(mondo, altra, ruolo, cambio):  # noqa: F811
    persona, cantina = mondo.persona(ruolo), mondo.mia
    legame = mondo.collega(persona, cantina)
    master = mondo.uno("INSERT INTO wines_master (winery_id,name,created_at,updated_at) VALUES (%s,'Fiano',1,1) RETURNING id",
                       (cantina["id"],))
    mondo.db.execute("INSERT INTO credit_ledger (user_id,credit_type,delta,reason,created_at) VALUES (%s,'wine',3,'prova',1)",
                     (cantina["titolare"]["id"],))
    altra.execute(cambio, (legame,))
    creazione = Richiesta(lambda: mondo.invia(persona, "/app/new-wine", winery_id=cantina["id"], wine_master_id=master, volume_ml="750"))
    ferma(mondo, creazione)
    altra.commit()
    assert creazione.fine().status_code == 403
    assert (conta(mondo, "qr_wines"), conta(mondo, "qr_items"), conta(mondo, "credit_ledger")) == (0, 0, 1)
