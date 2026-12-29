"""Vino: sezioni dei dati, «Guarda», righe del controllo finale e riquadro dello stato dei dati, per ogni ruolo previsto."""
from __future__ import annotations

import re

import pytest
from aiuti_collaboratore import affida
from aiuti_etichette import DATI, FOTO, REPORT, RIGA_NUTRIZIONE, arrivo, collega, entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from passi_comuni2 import da_lavoro, persona
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g6_voci_vino")
SCHEDA, COMPILA, CONTROLLO = "/app/wine/…", "/app/wine/…/compliance", "/app/wine/…/review"
TUTTI = ("cantina", "studio", "collaboratore", "admin")
FOTO_VISTA = "Qui trovi le immagini dell’etichetta"
DETTAGLIO = "Vedi il dettaglio dei controlli →"
API = "GET /api/wines/…/compliance-report"
# chiave, nome e riquadro di ogni sezione, nell'ordine della pagina
SEZIONI = (("ingredients", "Ingredienti e allergeni", "#ingredienti"), ("nutrition", "Valori nutrizionali", "#nutrizione"),
           ("recycling", "Bottiglia e imballaggi", "#riciclabilita"), ("more", "Altre opzioni", "#altre-opzioni"))


@pytest.fixture
def pronto(nav, db, cantina, prepara):  # noqa: F811
    """Vino nello stato scelto e persona gia' entrata, con o senza il permesso di modifica."""
    def fai(ruolo: str, stato: str, *, modifica: bool = True) -> dict:
        dati = prepara(stato)
        account = cantina if ruolo == "cantina" else persona(db, ruolo)
        if ruolo == "admin":
            da_lavoro(db, account, cantina, dati["l"])
        elif ruolo != "cantina":
            collega(db, cantina, account, modifica=modifica)
            affida(db, dati["l"], account, modifica=modifica)
        entra(nav, account)
        return dati
    return fai


def sezione_aperta(page, chiave):
    """Si vede solo il riquadro di questa sezione, e solo il suo pulsante risulta scelto."""
    for altra, _, riquadro in SEZIONI:
        expect(page.locator(f"#tab-{altra}")).to_have_attribute("aria-selected", str(altra == chiave).lower())
        expect(page.locator(riquadro)).to_be_visible(visible=altra == chiave)


@pytest.mark.parametrize("stato", ["bozza", "completo"])
@pytest.mark.parametrize("ruolo", TUTTI)
def prova_sezioni_dei_dati(nav, pronto, ruolo, stato):
    """Il pulsante porta il numero finche' mancano dati e il segno di spunta quando la sezione e' completa."""
    page, dati = nav.page, pronto(ruolo, stato)
    fatte = 3 if stato == "completo" else 0  # «Altre opzioni» e' facoltativa: tiene sempre il numero
    page.goto(f"/app/wine/{dati['w']}/compliance")
    sezione_aperta(page, "ingredients")
    for indice in (1, 2, 3, 0):
        chiave, nome, _ = SEZIONI[indice]
        segno = "✓" if indice < fatte else str(indice + 1)
        elemento = f"{segno} {nome}"
        with nav.controllo(COMPILA, elemento, f"si vede solo la sezione {nome}", ruolo):
            pulsante = page.locator(f".qrfSectionTabs #tab-{chiave}")
            expect(pulsante).to_have_text(f"{segno}{nome}")
            assert ("done" in (pulsante.get_attribute("class") or "")) == (segno == "✓")
            pulsante.click()
            sezione_aperta(page, chiave)
        assert nav.clic[-1]["pulsante"] == elemento


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore"])
def prova_guarda_le_immagini(nav, pronto, ruolo):
    page, dati = nav.page, pronto(ruolo, "foto", modifica=False)
    for lato in ("Fronte", "Retro"):
        with nav.controllo(SCHEDA, "Guarda", f"{lato}: si aprono le immagini, senza comandi per cambiarle", ruolo):
            page.goto(f"/app/wine/{dati['w']}")
            riquadro = page.locator(".wineHubAssetCard").filter(has=page.locator(".h2", has_text=lato))
            expect(riquadro.get_by_role("link", name="Gestisci", exact=True)).to_have_count(0)
            riquadro.get_by_role("link", name="Guarda", exact=True).click()
            expect(page).to_have_url(f"{BASE}/app/wine/{dati['w']}/images")
            expect(testo_pagina(page)).to_contain_text(FOTO_VISTA)
            expect(page.locator("main input[type=file]")).to_have_count(0)


@pytest.mark.parametrize("ruolo", TUTTI)
def prova_chi_modifica_non_vede_guarda(nav, pronto, ruolo):
    """Con il permesso di modifica, che cantina e amministratore hanno sempre, il pulsante e' «Gestisci»."""
    page, dati = nav.page, pronto(ruolo, "foto")
    with nav.controllo(SCHEDA, "Gestisci", "si aprono le immagini, da cambiare", ruolo):
        page.goto(f"/app/wine/{dati['w']}")
        expect(page.locator("main").get_by_role("link", name="Guarda", exact=True)).to_have_count(0)
        comandi = page.locator(".wineHubAssetCard").get_by_role("link", name="Gestisci", exact=True)
        expect(comandi).to_have_count(2)
        comandi.first.click()
        expect(page).to_have_url(f"{BASE}/app/wine/{dati['w']}/images")
        expect(testo_pagina(page)).to_contain_text(FOTO)


def corregge(page, dati, href):
    """Aperta la pagina dei dati proprio sulla sezione che corregge la riga."""
    expect(page).to_have_url(arrivo(href))
    expect(testo_pagina(page)).to_contain_text(DATI)
    sezione_aperta(page, next(chiave for chiave, _, riquadro in SEZIONI if href == f"/app/wine/{dati['w']}/compliance{riquadro}"))


@pytest.mark.parametrize("ruolo", TUTTI)
def prova_controllo_finale_dati_mancanti(nav, pronto, ruolo):
    """Un dato mai scritto: la riga e' il nome del dato; per i valori nutrizionali dice anche quali mancano."""
    page, dati = nav.page, pronto(ruolo, "bozza")
    for elemento, riquadro in (("Ingredienti", "#ingredienti"), ("Allergeni", "#ingredienti"),
                               (RIGA_NUTRIZIONE, "#nutrizione"), ("Riciclabilità", "#riciclabilita")):
        href = f"/app/wine/{dati['w']}/compliance{riquadro}"
        with nav.controllo(CONTROLLO, elemento, f"si apre la sezione {riquadro}", ruolo):
            page.goto(f"/app/wine/{dati['w']}/review")
            riga = page.locator("main .card ul li").get_by_role("link", name=elemento, exact=True)
            expect(riga).to_have_text(elemento)
            expect(riga).to_have_attribute("href", href)
            riga.click()
            corregge(page, dati, href)


@pytest.mark.parametrize("ruolo", TUTTI)
def prova_controllo_finale_dati_da_correggere(nav, db, pronto, ruolo):
    """Un dato scritto ma sbagliato: dopo il nome c'e' la spiegazione."""
    page, dati = nav.page, pronto(ruolo, "completo")
    db.execute("UPDATE wine_recycle_items SET code='PAP 22' WHERE wine_id=%s", (dati["w"],))  # vetro con il codice della carta
    db.execute("UPDATE wine_nutrition SET energy_kcal=82 WHERE wine_id=%s", (dati["w"],))  # poco coerente con 312 kJ
    page.goto(f"/app/wine/{dati['w']}/review")
    righe = page.locator("main .card ul li > a")
    expect(righe).to_have_count(2)
    voci = [(" ".join(r.inner_text().split()), r.get_attribute("href")) for r in righe.all()]
    assert {href.partition("#")[2] for _, href in voci} == {"nutrizione", "riciclabilita"}
    for numero, (elemento, href) in enumerate(voci):
        nome, trattino, spiegazione = elemento.partition(" — ")
        assert nome and trattino and spiegazione, elemento
        with nav.controllo(CONTROLLO, elemento, f"si apre {href}", ruolo):
            page.goto(f"/app/wine/{dati['w']}/review")
            righe.nth(numero).click()
            corregge(page, dati, href)


@pytest.mark.parametrize("stato", ["bozza", "completo"])
@pytest.mark.parametrize("ruolo", TUTTI)
def prova_riquadro_con_il_report(nav, pronto, ruolo, stato):
    page, dati = nav.page, pronto(ruolo, stato)
    richiesta = f"{BASE}/api/wines/{dati['w']}/compliance-report"
    with nav.controllo(COMPILA, DETTAGLIO, f"{stato}: il riquadro dice le stesse cose del report, che poi si apre", ruolo):
        with page.expect_response(richiesta) as risposta:
            page.goto(f"/app/wine/{dati['w']}/compliance")
        report, riquadro = risposta.value.json(), page.locator("#qrf-score-widget")
        assert report["publishable"] == (stato == "completo")
        mancano = len(report["mandatory_missing"])
        assert mancano == (0 if stato == "completo" else 4)
        expect(page.locator(".complianceHero .complianceStatusChip.todo")).to_have_count(mancano)
        expect(riquadro.locator(".qrfScoreBig")).to_have_text(
            "✓ Tutti i dati obbligatori sono presenti" if report["publishable"]
            else f"Mancano {mancano} dati obbligatori")
        riquadro.get_by_role("link", name=DETTAGLIO, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/wine/{dati['w']}/compliance-report")
        expect(testo_pagina(page)).to_contain_text(REPORT)
    assert [r["stato"] for r in nav.risposte if r["richiesta"] == API] == [200]


@pytest.mark.parametrize("ruolo", TUTTI)
def prova_riquadro_senza_il_report(nav, db, pronto, ruolo):
    """L'errore e' vero e lo da' l'app: durante la sola richiesta del riquadro le manca una tabella."""
    page, dati = nav.page, pronto(ruolo, "completo")
    richiesta = f"{BASE}/api/wines/{dati['w']}/compliance-report"
    nav.ammetti(f"risposta 500: {richiesta}")
    nav.ammetti("status of 500")

    def guasta(route):
        db.execute("ALTER TABLE wine_recycle_items RENAME TO wine_recycle_items_guasta")
        route.continue_()

    page.route(richiesta, guasta)
    riquadro = page.locator("#qrf-score-widget")
    with nav.controllo(COMPILA, DETTAGLIO, "la API risponde 500: il riquadro avvisa e il report si apre lo stesso", ruolo):
        try:
            page.goto(f"/app/wine/{dati['w']}/compliance")
            expect(riquadro).to_contain_text("Controllo non disponibile in questo momento: riprova tra poco.")
        finally:
            db.execute("ALTER TABLE IF EXISTS wine_recycle_items_guasta RENAME TO wine_recycle_items")
        expect(riquadro.locator(".qrfScoreBig")).to_have_count(0)
        riquadro.get_by_role("link", name=DETTAGLIO, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/wine/{dati['w']}/compliance-report")
        expect(testo_pagina(page)).to_contain_text(REPORT)
    assert [r["stato"] for r in nav.risposte if r["richiesta"] == API] == [500]
    page.unroute(richiesta)
    with nav.controllo(COMPILA, "riquadro dello stato dei dati", "passato il guasto, riaprendo la pagina il controllo torna", ruolo):
        page.goto(f"/app/wine/{dati['w']}/compliance")
        expect(riquadro.locator(".qrfScoreBig")).to_have_text(re.compile("Tutti i dati obbligatori sono presenti"))
