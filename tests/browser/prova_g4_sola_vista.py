"""Dati e foto del vino: chi può solo guardare legge tutto senza pulsanti di modifica, chi può modificare li usa."""
from __future__ import annotations

import re

import pytest
from aiuti_collaboratore import affida, collega_persona, crea_lotto, nuovo_collaboratore, rifiutata
from aiuti_etichette import CONTROLLO, entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture condivisa
from playwright.sync_api import expect
from prova_primo_qr import carica, figura, sezione

pytestmark = pytest.mark.area("g4_sola_vista")
DATI, FOTO = "/app/wine/…/compliance", "/app/wine/…/images"
INVITI = re.compile("Completa i dati|Carica la foto|aggiungi la foto|Riparti da|Torna a correggere|Prima di pubblicare completa|Carica o sostituisci")
RUOLI = {"studio": "studio", "collaborator": "collaboratore"}
# Comandi ancora utilizzabili nella pagina, oltre a quelli per spostarsi fra le sezioni e uscire.
COMANDI = """() => [...document.querySelectorAll('main :is(button, input:not([type=hidden]), select, textarea):enabled')]
  .filter(e => !e.closest('[role=tablist], form[action="/logout"]') && !e.matches('.qrfSectionNext'))
  .map(e => e.name || e.textContent.trim())"""


def solo_guardare(cantina):
    return f"Qui puoi solo guardare: se vuoi modificare, chiedi alla {cantina['nome']} il permesso di modifica."


@pytest.fixture(params=list(RUOLI))
def persona(request, db, nuovo_studio):
    account = nuovo_studio() if request.param == "studio" else nuovo_collaboratore(db)
    return {**account, "ruolo": RUOLI[request.param]}


@pytest.fixture
def affidato(db, cantina, prepara, persona):  # noqa: F811
    def fai(*, modifica: bool, stato: str = "foto") -> dict:
        dati = prepara(stato)
        collega_persona(db, cantina, persona, modifica=modifica)
        affida(db, dati["l"], persona, modifica=modifica)
        return dati
    return fai


def allergeni(db, w):
    return {r["nome"] for r in db.execute(
        """SELECT COALESCE(m.name, a.custom_text) AS nome FROM wine_allergens a
           LEFT JOIN allergens_master m ON m.id=a.allergen_id WHERE a.wine_id=%s""", (w,))}


def foto_salvate(db, w):
    return {r["kind"] for r in db.execute("SELECT kind FROM wine_assets WHERE wine_id=%s", (w,))}


def nello_schermo(page):
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    larga, visibile = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    assert larga <= visibile, (larga, visibile)


def prova_g4_chi_guarda(nav, db, cantina, persona, affidato):
    page, dati, ruolo = nav.page, affidato(modifica=False), persona["ruolo"]
    w = dati["w"]
    entra(nav, persona)
    page.goto(f"/app/wine/{w}/compliance")
    with nav.controllo(DATI, "pagina in sola vista", "dati leggibili, spiegazione e nessun comando di modifica", ruolo):
        expect(page.get_by_text(solo_guardare(cantina), exact=True)).to_be_visible()
        expect(page.locator(".complianceChip", has_text="Solfiti")).to_be_visible()
        assert page.evaluate(COMANDI) == []
        nello_schermo(page)
    for chiave, avanti, campo, valore in (
        ("nutrition", "Avanti: Valori nutrizionali", "#nutrition-energy-kj", "312"),
        ("recycling", "Avanti: Bottiglia e imballaggi", "input[name=rec_bottle_code]", "GL 71"),
        ("more", "Avanti: Altre opzioni", "#f-public_theme", "minimal"),
    ):
        with nav.controllo(DATI, avanti, "si passa alla sezione dopo: valori visibili ma non modificabili", ruolo):
            page.get_by_role("button", name=avanti, exact=True).click()
            expect(page.locator(f"[data-tab={chiave}]")).to_have_attribute("aria-selected", "true")
            expect(page.locator(campo)).to_be_visible()
            expect(page.locator(campo)).to_have_value(valore)
            expect(page.locator(campo)).to_be_disabled()
            assert page.evaluate(COMANDI) == []
            nello_schermo(page)
    for nome in ("Salva", "Calcola", "Ripristina suggerimento", "Aggiungi allergene", "Rimuovi", "Bottiglia verde"):
        expect(page.locator("main").get_by_role("button", name=re.compile(f"^{nome}"))).to_have_count(0)
    with nav.controllo(DATI, "Indietro", "si torna alle foto", ruolo):
        page.locator(".complianceActions").get_by_role("link", name="Indietro", exact=True).click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/images$"))
    with nav.controllo(FOTO, "pagina in sola vista", "foto visibile, spiegazione e nessun comando di modifica", ruolo):
        expect(page.get_by_text(solo_guardare(cantina), exact=True)).to_be_visible()
        expect(page.get_by_role("img", name=re.compile("^Fronte"))).to_be_visible()
        assert page.evaluate(COMANDI) == []
        expect(page.get_by_text("Salva e continua")).to_have_count(0)
        nello_schermo(page)
    with nav.controllo(FOTO, "Continua", "si apre il controllo finale", ruolo):
        page.get_by_role("link", name="Continua", exact=True).click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/review$"))
        expect(testo_pagina(page)).to_contain_text(CONTROLLO, use_inner_text=True, ignore_case=True)
    with nav.controllo("/app/label/…/image", "pagina in sola vista", "nessun modulo e si legge a chi chiedere", ruolo):
        page.goto(f"/app/label/{dati['l']}/image")
        expect(page.get_by_text(f"Chiedilo alla {cantina['nome']}.")).to_be_visible()
        expect(page.locator("input[type=file]")).to_have_count(0)


def prova_g4_cruscotto_di_chi_crea_ma_non_modifica(nav, db, cantina, persona):
    page, w = nav.page, crea_lotto(db, cantina, "Fiano Da Guardare", "G6")
    collega_persona(db, cantina, persona, modifica=False, crea=True)
    entra(nav, persona)
    page.goto("/app/dashboard")
    scheda = page.locator(f"#wine-{w}")
    with nav.controllo("/app/dashboard", "Guarda i dati", "niente invito a completare: si aprono i dati in sola vista", persona["ruolo"]):
        expect(page.get_by_text(INVITI)).to_have_count(0)
        nello_schermo(page)
        scheda.get_by_role("link", name="Guarda i dati", exact=True).click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/compliance$"))
        expect(page.get_by_text(solo_guardare(cantina), exact=True)).to_be_visible()
        assert page.evaluate(COMANDI) == []


def consigliato(page, nome):
    return page.locator(".dashboardNextActions").get_by_role("link", name=nome, exact=True)


def prova_g4_passi_di_chi_guarda(nav, db, cantina, persona, affidato):
    """Cruscotto intero, foto e controllo finale: solo passi che chi guarda può fare davvero."""
    page, dati, ruolo = nav.page, affidato(modifica=False, stato="completo"), persona["ruolo"]
    w = dati["w"]
    entra(nav, persona)
    page.goto("/app/dashboard")
    with nav.controllo("/app/dashboard", "Guarda le foto", "passo consigliato: si aprono le foto, nessun invito a caricarle", ruolo):
        expect(page.get_by_text(INVITI)).to_have_count(0)
        nello_schermo(page)
        consigliato(page, "Guarda le foto").click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/images$"))
        expect(page.get_by_text(solo_guardare(cantina), exact=True)).to_be_visible()
    with nav.controllo(FOTO, "Dati obbligatori Guarda i dati del vino", "il percorso parla a chi guarda e apre i dati", ruolo):
        expect(page.get_by_role("link", name="Immagini Guarda fronte e retro", exact=True)).to_be_visible()
        page.get_by_role("link", name="Dati obbligatori Guarda i dati del vino", exact=True).click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/compliance$"))
        expect(page.get_by_text(solo_guardare(cantina), exact=True)).to_be_visible()
    db.execute("DELETE FROM wine_ingredients WHERE wine_id=%s", (w,))
    page.goto("/app/dashboard")
    with nav.controllo("/app/dashboard", "Guarda i dati", "passo consigliato: dice che cosa manca e apre i dati", ruolo):
        expect(page.get_by_text(INVITI)).to_have_count(0)
        consigliato(page, "Guarda i dati").click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/compliance$"))
    page.goto(f"/app/wine/{w}/review")
    with nav.controllo("/app/wine/…/review", "Guarda i dati", "niente inviti a correggere: si aprono i dati", ruolo):
        expect(page.get_by_text(INVITI)).to_have_count(0)
        nello_schermo(page)
        page.get_by_role("link", name="Guarda i dati", exact=True).click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/compliance$"))


def prova_g4_passi_di_chi_modifica(nav, persona, affidato):
    page, dati, ruolo = nav.page, affidato(modifica=True, stato="bozza"), persona["ruolo"]
    w = dati["w"]
    entra(nav, persona)
    page.goto("/app/dashboard")
    with nav.controllo("/app/dashboard", "Completa i dati obbligatori", "passo consigliato: si aprono i dati da compilare", ruolo):
        expect(page.get_by_text("Guarda i dati")).to_have_count(0)
        consigliato(page, "Completa i dati obbligatori").click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/compliance$"))
        expect(page.get_by_role("button", name="Aggiungi ingrediente", exact=True)).to_be_visible()
    for nome, indirizzo in (("Completa i dati", "compliance#ingredienti"), ("Torna a correggere", "compliance")):
        page.goto(f"/app/wine/{w}/review")
        with nav.controllo("/app/wine/…/review", nome, "si aprono i dati da correggere", ruolo):
            page.get_by_role("link", name=nome, exact=True).first.click()
            expect(page).to_have_url(re.compile(f"/app/wine/{w}/{indirizzo}$"))
            expect(page.get_by_role("button", name="Aggiungi ingrediente", exact=True)).to_be_visible()


def prova_g4_permesso_tolto_a_pagina_aperta(nav, db, persona, affidato):
    """I pulsanti sono quelli di prima: il server rifiuta, lo spiega e non salva nulla."""
    page, dati, ruolo = nav.page, affidato(modifica=True), persona["ruolo"]
    w = dati["w"]
    entra(nav, persona)
    nav.ammetti("403")
    altra = nav.contesto.new_page()
    page.goto(f"/app/wine/{w}/compliance")
    altra.goto(f"/app/wine/{w}/images")
    db.execute("UPDATE studio_clients SET can_edit=FALSE WHERE studio_user_id=%s", (persona["id"],))
    prima = allergeni(db, w), foto_salvate(db, w)
    with nav.controllo(DATI, "Aggiungi allergene", "permesso tolto: rifiutato con la spiegazione, niente salvato", ruolo):
        page.get_by_role("textbox", name="Aggiungi allergene").fill("Latte")
        page.get_by_role("button", name="Aggiungi allergene", exact=True).click()
        expect(page.get_by_role("heading", name="Accesso non consentito")).to_be_visible()
        assert (allergeni(db, w), foto_salvate(db, w)) == prima
    with nav.controllo(FOTO, "Carica la foto del retro", "permesso tolto: non viene salvata e lo dice", ruolo):
        carica(altra, "back", "retro.png", "image/png", figura("PNG", "#1f4d3a"))
        expect(altra.locator(".note-err[role=alert]")).to_contain_text(
            "Foto non caricata: non hai il permesso di modificare questo vino. Chiedilo alla cantina.")
        assert (allergeni(db, w), foto_salvate(db, w)) == prima
    with nav.controllo("/app/wine/…", "invii in sola vista", "ogni modifica è rifiutata dal server", ruolo):
        page.goto(f"/app/wine/{w}/review")
        for azione, campi in (("images/delete", {"kind": "front"}), ("compliance/save", {"extra_ingredients": "Intruso"}),
                              ("compliance/remove-allergen", {"name": "Solfiti"})):
            rifiutata(page, f"/app/wine/{w}/{azione}", campi)
        assert (allergeni(db, w), foto_salvate(db, w)) == prima


def prova_g4_chi_modifica(nav, db, persona, affidato):
    page, dati, ruolo = nav.page, affidato(modifica=True), persona["ruolo"]
    w = dati["w"]
    entra(nav, persona)
    page.goto(f"/app/wine/{w}/compliance")
    expect(page.get_by_text("Qui puoi solo guardare")).to_have_count(0)
    with nav.controllo(DATI, "Aggiungi allergene", "allergene salvato", ruolo):
        page.get_by_role("textbox", name="Aggiungi allergene").fill("Latte")
        page.get_by_role("button", name="Aggiungi allergene", exact=True).click()
        expect(page.get_by_text("Allergene aggiunto")).to_be_visible()
        assert allergeni(db, w) == {"Solfiti", "Latte"}
    with nav.controllo(DATI, "Rimuovi Latte", "allergene tolto", ruolo):
        page.get_by_role("button", name="Rimuovi Latte", exact=True).click()
        expect(page.get_by_text("Allergene rimosso")).to_be_visible()
        assert allergeni(db, w) == {"Solfiti"}
    with nav.controllo(DATI, "Salva", "valore nutrizionale cambiato e salvato", ruolo):
        sezione(page, "nutrition")
        for campo, valore in (("energy-kj", "320"), ("energy-kcal", "77"), ("fat", "0"), ("saturates", "0"),
                              ("carbs", "0,5"), ("sugars", "0,2"), ("protein", "0"), ("salt", "0")):
            page.locator(f"#nutrition-{campo}").fill(valore)
        page.get_by_role("button", name="Salva", exact=True).click()
        expect(page.locator("#page-message")).to_contain_text("Dati salvati correttamente")
        assert db.execute("SELECT energy_kj FROM wine_nutrition WHERE wine_id=%s", (w,)).fetchone()["energy_kj"] == 320
    page.goto(f"/app/wine/{w}/images")
    with nav.controllo(FOTO, "Carica la foto del retro", "foto salvata", ruolo):
        carica(page, "back", "retro.png", "image/png", figura("PNG", "#1f4d3a"))
        expect(page.get_by_text("Foto caricata.")).to_be_visible()
        assert foto_salvate(db, w) == {"front", "back"}
    with nav.controllo(FOTO, "Elimina", "tolta solo la foto del retro", ruolo):
        page.locator("article.imagesCard", has=page.locator("#image-upload-back")).get_by_role("button", name="Elimina", exact=True).click()
        expect(page.get_by_text("Foto eliminata.")).to_be_visible()
        assert foto_salvate(db, w) == {"front"}
