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


def apri_l_area(nav, db, account, pagina, arrivo, verificata):
    """Preme «La tua area», l'unico pulsante in testata, e arriva alla sua area o alla verifica dell'email."""
    page, ruolo = nav.page, account["ruolo"]
    db.execute("UPDATE users SET email_verified=%s, email_verification_required=TRUE WHERE id=%s", (int(verificata), account["id"]))
    page.reload()
    indirizzo = arrivo if verificata else f"{VERIFICA}?next={arrivo}"
    with nav.controllo(pagina, AREA, f"in testata c'è solo questo pulsante, e apre {indirizzo}", ruolo, destinazione=indirizzo):
        assert pulsanti(page) == [AREA]
        nello_schermo(page)
        in_alto(page).get_by_role("link", name=AREA, exact=True).click()
        if verificata:
            nella_sua_area(page, account, arrivo)
        else:
            expect(page).to_have_url(BASE + indirizzo)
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
            db.execute("UPDATE users SET last_module=%s WHERE id=%s", (modulo, account["id"]))
            page.goto(PREZZI)
            apri_l_area(nav, db, account, PREZZI, arrivo, verificata)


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
    for verificata in stati(ruolo):
        page.goto(link)
        expect(page.locator("main")).to_contain_text("Questo invito è stato revocato")
        apri_l_area(nav, db, account, INVITO, CRUSCOTTO if ruolo == "cantina" else "/app/start", verificata)
