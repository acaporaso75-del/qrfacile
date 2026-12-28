"""Cantina: ogni pulsante del percorso del vino porta all'indirizzo intero atteso, dal cruscotto alla tipografia."""
from __future__ import annotations

import pytest
from aiuti_cantina import al_passo  # noqa: F401 - al_passo e' una fixture condivisa
from aiuti_etichette import RICERCA, SCHEDA, arrivo, entra, prepara  # noqa: F401 - prepara e' una fixture condivisa
from ambiente import BASE
from playwright.sync_api import expect
from prova_cantina_percorso import PASSI, RIGHE, aperta
from strumenti import vino

pytestmark = pytest.mark.area("g4_vino_percorso")
CRUSCOTTO, SCHEDA_VINO, FINALE, INVIO = "/app/dashboard", "/app/wine/…", "/app/wine/…/review", "/app/print/send"
# I passi che chiedono un dato del lotto: i primi due vengono prima del lotto, l'ultimo quando non manca nulla.
DA_COMPLETARE = ("ingredienti", "nutrizione", "imballaggi", "foto")


@pytest.mark.parametrize("passo", list(PASSI))
def prova_continua_dal_cruscotto(nav, cantina, al_passo, passo):  # noqa: F811
    dati, page = al_passo(passo), nav.page
    etichetta, href, testo = PASSI[passo]
    href = href.format(**dati)
    entra(nav, cantina)
    page.goto(CRUSCOTTO)
    with nav.controllo(CRUSCOTTO, f"Continua: {etichetta}", f"si apre {BASE}{href} con il passo da fare"):
        page.get_by_role("link", name=f"Continua: {etichetta}", exact=True).click()
        expect(page).to_have_url(arrivo(BASE + href))
        aperta(page, href, testo)


@pytest.mark.parametrize("passo,pulsante,pagina", [
    ("ingredienti", "Completa i dati obbligatori", "compliance"), ("foto", "Carica la foto dell’etichetta", "images"),
], ids=["dati", "foto"])
def prova_pulsante_nella_scheda_del_cruscotto(nav, db, cantina, al_passo, passo, pulsante, pagina):  # noqa: F811
    """Il pulsante della scheda del vino, non il consiglio con lo stesso nome; la scheda intorno non ruba il clic."""
    dati, page = al_passo(passo), nav.page
    href = f"/app/wine/{dati['w']}/{pagina}"
    entra(nav, cantina)
    page.goto(CRUSCOTTO)
    with nav.controllo(CRUSCOTTO, pulsante, f"dalla scheda del vino si apre {BASE}{href}"):
        page.locator(f"#wine-{dati['w']}").get_by_role("link", name=pulsante, exact=True).click()
        expect(page).to_have_url(arrivo(BASE + href))
        aperta(page, href, PASSI[passo][2])
        assert vino(db, dati["w"])["status"] == "bozza"


@pytest.mark.parametrize("passo", DA_COMPLETARE)
def prova_continua_dalla_scheda_del_vino(nav, cantina, al_passo, passo):  # noqa: F811
    dati, page = al_passo(passo), nav.page
    _, href, testo = PASSI[passo]
    href = href.format(**dati)
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}")
    with nav.controllo(SCHEDA_VINO, "Continua compilazione", f"si apre {BASE}{href}, il primo dato che manca"):
        page.get_by_role("link", name="Continua compilazione", exact=True).first.click()
        expect(page).to_have_url(arrivo(BASE + href))
        aperta(page, href, testo)


@pytest.mark.parametrize("stato", list(RIGHE))
def prova_completa_i_dati_dal_controllo_finale(nav, cantina, al_passo, stato):  # noqa: F811
    dati, page = al_passo(stato), nav.page
    href, testo = f"/app/wine/{dati['w']}/compliance#{RIGHE[stato][0][1]}", PASSI[stato][2]
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/review")
    with nav.controllo(FINALE, "Completa i dati", f"si apre {BASE}{href}, il primo dato che manca"):
        page.get_by_role("link", name="Completa i dati", exact=True).first.click()
        expect(page).to_have_url(arrivo(BASE + href))
        aperta(page, href, testo)


@pytest.mark.parametrize("da,testo", [("/app/labels/search", RICERCA), ("/app/wine/{w}", SCHEDA)], ids=["ricerca", "vino"])
def prova_ritorni_dalla_tipografia(nav, posta, cantina, prepara, da, testo):  # noqa: F811
    dati, page, email = prepara("bozza"), nav.page, f"g4-{cantina['codice']}@example.test"
    da = da.format(**dati)
    casa = f"{INVIO}?slug={dati['slug']}&back={da}"
    entra(nav, cantina)
    page.goto(casa)
    with nav.controllo(INVIO, "Indietro", f"prima dell'invio si torna a {BASE}{da} e nessuna email parte"):
        page.get_by_label("Email tipografia").fill(email)
        page.locator(".topbar-actions").get_by_role("link", name="Indietro", exact=True).click()
        expect(page).to_have_url(arrivo(BASE + da))
        aperta(page, da, testo)
        assert posta.per(email) == []
    page.goto(casa)
    page.get_by_label("Email tipografia").fill(email)
    page.get_by_role("button", name="Invia", exact=True).click()
    expect(page.get_by_role("status")).to_contain_text("Email inviata alla tipografia")
    with nav.controllo(INVIO, "Torna indietro", f"dopo l'invio si torna a {BASE}{da} con una sola email spedita"):
        page.get_by_role("link", name="Torna indietro", exact=True).click()
        expect(page).to_have_url(arrivo(BASE + da))
        aperta(page, da, testo)
        assert len(posta.attendi(email)) == 1
