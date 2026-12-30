"""Cruscotto, menu e Area Studio come si vedono: nomi giusti, riquadri interi, inviti leggibili sul telefono."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import AREA_STUDIO, NUOVO_LOTTO, Errori, entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from area_g8_aspetto_scatti import scatta
from passi_comuni2 import da_lavoro, persona
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g8_vista_cruscotto")
CASA, NUOVO = "/app/dashboard", "/app/new-wine-master"
NOMI = {"studio": "Studio grafico", "collaboratore": "Collaboratore"}
# Il testo di ogni riquadro sta dentro il riquadro.
FUORI = """(selettore) => [...document.querySelectorAll(selettore)].filter(e => {
  const bordo = e.getBoundingClientRect(), righe = document.createRange();
  righe.selectNodeContents(e);
  return [...righe.getClientRects()].some(r => r.right > bordo.right + 1);
}).map(e => e.innerText)"""


@pytest.mark.parametrize("ruolo", NOMI)
def prova_g8_senza_cantine(nav, db, ruolo):
    page = nav.page
    entra(nav, persona(db, ruolo))
    with nav.controllo(CASA, "ruolo nel menu", f"si legge «{NOMI[ruolo]}» nel menu e nella pagina", ruolo):
        page.goto(CASA)
        expect(page.locator(".sidebarUserRole")).to_have_text(NOMI[ruolo])
        expect(page.locator(".dashboardEyebrow")).to_have_text(NOMI[ruolo], ignore_case=True)
        expect(page.get_by_text("Invita la cantina da Area Studio: si collega a te quando accetta l’invito.")).to_be_visible()
    with nav.controllo(NUOVO, "Vai ad Area Studio", "senza cantine: spiega che cosa fare e porta dove si fa", ruolo, "/studio"):
        page.goto(NUOVO)
        expect(page.get_by_text("Invita la cantina da Area Studio: si collega a te quando accetta l’invito.")).to_be_visible()
        expect(page.get_by_role("alert")).to_have_count(0)
        page.get_by_role("link", name="Vai ad Area Studio", exact=True).click()
        expect(page).to_have_url(re.compile("/studio$"))
        expect(testo_pagina(page)).to_contain_text(AREA_STUDIO)


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "collaboratore", "admin"])
def prova_g8_cruscotto_a_vini_online(nav, db, cantina, prepara, ruolo):  # noqa: F811
    page, dati = nav.page, prepara("pubblicato")
    account = cantina if ruolo == "cantina" else persona(db, ruolo)
    if ruolo != "cantina":
        da_lavoro(db, account, cantina, dati["l"])
    if ruolo in NOMI:
        db.execute("UPDATE studio_clients SET can_create=TRUE WHERE studio_user_id=%s", (account["id"],))
    entra(nav, account)
    with Errori() as errori:
        scatta(nav, errori, ruolo, "cruscotto-online", CASA)
        with errori.voce("immagini"), nav.controllo(CASA, "Immagini", "con la sola foto del fronte risulta completo", ruolo):
            expect(page.locator(".dashboardOnboardingCheck", has_text="Immagini")).to_contain_text("completo")
            expect(page.locator(".dashboardMiniCheck.ok", has_text="Immagini")).to_be_visible()
            expect(page.get_by_text(re.compile("Facoltativo: (aggiungi|manca) la foto del retro"))).to_be_visible()
        with errori.voce("riquadri"), nav.controllo(CASA, "riquadri", "testi dentro il bordo e miniature non allungate", ruolo):
            assert page.evaluate(FUORI, ".dashboardOnboardingCheck") == []
            for riquadro in page.locator(".dashboardThumbBox").all():
                assert riquadro.bounding_box()["height"] <= 140
        with errori.voce("nuovo lotto"), nav.controllo(CASA, "Crea un nuovo lotto", "si apre la creazione del lotto", ruolo, "{next_href}"):
            page.locator(".dashboardNextStep").get_by_role("link", name="Crea un nuovo lotto", exact=True).click()
            expect(page).to_have_url(re.compile("/app/new-wine$"))
            expect(testo_pagina(page)).to_contain_text(NUOVO_LOTTO)


@pytest.mark.parametrize("ruolo", NOMI)
def prova_g8_inviti_recenti(nav, db, ruolo):
    page, account = nav.page, persona(db, ruolo)
    email = f"una.cantina.con.un.indirizzo.lungo-{account['codice']}@example.test"
    entra(nav, account)
    page.goto("/studio")
    page.get_by_label("Email della cantina da invitare").fill(email)
    page.get_by_role("button", name="Invita una cantina").click()
    expect(page.get_by_text("Invito creato").first).to_be_visible()
    with Errori() as errori:
        scatta(nav, errori, ruolo, "area-con-invito", "/studio")
        with errori.voce("invito"), nav.controllo("/studio", "Inviti recenti", "tutto l'invito si legge senza scorrere di lato", ruolo):
            zona = page.get_by_role("region", name="Inviti alle cantine")
            assert zona.evaluate("e => e.scrollWidth <= e.clientWidth")
            riga = page.get_by_role("row").filter(has_text=email)
            expect(riga).to_contain_text("In attesa")
            pulsante = riga.get_by_role("button", name="Reinvia", exact=True)
            pulsante.scroll_into_view_if_needed()
            expect(pulsante).to_be_in_viewport(ratio=1)
        with errori.voce("reinvia"), nav.controllo("/studio", "Reinvia", "si ottiene un nuovo link", ruolo):
            # Si può reinviare un minuto dopo l'ultima email.
            db.execute("UPDATE invites SET last_sent_at=now()-interval '2 minutes' WHERE inviter_user_id=%s", (account["id"],))
            page.get_by_role("row").filter(has_text=email).get_by_role("button", name="Reinvia", exact=True).click()
            expect(testo_pagina(page)).to_contain_text("Nuovo link di invito")
