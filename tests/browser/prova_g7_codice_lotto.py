"""Lotto senza codice e vino senza nome: scheda e controllo finale portano al vero passo successivo, per ogni ruolo."""
from __future__ import annotations

import pytest
from aiuti_collaboratore import affida, collega_persona
from aiuti_etichette import CONTROLLO as TITOLO_CONTROLLO
from aiuti_etichette import FINE, collegamento_a, entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from passi_comuni2 import persona
from playwright.sync_api import expect
from prova_g4_sola_vista import nello_schermo
from strumenti import vino

pytestmark = pytest.mark.area("g7_codice_lotto")
SCHEDA, CONTROLLO = "/app/wine/…", "/app/wine/…/review"
RUOLI = ("cantina", "studio", "collaboratore", "admin")


@pytest.fixture
def al_lavoro(nav, db, cantina, prepara):  # noqa: F811
    """Vino completo di foto a cui manca una sola colonna, e persona del ruolo scelto gia' entrata."""
    def fai(ruolo: str, manca: str, *, modifica: bool = True) -> int:
        dati = prepara("foto")
        db.execute({"codice": "UPDATE qr_wines SET lot='' WHERE id=%s",
                    "nome": "UPDATE qr_wines SET wine_name='' WHERE id=%s"}[manca], (dati["w"],))
        account = cantina if ruolo == "cantina" else persona(db, ruolo)
        if ruolo == "admin":
            db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], account["id"]))
        elif ruolo != "cantina":
            collega_persona(db, cantina, account, modifica=modifica)
            affida(db, dati["l"], account, modifica=modifica)
        entra(nav, account)
        return dati["w"]
    return fai


def stato_qr(db, w):
    return db.execute("SELECT status FROM qr_items WHERE id=%s", (vino(db, w)["qr_item_id"],)).fetchone()["status"]


def pronta(page, w):
    page.goto(f"/app/wine/{w}")
    riquadro = page.locator("#stato-etichetta")
    expect(riquadro).to_contain_text("Etichetta pronta per la pubblicazione")
    expect(riquadro).not_to_contain_text("Dati mancanti")
    nello_schermo(page)
    return riquadro


@pytest.mark.parametrize("ruolo", ["cantina", "admin"])
def prova_g7_senza_codice_si_pubblica(nav, db, al_lavoro, ruolo):
    page, w = nav.page, al_lavoro(ruolo, "codice")
    for pagina, elemento in ((SCHEDA, "Pubblica"), (CONTROLLO, "Pubblica etichetta")):
        db.execute("UPDATE qr_items SET status='bozza' WHERE id=%s", (vino(db, w)["qr_item_id"],))
        riquadro = pronta(page, w)
        if pagina == CONTROLLO:
            page.goto(f"/app/wine/{w}/review")
            riquadro = page.locator("main")
        with nav.controllo(pagina, elemento, "senza codice lotto il vino viene pubblicato", ruolo):
            riquadro.get_by_role("button", name=elemento, exact=True).first.click()
            expect(testo_pagina(page)).to_contain_text(FINE)
            assert stato_qr(db, w) == "attiva"


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore"])
def prova_g7_senza_codice_chi_non_pubblica(nav, db, al_lavoro, ruolo):
    page, w = nav.page, al_lavoro(ruolo, "codice")
    pronta(page, w)
    with nav.controllo(SCHEDA, "Vai al controllo finale", "nessun dato manca e si legge chi pubblica", ruolo):
        collegamento_a(page, "Vai al controllo finale", f"/app/wine/{w}/review").click()
        expect(page.get_by_role("heading", name=TITOLO_CONTROLLO)).to_be_visible()
        expect(testo_pagina(page)).to_contain_text("Tutti i dati obbligatori sono presenti.")
        expect(testo_pagina(page)).to_contain_text("Solo la cantina proprietaria può pubblicare.")
        assert stato_qr(db, w) == "bozza"


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g7_senza_nome_si_scrive_all_assistenza(nav, al_lavoro, ruolo):
    page, w = nav.page, al_lavoro(ruolo, "nome")
    page.goto(f"/app/wine/{w}")
    expect(page.locator("#stato-etichetta")).to_contain_text("Dati mancanti: nome del vino")
    with nav.controllo(SCHEDA, "Vai al controllo finale", "il controllo spiega come avere il nome", ruolo):
        collegamento_a(page, "Vai al controllo finale", f"/app/wine/{w}/review").click()
        expect(page).to_have_url(f"{BASE}/app/wine/{w}/review")
        expect(testo_pagina(page)).to_contain_text("chiedi all’assistenza di aggiungerlo")
        nello_schermo(page)
    riga = page.locator("main .card ul li > a")
    expect(riga).to_have_count(1)
    testo = " ".join(riga.inner_text().split())
    assert testo.startswith("Nome del vino — "), testo
    for elemento, comando in ((testo, riga), ("Scrivi all’assistenza", page.get_by_role("link", name="Scrivi all’assistenza", exact=True).first)):
        with nav.controllo(CONTROLLO, elemento, "si apre la pagina con l'indirizzo dell'assistenza", ruolo):
            page.goto(f"/app/wine/{w}/review")
            comando.click()
            expect(page).to_have_url(f"{BASE}/support")
            expect(page.get_by_role("heading", name="Supporto e assistenza", level=1)).to_be_visible()
            expect(page.locator("main a[href^='mailto:']").first).to_be_visible()


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore"])
def prova_g7_senza_nome_chi_guarda_avvisa_la_cantina(nav, al_lavoro, ruolo):
    page, w = nav.page, al_lavoro(ruolo, "nome", modifica=False)
    page.goto(f"/app/wine/{w}")
    with nav.controllo(SCHEDA, "Vai al controllo finale", "si legge di avvisare la cantina, senza comandi da premere", ruolo):
        collegamento_a(page, "Vai al controllo finale", f"/app/wine/{w}/review").click()
        expect(testo_pagina(page)).to_contain_text("Avvisa la cantina: può chiedere all’assistenza di aggiungerlo.")
        expect(page.locator("main .card ul li > a")).to_have_count(0)
        nello_schermo(page)
