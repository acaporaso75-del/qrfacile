"""Stampa in cantina quando il lotto non e' pronto: che cosa manca, il pulsante per rimediare e il ritorno al lotto, per ogni ruolo."""
from __future__ import annotations

import pytest
from aiuti_etichette import CONTROLLO, SCHEDA, entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from passi_comuni2 import INTERNI, da_lavoro, persona
from playwright.sync_api import expect
from prova_g5_admin_cantina import nello_schermo
from prova_stampa_gs1 import STAMPA, app, ean  # noqa: F401 - app con la stampa GS1 accesa

pytestmark = pytest.mark.area("g8_ruoli_stampa")
PAGINA, FORMATI, FINALE, LOTTO = "/app/wine/…/stampa", "Apri Formati ed EAN", "Vai al controllo finale", "Torna al lotto"


@pytest.fixture(params=["cantina", *INTERNI])
def non_pronto(request, nav, db, cantina, prepara):  # noqa: F811
    """Apre la stampa di un lotto senza EAN, oppure con l'EAN ma non ancora pubblicato."""
    ruolo = request.param

    def apri(stato, detto):
        dati = prepara(stato)
        if stato != "pubblicato":
            db.execute("INSERT INTO wine_gs1_lots (wine_id, gtin, lot) VALUES (%s,%s,'L01')", (dati["w"], "0" + ean(cantina["id"])))
        account = cantina if ruolo == "cantina" else persona(db, ruolo)
        if ruolo != "cantina":
            da_lavoro(db, account, cantina, dati["l"])
            db.execute("UPDATE studio_clients SET can_create=TRUE WHERE studio_user_id=%s", (account["id"],))
        entra(nav, account)
        nav.ammetti("409")
        vino = f"/app/wine/{dati['w']}"

        def stampa():
            assert nav.page.goto(f"{vino}/stampa").status == 409
            expect(nav.page.get_by_role("heading", name=STAMPA, exact=True)).to_be_visible()
            # Chi pubblica cambia con il ruolo, e cosi' la prima parte della frase: qui conta che cosa manca.
            expect(nav.page.locator("main")).to_contain_text(detto)
            nello_schermo(nav.page)
        return ruolo, vino, stampa
    return apri


def scheda_del_lotto(page, vino):
    expect(page).to_have_url(BASE + vino)
    expect(testo_pagina(page)).to_contain_text(SCHEDA)


def prova_g8_stampa_senza_ean(nav, cantina, non_pronto):
    page, (ruolo, vino, stampa) = nav.page, non_pronto("pubblicato", "Questo lotto non ha un codice a barre (EAN)")
    stampa()
    with nav.controllo(PAGINA, FORMATI, "senza EAN: si aprono i formati della cantina, o la scelta della cantina", ruolo):
        page.locator("main").get_by_role("link", name=FORMATI, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/wine-formats")
        if ruolo in ("cantina", "admin"):
            expect(page.get_by_role("heading", name="Formati ed EAN", exact=True)).to_be_visible()
        else:
            expect(page.get_by_role("heading", name="Scegli la cantina", exact=True)).to_be_visible()
            expect(page.get_by_role("link", name=cantina["nome"], exact=True)).to_be_visible()
    stampa()
    with nav.controllo(PAGINA, LOTTO, "senza EAN: si riapre la scheda del lotto", ruolo):
        page.locator("main").get_by_role("link", name=LOTTO, exact=True).click()
        scheda_del_lotto(page, vino)


def prova_g8_stampa_prima_di_pubblicare(nav, non_pronto):
    page, (ruolo, vino, stampa) = nav.page, non_pronto("foto", "potrai stampare il codice")
    stampa()
    with nav.controllo(PAGINA, FINALE, "lotto non pubblicato: si apre il controllo finale", ruolo):
        page.locator("main").get_by_role("link", name=FINALE, exact=True).click()
        expect(page).to_have_url(f"{BASE}{vino}/review")
        expect(testo_pagina(page)).to_contain_text(CONTROLLO)
    stampa()
    with nav.controllo(PAGINA, LOTTO, "lotto non pubblicato: si riapre la scheda del lotto", ruolo):
        page.locator("main").get_by_role("link", name=LOTTO, exact=True).click()
        scheda_del_lotto(page, vino)
