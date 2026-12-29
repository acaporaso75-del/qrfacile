"""Affidamento di tutto il lotto, scheda del lotto, codici a barre salvati con una cifra sbagliata."""
import re
from contextlib import nullcontext
from html import unescape
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_g4_accesso_vino_nuovo import assegnazioni, mondo  # noqa: F401 - fixture condivisa
from test_g5_admin_cantina import conta
from test_g7_permessi_creazione import Richiesta, altra  # noqa: F401 - altra e' una fixture condivisa
from test_g9_stalli import attende, libera, terza  # noqa: F401 - terza e' una fixture condivisa

from qrfacile_app import gs1_ui, wine_hub_ui
from qrfacile_app.services import invitations

GIUSTO, SBAGLIATO = "09506000134352", "09506000134353"


def parole(html):
    html = re.sub(r"<(style|script)\b.*?</\1>", " ", html, flags=re.S)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


# ---------------------------------------------------------------- affidamento di tutto il lotto


class Lotto:
    """Due etichette affidate a uno studio; un secondo studio è collegato, un terzo non ancora."""

    def __init__(self, mondo):  # noqa: F811
        self.mondo, self.titolare, self.vino = mondo, mondo.mia["titolare"], mondo.vino(mondo.mia)
        self.prima, self.scelto, self.arrivato = (mondo.persona("studio") for _ in range(3))
        mondo.db.execute("UPDATE users SET email_verified=1")
        for persona in (self.prima, self.scelto):
            mondo.collega(persona, mondo.mia)
        self.etichette = [mondo.etichetta(self.vino, self.prima) for _ in range(2)]

    def affida(self, a_chi):
        valore = "self" if a_chi == "cantina" else f"studio:{self.scelto['id']}"
        return Richiesta(lambda: self.mondo.invia(
            self.titolare, f"/app/wine/{self.vino['id']}/management/set", management_value=valore))

    def di_chi(self):
        return sorted(riga[0] for riga in assegnazioni(self.mondo, self.vino))

    def attese(self, a_chi):
        return [] if a_chi == "cantina" else [self.scelto["id"]] * 2


A_CHI = pytest.mark.parametrize("a_chi", ["cantina", "studio"])


@pytest.mark.integration
@A_CHI
def test_an_acceptance_in_the_same_moment_does_not_stop_the_page(mondo, altra, a_chi):  # noqa: F811
    """Chi accetta mentre il lotto cambia mano conta come arrivato subito dopo: vale il suo invito e nient'altro."""
    lotto = Lotto(mondo)
    invito = invitations.create_invitation(
        invite_type="label", inviter=lotto.titolare, recipient_email=lotto.arrivato["email"], winery_id=mondo.mia["id"],
        label_id=lotto.etichette[0], permissions={"can_view": True, "can_edit": False})
    altra.execute("SELECT 1 FROM label_collaborators WHERE wine_label_id=%s FOR UPDATE", (lotto.etichette[0],))
    richiesta = lotto.affida(a_chi)
    attende(mondo, richiesta, altra)
    accettato = invitations.decide_invitation(raw=invito["raw_token"], user=lotto.arrivato, decision="accept")
    altra.commit()
    risposta = richiesta.fine()
    assert accettato["status"] == "accepted"
    assert risposta.status_code == 303 and "msg=" in risposta.headers["location"]
    assert lotto.di_chi() == sorted([*lotto.attese(a_chi), lotto.arrivato["id"]])
    assert (lotto.arrivato["id"], True, False, False) in assegnazioni(mondo, lotto.vino)


@pytest.mark.integration
@A_CHI
def test_a_studio_arrived_meanwhile_is_taken_in_order(mondo, altra, terza, a_chi):  # noqa: F811
    """Mentre si aspetta un'etichetta arriva un altro studio: si riparte dal suo collegamento, poi si toglie anche lui."""
    lotto = Lotto(mondo)
    legame, etichetta = mondo.collega(lotto.arrivato, mondo.mia), lotto.etichette[0]
    terza.execute("SELECT 1 FROM studio_clients WHERE id=%s FOR UPDATE", (legame,))
    altra.execute("SELECT 1 FROM wine_labels WHERE id=%s FOR UPDATE", (etichetta,))
    altra.execute("""INSERT INTO label_collaborators (wine_label_id,collaborator_user_id,role,can_view)
                     VALUES (%s,%s,'studio',TRUE)""", (etichetta, lotto.arrivato["id"]))
    richiesta = lotto.affida(a_chi)
    attende(mondo, richiesta, altra)
    altra.commit()
    attende(mondo, richiesta, terza)
    for numero in lotto.etichette:
        libera(mondo, "wine_labels", numero)
    terza.commit()
    assert richiesta.fine().status_code == 303
    assert lotto.di_chi() == lotto.attese(a_chi)


@pytest.mark.integration
@A_CHI
def test_saving_a_label_does_not_wait_for_the_lot(mondo, altra, terza, a_chi):  # noqa: F811
    """Pubblicazione e salvataggi cambiano più etichette in ordine non deciso: il lotto non deve fermarli."""
    lotto = Lotto(mondo)
    altra.execute("SELECT 1 FROM label_collaborators WHERE wine_label_id=%s FOR UPDATE", (lotto.etichette[0],))
    richiesta = lotto.affida(a_chi)
    attende(mondo, richiesta, altra)
    terza.execute("SET lock_timeout='2s'")
    for numero in reversed(lotto.etichette):
        terza.execute("UPDATE wine_labels SET updated_at=2 WHERE id=%s", (numero,))
    terza.commit()
    altra.commit()
    assert richiesta.fine().status_code == 303 and lotto.di_chi() == lotto.attese(a_chi)


@pytest.mark.integration
@A_CHI
def test_who_has_no_link_with_the_winery_is_removed_too(mondo, a_chi):  # noqa: F811
    lotto = Lotto(mondo)
    mondo.db.execute("""INSERT INTO label_collaborators (wine_label_id,collaborator_user_id,role,can_view)
                        VALUES (%s,%s,'studio',TRUE)""", (lotto.etichette[0], lotto.arrivato["id"]))
    assert lotto.affida(a_chi).fine().status_code == 303
    assert lotto.di_chi() == lotto.attese(a_chi)


# ---------------------------------------------------------------- scheda del lotto


@pytest.mark.parametrize("quando, atteso", [
    (1798535460, "29/12/2026 alle 10:11"), (1782893460, "01/07/2026 alle 10:11"), (0, "-"), (None, "-")])
def test_the_date_is_written_as_in_the_history(quando, atteso):
    assert wine_hub_ui._fmt_ts(quando) == atteso


@pytest.mark.integration
def test_the_lot_page_tells_the_two_measures_apart(mondo):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    testo = parole(mondo.apre(mondo.mia["titolare"], f"/app/wine/{vino['id']}").text)
    assert "14% completo" in testo and re.search(r"Completezza \d+ /100", testo)
    assert "Conta i passi del percorso: 1 di 7 fatti." in testo
    assert "La «Completezza» su 100 è un’altra misura: riguarda i controlli sui dati obbligatori." in testo
    assert "aggiornato il 01/01/1970 alle 01:00" in testo


# ---------------------------------------------------------------- codice a barre salvato sbagliato


@pytest.fixture
def stampa(monkeypatch):
    def apri(gtin, *, role="winery", path="", invia=None):
        user = {"id": 9, "email": "a@example.test", "role": role}
        wine = {"winery_id": 4, "winery_name": "Cantina", "wine_name": "Falanghina", "lot": "L01"}
        code = {"gtin": gtin, "lot": "L01", "status": "attiva"}
        cursor = SimpleNamespace(execute=lambda *a: None, fetchone=lambda: code, fetchall=lambda: [])
        monkeypatch.setattr(gs1_ui, "pg", lambda: nullcontext(SimpleNamespace(cursor=lambda **k: nullcontext(cursor))))
        monkeypatch.setattr(gs1_ui, "_wine", lambda *a: wine)
        monkeypatch.setattr(gs1_ui, "_enabled", lambda request: None)
        monkeypatch.setattr(gs1_ui, "_require_export_access", lambda *a: user)
        monkeypatch.setattr(gs1_ui, "csrf_input", lambda request: "")
        monkeypatch.setattr("qrfacile_app.ui_shell._credits_for_email", lambda *a: {"wine": 1, "generic": 1})
        monkeypatch.setattr("qrfacile_app.ui_shell._studio_menu", lambda *a: ({"wine": 1, "generic": 1}, True, False))
        monkeypatch.setattr("qrfacile_app.ui_shell.business_home", lambda: "/app/link")
        monkeypatch.setattr("qrfacile_app.ui_shell._link_home", lambda: "/app/link")
        app = FastAPI()
        app.state.app_base_url = "https://example.test"
        app.include_router(gs1_ui.router)
        client, address = TestClient(app), f"/app/wine/7/stampa{path}"
        return client.post(address, **invia) if invia else client.get(address)
    return apri


@pytest.mark.parametrize("role", ["winery", "studio", "admin"])
@pytest.mark.parametrize("gtin", [SBAGLIATO, "00000000000000"])
def test_a_wrong_saved_code_says_what_to_do(stampa, role, gtin):
    risposta = stampa(gtin, role=role)
    testo = parole(risposta.text)
    assert risposta.status_code == 409 and risposta.headers["cache-control"] == "no-store"
    assert f"Il codice a barre salvato per questo lotto ({gtin}) non è valido" in testo and "GS1" in testo
    assert ("Avvisa anche la cantina" in testo) is (role == "studio")
    assert 'href="/support">Scrivi all’assistenza</a>' in risposta.text
    assert 'href="/app/wine/7">Torna al lotto</a>' in risposta.text
    assert "/stampa/file" not in risposta.text


@pytest.mark.parametrize("fmt", ["print", "pdf", "svg", "zpl"])
def test_a_wrong_saved_code_is_never_printed(stampa, fmt):
    risposta = stampa(SBAGLIATO, path=f"/file?fmt={fmt}")
    assert risposta.status_code == 409 and "non è valido" in risposta.json()["detail"]


@pytest.mark.parametrize("path, invia", [
    ("/profilo", {"data": {"name": "Rotolo", "width": 75, "height": 35, "dpi": 203}}),
    ("/controlla", {"files": {"file": ("bozza.pdf", b"%PDF-", "application/pdf")}})])
def test_the_other_print_buttons_explain_it_too(stampa, path, invia):
    assert stampa(SBAGLIATO, path=path, invia=invia).status_code == 409


def test_a_right_code_prints_as_before(stampa):
    risposta = stampa(GIUSTO)
    assert risposta.status_code == 200 and "QR GS1 e EAN-13" in risposta.text
    assert stampa(GIUSTO, path="/file?fmt=svg&width=120&height=60").status_code == 200


def test_a_wrong_server_address_is_not_blamed_on_the_code(stampa, monkeypatch):
    def rotto(*valori):
        raise ValueError("Origine del Digital Link non valida.")

    monkeypatch.setattr(gs1_ui, "digital_link", rotto)
    with pytest.raises(ValueError, match="Origine"):
        stampa(GIUSTO)


@pytest.mark.integration
@pytest.mark.parametrize("gtin, stato", [(SBAGLIATO, 422), (GIUSTO, 303)])
def test_a_new_lot_never_copies_a_wrong_code(mondo, monkeypatch, gtin, stato):  # noqa: F811
    """La cifra si controlla già quando il lotto riprende il codice del formato: nessun lotto e nessun QR speso."""
    cantina = mondo.mia
    monkeypatch.setattr(mondo.client.app.state, "gs1_print", True, raising=False)
    master = mondo.uno("INSERT INTO wines_master (winery_id,name,created_at,updated_at) VALUES (%s,'Fiano',1,1) RETURNING id",
                       (cantina["id"],))
    mondo.db.execute("INSERT INTO credit_ledger (user_id,credit_type,delta,reason,created_at) VALUES (%s,'wine',3,'prova',1)",
                     (cantina["titolare"]["id"],))
    formato = mondo.uno("INSERT INTO wine_trade_formats (wine_master_id,volume_ml,gtin) VALUES (%s,750,%s) RETURNING id", (master, gtin))
    risposta = mondo.invia(cantina["titolare"], "/app/new-wine", winery_id=cantina["id"], wine_master_id=master,
                           trade_format_id=formato, lot="L01")
    salvati = 1 if stato == 303 else 0
    assert risposta.status_code == stato, risposta.text
    assert ("Cifra di controllo GTIN non valida." in risposta.text) is (stato == 422)
    assert (conta(mondo, "qr_wines"), conta(mondo, "wine_gs1_lots"), conta(mondo, "credit_ledger")) == (salvati, salvati, 1 + salvati)
