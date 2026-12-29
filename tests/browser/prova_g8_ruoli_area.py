"""«La tua area» in testata ai prezzi e agli inviti non piu' validi: ultimo modulo Link, ultimo modulo Wine, email da verificare."""
from __future__ import annotations

import pytest
from ambiente import BASE
from passi_comuni2 import RUOLI, sessioni
from playwright.sync_api import expect
from prova_g5_admin_cantina import nello_schermo
from prova_g7_ruoli_c_inviti import invito_dello_studio
from prova_g8_accesso import AREA, CRUSCOTTO, QR, VERIFICA, entrato, nella_sua_area  # noqa: F401 - entrato e' una fixture
from prova_g8_ruoli import in_alto, pulsanti
from prova_inviti import stato_invito
from prova_link import modulo_link  # noqa: F401 - accende QR Link
from prova_ruoli import invito_diretto

pytestmark = pytest.mark.area("g8_ruoli_area")
PREZZI, INVITO = "/pricing", "/app/invite/…/accept/…"


def indirizzo(arrivo, verificata):
    return arrivo if verificata else f"{VERIFICA}?next={arrivo}"


def segna(db, account, verificata, modulo=None):
    db.execute("UPDATE users SET email_verified=%s, email_verification_required=TRUE, last_module=%s WHERE id=%s",
               (int(verificata), modulo, account["id"]))


def arriva(page, db, account, arrivo, verificata):
    """La sua area, oppure la verifica dell'email che poi porta li'."""
    if verificata:
        nella_sua_area(page, account, arrivo)
    else:
        expect(page).to_have_url(BASE + indirizzo(arrivo, verificata))
        expect(page.get_by_role("heading", name="Verifica il tuo indirizzo email")).to_be_visible()
        expect(page.locator("main")).to_contain_text(account["email"])
    assert sessioni(db, account) == 1


def stati(ruolo):
    """All'amministratore l'accesso non chiede mai la verifica."""
    return (True,) if ruolo == "admin" else (True, False)


@pytest.mark.parametrize("ruolo", list(RUOLI))
def prova_g8_dai_prezzi(nav, db, entrato, ruolo):  # noqa: F811
    page, account = nav.page, entrato(ruolo)
    # L'azienda non ha vini: per lei il cruscotto non e' mai la pagina di partenza.
    for modulo, arrivo in [("link", QR)] + ([("wine", CRUSCOTTO)] if ruolo != "business" else []):
        for verificata in stati(ruolo):
            segna(db, account, verificata, modulo)
            page.goto(PREZZI)
            verso = indirizzo(arrivo, verificata)
            with nav.controllo(PREZZI, AREA, f"in testata c'è solo questo pulsante, e apre {verso}", ruolo, destinazione=verso):
                assert pulsanti(page) == [AREA]
                nello_schermo(page)
                in_alto(page).get_by_role("link", name=AREA, exact=True).click()
                arriva(page, db, account, arrivo, verificata)


@pytest.mark.parametrize("ruolo", list(RUOLI))
def prova_g8_da_un_invito_annullato(nav, dsn, db, cantina, nuovo_studio, entrato, ruolo):  # noqa: F811
    page, account = nav.page, entrato(ruolo)
    if ruolo == "cantina":
        mittente = {**nuovo_studio(), "role": "studio"}
        numero, link = invito_dello_studio(dsn, mittente, account["email"])
    else:
        mittente = {**cantina, "role": "winery"}
        numero, link = invito_diretto(dsn, cantina, account, {"can_view": True})
    # Solo ora: l'app legge l'indirizzo del database scelto qui sopra.
    from qrfacile_app.services.invitations import revoke_or_resend

    revoke_or_resend(invite_id=numero, actor=mittente)
    assert stato_invito(db, numero) == "revoked"
    nav.ammetti("410")
    arrivo = CRUSCOTTO if ruolo == "cantina" else "/app/start"
    for verificata in stati(ruolo):
        segna(db, account, verificata)
        page.goto(link)
        expect(page.locator("main")).to_contain_text("Questo invito è stato revocato")
        verso = indirizzo(arrivo, verificata)
        with nav.controllo(INVITO, AREA, f"in testata c'è solo questo pulsante, e apre {verso}", ruolo, destinazione=verso):
            assert pulsanti(page) == [AREA]
            nello_schermo(page)
            in_alto(page).get_by_role("link", name=AREA, exact=True).click()
            arriva(page, db, account, arrivo, verificata)
