"""Invito ritrovato dopo una nuova password, «La tua area» da un invito chiuso e link di verifica già usato da chi è entrato."""
from __future__ import annotations

import secrets

import pytest
from ambiente import BASE
from passi_comuni2 import RUOLI, rientra, sessioni
from playwright.sync_api import expect
from prova_accesso import link_recupero, sceglie_password
from prova_g7_ruoli_c_inviti import invito_dello_studio
from prova_g8_accesso import (  # noqa: F401 - entrato e' una fixture
    AREA,
    QR,
    entrato,
    nella_sua_area,
    nello_schermo,
)
from prova_g8_invito import ACCESSO, INVITO, stato_invito
from prova_link import modulo_link  # noqa: F401 - accende QR Link
from prova_ruoli import invito_diretto

pytestmark = pytest.mark.area("g9_accesso")
CHIUSO, VERIFICA, NUOVA_EMAIL = "/app/invite/…/accept/…", "/verify-email/…", "Chiedi una nuova email"
DIMENTICATA = "Password dimenticata?"


@pytest.mark.parametrize("ruolo", list(RUOLI))
def prova_g9_da_un_invito_revocato_all_ultimo_modulo(nav, dsn, db, cantina, nuovo_studio, entrato, ruolo):  # noqa: F811
    page, account = nav.page, entrato(ruolo, "link")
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
    page.goto(link)
    expect(page.locator("main")).to_contain_text("Questo invito è stato revocato")
    with nav.controllo(CHIUSO, AREA, f"si apre {QR}, l'ultimo modulo usato", ruolo, destinazione=QR):
        nello_schermo(page)
        page.locator(".topbar-actions").get_by_role("link", name=AREA, exact=True).click()
        nella_sua_area(page, account, QR)


def prova_g9_password_dimenticata_con_un_invito(nav, dsn, db, posta, cantina, nuovo_studio):
    page, invitato, nuova_parola = nav.page, nuovo_studio(), secrets.token_urlsafe(16)
    numero, link = invito_diretto(dsn, cantina, invitato, {"can_view": True})
    page.goto(link)
    page.get_by_role("link", name="Accedi per accettare", exact=True).click()
    expect(page).to_have_url(ACCESSO)
    with nav.controllo("/login", DIMENTICATA, "si apre il recupero e l'invito non si perde", "visitatore", destinazione="/forgot-password"):
        page.get_by_role("link", name=DIMENTICATA, exact=True).click()
        expect(page).to_have_url(f"{BASE}/forgot-password")
    with nav.controllo("/forgot-password", "Torna all'accesso", "si torna all'accesso con l'invito ancora aperto", "visitatore", destinazione=f"/login?next={INVITO}"):
        page.get_by_role("link", name="Torna all'accesso", exact=True).click()
        expect(page).to_have_url(ACCESSO)
    page.goto("/forgot-password")
    page.get_by_label("Email", exact=True).fill(invitato["email"])
    with nav.controllo("/forgot-password", "Invia link di recupero", "un messaggio che non parla dell'invito", "visitatore"):
        page.get_by_role("button", name="Invia link di recupero", exact=True).click()
        expect(page.get_by_role("status")).to_contain_text("Se l’email è registrata, riceverai un link")
        (messaggio,) = posta.attendi(invitato["email"])
        assert "invite" not in messaggio.get_content() and link.rsplit("/", 1)[1] not in messaggio.get_content()
        nello_schermo(page)
    nuova = link_recupero(messaggio)
    page.goto(nuova)
    with nav.controllo("/reset-password", "Torna all'accesso", "si torna all'accesso con l'invito ancora aperto", "visitatore", destinazione=f"/login?next={INVITO}"):
        page.get_by_role("link", name="Torna all'accesso", exact=True).click()
        expect(page).to_have_url(ACCESSO)
    page.goto(nuova)
    with nav.controllo("/reset-password", "Salva nuova password", "password cambiata e accesso che riporta all'invito", "visitatore"):
        sceglie_password(page, nuova_parola)
        expect(page).to_have_url(f"{BASE}/login?reset=1&next={INVITO}")
        expect(page.get_by_text("Password aggiornata. Ora puoi accedere.")).to_be_visible()
    rientra(page, {**invitato, "parola": nuova_parola})
    expect(page).to_have_url(BASE + INVITO)
    page.get_by_role("button", name="Accetta invito", exact=True).click()
    expect(page.get_by_text("Invito accettato correttamente")).to_be_visible()
    assert stato_invito(db, numero) == "accepted"


@pytest.mark.parametrize("ruolo", list(RUOLI))
def prova_g9_dal_link_di_verifica_gia_usato(nav, db, entrato, ruolo):  # noqa: F811
    """Nel riquadro: chi è verificato apre la sua area, chi non lo è chiede una nuova email. Mai «Accedi»."""
    page, account, riquadro = nav.page, entrato(ruolo, "link"), nav.page.locator("main .card")
    nav.ammetti("404")

    def apri():
        page.goto("/verify-email/" + "x" * 43)
        expect(page.get_by_role("heading", level=1)).to_have_text("Verifica non riuscita")
        expect(riquadro).not_to_contain_text("Accedi")
        nello_schermo(page)

    apri()
    with nav.controllo(VERIFICA, "Vai alla tua area", "email già confermata: si apre la propria area", ruolo):
        riquadro.get_by_role("link", name="Vai alla tua area", exact=True).click()
        nella_sua_area(page, account, QR)
    db.execute("UPDATE users SET email_verified=0, email_verification_required=TRUE WHERE id=%s", (account["id"],))
    apri()
    with nav.controllo(VERIFICA, NUOVA_EMAIL, "si apre la pagina che la manda di nuovo", ruolo, destinazione="/verify-email-required"):
        riquadro.get_by_role("link", name=NUOVA_EMAIL, exact=True).click()
        expect(page).to_have_url(f"{BASE}/verify-email-required")
        expect(page.get_by_role("button", name="Invia di nuovo l'email", exact=True)).to_be_visible()
        assert sessioni(db, account) == 1
