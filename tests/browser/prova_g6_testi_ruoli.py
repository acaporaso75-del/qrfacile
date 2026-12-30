"""Schede del vino e dell'etichetta e pagina degli accessi: pulsanti e scritte nuove, per ogni ruolo che li vede."""
from __future__ import annotations

import re

import pytest
from aiuti_collaboratore import affida, collega_persona, nuovo_collaboratore
from aiuti_etichette import (  # noqa: F401 - prepara e' una fixture
    NUOVA_ETICHETTA, SCHEDA, assegnato, collega, collegamento_a, crea_etichetta, entra, prepara, segui, testo_pagina,
)
from ambiente import BASE, VINO, crea_account
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g6_testi_ruoli")
PERMESSI = "può guardare, può modificare, può gestire le immagini, può scaricare il QR"
PERMESSI_LOTTO = "può guardare, può modificare, può gestire le immagini"
GREZZI = re.compile(r"\b(view|edit|media|export|publish|slug)\b|=true|=false", re.I)
DIRETTA = "Fatto: ora se ne occupa direttamente la cantina."


def nello_schermo(page):
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    larga, visibile = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    assert larga <= visibile, (larga, visibile)


@pytest.fixture
def chi_entra(db, cantina, nuovo_studio):
    """L'account del ruolo scelto, gia' in grado di lavorare per la cantina."""
    def fai(ruolo: str) -> dict:
        if ruolo == "cantina":
            return cantina
        if ruolo == "admin":
            admin = crea_account(db, "admin")
            db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], admin["id"]))
            return admin
        persona = nuovo_studio() if ruolo == "studio" else nuovo_collaboratore(db)
        collega_persona(db, cantina, persona)
        return persona
    return fai


@pytest.mark.parametrize("ruolo", ["cantina", "admin", "studio", "collaboratore"])
def prova_g6_pagina_pubblica_e_permessi(nav, db, prepara, chi_entra, nuovo_studio, cantina, ruolo):  # noqa: F811
    dati, page, account = prepara("pubblicato"), nav.page, chi_entra(ruolo)
    incaricato = account
    if ruolo in ("cantina", "admin"):
        incaricato = nuovo_studio()
        collega(db, cantina, incaricato)
    affida(db, dati["l"], incaricato)
    entra(nav, account)
    for pagina, indirizzo, nome in (("/app/wine/…", f"/app/wine/{dati['w']}", "Vedi etichetta pubblica"),
                                    ("/app/label/…", f"/app/label/{dati['l']}", "Apri pagina pubblica")):
        page.goto(indirizzo)
        with nav.controllo(pagina, nome, "si apre la pagina del QR con il vino", ruolo):
            nello_schermo(page)
            scheda = segui(page, collegamento_a(page, nome, f"/e/{dati['slug']}"))
            expect(scheda).to_have_url(re.compile(f"/e/{dati['slug']}"))
            expect(testo_pagina(scheda)).to_contain_text(VINO, use_inner_text=True)
            scheda.close()
    with nav.controllo("/app/label/…", "Permessi", "scritti in italiano semplice", ruolo):
        expect(page.locator("main")).to_contain_text(f"Permessi: {PERMESSI}", use_inner_text=True)
        expect(page.locator("main")).not_to_contain_text(GREZZI, use_inner_text=True)
    page.goto(f"/app/wine/{dati['w']}/access-center")
    with nav.controllo("/app/wine/…/access-center", "Torna al vino", "permessi in italiano, poi si torna alla scheda", ruolo):
        expect(page.locator(".accessWho")).to_contain_text(PERMESSI)
        expect(page.locator("main")).not_to_contain_text(GREZZI, use_inner_text=True)
        nello_schermo(page)
        collegamento_a(page, "Torna al vino", f"/app/wine/{dati['w']}").click()
        expect(testo_pagina(page)).to_contain_text(SCHEDA)


@pytest.mark.parametrize("ruolo", ["cantina", "admin"])
def prova_g6_chi_lavora_sul_lotto(nav, db, cantina, prepara, chi_entra, nuovo_studio, ruolo):  # noqa: F811
    dati, page, studio, persona = prepara("bozza"), nav.page, nuovo_studio(), nuovo_collaboratore(db)
    seconda = crea_etichetta(db, cantina, dati["w"], "back")
    collega(db, cantina, studio)
    collega_persona(db, cantina, persona)
    affida(db, dati["l"], studio)
    affida(db, seconda, persona)
    entra(nav, chi_entra(ruolo))
    pagina, riquadro = "/app/wine/…", page.locator("#gestione-grafica")

    def salva(scelta):
        if not riquadro.is_visible():
            page.locator("#altre-opzioni > summary").click()
        page.get_by_label("Gestione grafica").select_option(scelta)
        page.get_by_role("button", name="Salva", exact=True).click()

    page.goto(f"/app/wine/{dati['w']}#gestione-grafica")
    with nav.controllo(pagina, "Salva", "due persone diverse, poi «Gestisco io» le toglie e lo dice", ruolo):
        expect(riquadro).to_contain_text("Etichette affidate a persone diverse: ")
        expect(riquadro).to_contain_text(persona["email"])
        nello_schermo(page)
        salva("self")
        expect(page.get_by_text(DIRETTA)).to_be_visible()
        assert assegnato(db, dati["l"]) is None and assegnato(db, seconda) is None
    with nav.controllo(pagina, "Salva", "il collaboratore riceve il lotto e il messaggio non lo chiama solo studio", ruolo):
        salva(f"studio:{persona['id']}")
        expect(page.get_by_text("Studio o collaboratore assegnato al lotto")).to_be_visible()
        assert assegnato(db, dati["l"])[0] == assegnato(db, seconda)[0] == persona["id"]
    page.goto(f"/app/wine/{dati['w']}/access-center")
    with nav.controllo("/app/wine/…/access-center", "permessi", "dopo l'assegnazione dal lotto non si promette il QR", ruolo):
        expect(page.locator(".accessWho").first).to_contain_text(PERMESSI_LOTTO)
        expect(page.locator(".accessWho").first).not_to_contain_text("può scaricare il QR")
    page.goto(f"/app/wine/{dati['w']}#gestione-grafica")
    with nav.controllo(pagina, "Salva", "chi non è più collegato viene rifiutato e la pagina dice che cosa fare", ruolo):
        db.execute("UPDATE studio_clients SET can_view=FALSE WHERE studio_user_id=%s", (studio["id"],))
        salva(f"studio:{studio['id']}")
        expect(page.get_by_text("non è collegato alla cantina")).to_be_visible()
        assert assegnato(db, dati["l"])[0] == persona["id"]


@pytest.mark.parametrize("ruolo", ["cantina", "admin"])
def prova_g6_lotto_senza_etichette(nav, bozza, chi_entra, ruolo):
    page = nav.page
    entra(nav, chi_entra(ruolo))
    page.goto(f"/app/wine/{bozza}/access-center")
    with nav.controllo("/app/wine/…/access-center", "Torna al vino", "senza etichette dice dove aggiungerne una", ruolo):
        expect(testo_pagina(page)).to_contain_text("apri «Altre opzioni» e premi «+ Etichetta»")
        nello_schermo(page)
        collegamento_a(page, "Torna al vino", f"/app/wine/{bozza}").click()
        expect(page).to_have_url(f"{BASE}/app/wine/{bozza}")
    with nav.controllo("/app/wine/…", "+ Etichetta", "la strada indicata porta alla nuova etichetta", ruolo):
        expect(page.locator(".wineHubEmptyLabels")).to_contain_text("apri «Altre opzioni» e premi «+ Etichetta»")
        page.get_by_text("Altre opzioni", exact=True).click()
        expect(page.locator("#gestione-grafica")).to_contain_text("Questo lotto non ha ancora etichette")
        page.get_by_role("link", name="+ Etichetta", exact=True).click()
        expect(testo_pagina(page)).to_contain_text(NUOVA_ETICHETTA)
