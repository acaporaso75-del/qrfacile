"""Lotto: stampa senza EAN, «Gestisco io», data dell'etichetta e testo del nuovo lotto."""
from __future__ import annotations

import re
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g9_affidamento import GIUSTO, SBAGLIATO, Lotto, parole
from test_ux_nuovo_lotto import STUDIO, shop  # noqa: F401 - shop e' una fixture condivisa

from qrfacile_app import gs1_ui, label_hub_ui, retro_ui, ui_shell
from qrfacile_app.services import invitations

FATTO = "Fatto: ora se ne occupa direttamente la cantina."
RESTA = "Fatto, ma qualche etichetta è ancora affidata a uno studio o collaboratore"
INVITO = "un invito in attesa: chi lo accetta avrà accesso a questo lotto"


# ---------------------------------------------------------------- stampa e retroetichetta


@pytest.fixture
def apri(monkeypatch):
    """Apre stampa o retroetichetta con dati finti; `letture` conta le letture del database di ogni modulo."""
    letture = []

    def fai(codice, indirizzo, *, ruolo="winery", permesso=True):
        utente = {"id": 9, "email": "a@example.test", "role": ruolo}
        vino = {"winery_id": 4, "winery_name": "Cantina", "wine_name": "Falanghina", "lot": "L01", "volume_ml": 750, "alcohol": 13}

        def cancello(request, ruoli, *, winery_id=None, need="view"):
            assert (winery_id, need) == (4, "create")
            if not permesso:
                raise HTTPException(403, "Non autorizzato")
            return utente

        def finto(modulo):
            def pg():
                letture.append(modulo.__name__)
                cursore = SimpleNamespace(execute=lambda *a: None, fetchone=lambda: codice, fetchall=lambda: [])
                return nullcontext(SimpleNamespace(cursor=lambda **k: nullcontext(cursore)))
            return pg

        for modulo in (gs1_ui, retro_ui):
            monkeypatch.setattr(modulo, "pg", finto(modulo), raising=False)
            monkeypatch.setattr(modulo, "_wine", lambda *a: vino, raising=False)
            monkeypatch.setattr(modulo, "_require_export_access", lambda *a: utente, raising=False)
        monkeypatch.setattr(gs1_ui, "_enabled", lambda request: None)
        monkeypatch.setattr(gs1_ui, "require_any_role", cancello)
        monkeypatch.setattr(ui_shell, "_credits_for_email", lambda *a: {"wine": 1, "generic": 1})
        monkeypatch.setattr(ui_shell, "_studio_menu", lambda *a: ({"wine": 1, "generic": 1}, True, False))
        app = FastAPI()
        app.state.app_base_url = "https://example.test"
        app.include_router(gs1_ui.router)
        app.include_router(retro_ui.router)
        return TestClient(app).get(f"/app/wine/7/{indirizzo}")

    fai.letture = letture
    return fai


PAGINE = pytest.mark.parametrize("pagina", ["stampa", "retro"])


@PAGINE
def test_without_ean_who_cannot_open_the_formats_reads_whom_to_ask(apri, pagina):
    risposta = apri(None, pagina, ruolo="studio", permesso=False)
    testo = parole(risposta.text)
    assert risposta.status_code == 409 and risposta.headers["cache-control"] == "no-store"
    assert "/app/wine-formats" not in risposta.text and "salvalo in Formati ed EAN" not in testo
    assert "Chiedi alla cantina di creare un nuovo lotto" in testo and "permesso di creare lotti" in testo
    assert 'href="/app/wine/7">Torna al lotto</a>' in risposta.text


@PAGINE
@pytest.mark.parametrize("ruolo", ["winery", "studio", "admin"])
def test_without_ean_the_button_opens_the_formats_of_this_winery(apri, pagina, ruolo):
    risposta = apri(None, pagina, ruolo=ruolo)
    assert risposta.status_code == 409 and "Chiedi alla cantina" not in risposta.text
    assert '<a class="btn btn-primary" href="/app/wine-formats?winery_id=4">Apri Formati ed EAN</a>' in risposta.text


@PAGINE
@pytest.mark.parametrize("ruolo", ["winery", "studio"])
def test_the_other_missing_things_do_not_depend_on_the_formats(apri, pagina, ruolo):
    bozza = apri({"gtin": GIUSTO, "lot": "L01", "status": "bozza"}, pagina, ruolo=ruolo, permesso=False)
    assert bozza.status_code == 409 and 'href="/app/wine/7/review">Vai al controllo finale</a>' in bozza.text
    sbagliato = apri({"gtin": SBAGLIATO, "lot": "L01", "status": "attiva"}, pagina, ruolo=ruolo, permesso=False)
    assert sbagliato.status_code == 409 and f"({SBAGLIATO}) non è valido" in sbagliato.text
    assert 'href="/support">Scrivi all’assistenza</a>' in sbagliato.text


def test_the_back_label_reads_the_code_only_once(apri, monkeypatch):
    """Il codice lo controlla già la stampa: se si ferma per altro, la retroetichetta non lo rilegge."""
    def rotto(*valori):
        raise ValueError("Origine del Digital Link non valida.")

    monkeypatch.setattr(gs1_ui, "digital_link", rotto)
    with pytest.raises(ValueError, match="Origine"):
        apri({"gtin": GIUSTO, "lot": "L01", "status": "attiva"}, "retro")
    assert apri.letture == ["qrfacile_app.gs1_ui"]


# ---------------------------------------------------------------- «Gestisco io»


def invita(lotto, tipo, vino=None):
    return invitations.create_invitation(
        invite_type=tipo, inviter=lotto.titolare, recipient_email=lotto.arrivato["email"], winery_id=lotto.mondo.mia["id"],
        label_id=lotto.etichette[1] if tipo == "label" else None,
        wine_id=(vino or lotto.vino)["id"] if tipo == "wine" else None, permissions={"can_view": True})


def gestisco_io(lotto, chi=None):
    """Preme «Gestisco io» e restituisce ciò che si legge nella pagina di arrivo."""
    chi = chi or lotto.titolare
    risposta = lotto.mondo.invia(chi, f"/app/wine/{lotto.vino['id']}/management/set", management_value="self")
    assert risposta.status_code == 303
    return parole(lotto.mondo.apre(chi, risposta.headers["location"].split("#")[0]).text)


@pytest.mark.integration
@pytest.mark.parametrize("tipo", ["label", "wine"])
@pytest.mark.parametrize("ruolo", ["cantina", "admin"])
def test_a_waiting_invitation_is_said(mondo, tipo, ruolo):  # noqa: F811
    lotto = Lotto(mondo)
    fatto = invita(lotto, tipo)
    chi = None
    if ruolo == "admin":
        chi = mondo.persona("admin")
        mondo.db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (mondo.mia["id"], chi["id"]))
    testo = gestisco_io(lotto, chi)
    assert FATTO in testo and INVITO in testo and "Centro inviti" in testo and RESTA not in testo
    # Il messaggio non cambia nulla: l'invito resta com'era e nessuno è affidato.
    assert mondo.uno("SELECT status FROM invites WHERE id=%s", (fatto["id"],)) == "pending" and lotto.di_chi() == []


@pytest.mark.integration
@pytest.mark.parametrize("caso", ["nessuno", "revocato", "scaduto", "altro vino", "alla cantina"])
def test_without_a_waiting_invitation_the_words_are_the_usual_ones(mondo, caso):  # noqa: F811
    lotto = Lotto(mondo)
    if caso == "altro vino":
        altro = mondo.vino(mondo.mia)
        mondo.etichetta(altro)
        invita(lotto, "wine", altro)
    elif caso == "alla cantina":
        invita(lotto, "studio")
    elif caso != "nessuno":
        fatto = invita(lotto, "label")
        if caso == "revocato":
            invitations.revoke_or_resend(invite_id=fatto["id"], actor=lotto.titolare)
        else:
            mondo.db.execute("UPDATE invites SET expires_at=now()-interval '1 minute' WHERE id=%s", (fatto["id"],))
    testo = gestisco_io(lotto)
    assert FATTO in testo and INVITO not in testo and RESTA not in testo


@pytest.mark.integration
@pytest.mark.parametrize("invitato", [False, True])
def test_who_is_still_on_the_lot_is_said(mondo, invitato):  # noqa: F811
    """Riga senza collegamento, che oggi il database vieta: il lotto non la tocca e il messaggio non dice il contrario."""
    lotto = Lotto(mondo)
    mondo.db.execute("ALTER TABLE label_collaborators DISABLE TRIGGER USER")
    mondo.db.execute("""INSERT INTO label_collaborators (wine_label_id,collaborator_user_id,role,can_view)
                        VALUES (%s,%s,'studio',TRUE)""", (lotto.etichette[0], lotto.arrivato["id"]))
    mondo.db.execute("ALTER TABLE label_collaborators ENABLE TRIGGER USER")
    if invitato:
        invita(lotto, "label")
    testo = gestisco_io(lotto)
    assert RESTA in testo and FATTO not in testo and (INVITO in testo) is invitato
    assert f"Solo alcune etichette sono affidate a: {lotto.arrivato['email']}" in testo


# ---------------------------------------------------------------- date e parole


@pytest.mark.parametrize("quando, atteso", [
    (1798535460, "29/12/2026 alle 10:11"), (1782893460, "01/07/2026 alle 10:11"), (0, "-"), (None, "-")])
def test_the_label_page_writes_the_date_as_the_history(quando, atteso):
    assert label_hub_ui._fmt_ts(quando) == atteso


@pytest.mark.integration
def test_the_label_page_shows_the_italian_time(mondo):  # noqa: F811
    etichetta = mondo.etichetta(mondo.vino(mondo.mia))
    mondo.db.execute("UPDATE wine_labels SET updated_at=1798535460 WHERE id=%s", (etichetta,))
    assert "Aggiornata: 29/12/2026 alle 10:11" in parole(mondo.apre(mondo.mia["titolare"], f"/app/label/{etichetta}").text)


@pytest.mark.integration
@pytest.mark.parametrize("chi", ["cantina", "studio", "studio senza permesso"])
def test_the_new_lot_says_what_it_uses(shop, chi):  # noqa: F811
    shop.credits(4)
    if chi != "cantina":
        shop.user = dict(STUDIO)
    testo = parole(shop.page(winery_id=10) if chi == "studio senza permesso" else shop.page())
    assert "Questo lotto usa 1 QR vino (2 per la durata di 25 anni)" in testo
    assert not re.search(r"\bne usa \d", testo)
