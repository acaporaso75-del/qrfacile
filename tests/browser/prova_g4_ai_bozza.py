"""Grafiche AI dalla descrizione al QR di prova: proposte, scelta, pulsante della pagina, storico e sospensione.

Gli stili proposti sono finti e fissi (avvio_g4_ai): si provano i passaggi, non la qualita' della scelta.
"""
from __future__ import annotations

import pytest
from ambiente import BASE
from area_g4_ai import PROPOSTE, SCEGLI, bozze, qr_di_prova
from grafica_comuni2 import scegli_grafica, tabelle_della_grafica
from passi_admin_studio import entra
from passi_comuni2 import RUOLI, persona
from playwright.sync_api import expect
from strumenti import leggi_file, scarica
from strumenti_moduli import compila, siti_finti

pytestmark = pytest.mark.area("g4_ai_bozza")
BOZZA, SCELTA, CODICE = "/app/ai/link", "/app/ai/link/prova", "/app/ai/link/prova/qr"
GENERA, SALVA = "Salva e genera tre proposte", "Salva e prova la pagina →"
SITO = "https://sito.example.test/catalogo"
TESTI = {"company": "Bottega Prova", "brief": "Oggetti per la casa fatti a mano", "title": "Primavera",
         "left1": "Catalogo", "right1": "2027", "left2": "In evidenza", "right2": "Sedia Alba"}


@pytest.fixture(scope="session", autouse=True)
def tabelle(dsn):
    tabelle_della_grafica(dsn)


@pytest.fixture(params=RUOLI)
def account(request, nav, db):
    chi = persona(db, request.param)
    entra(nav, chi)
    return chi


def titolo(page, testo):
    expect(page.get_by_role("heading", level=1)).to_have_text(testo)


def prova_proposte_ritiro_e_ripristino(nav, db, account):
    page, ruolo = nav.page, account["ruolo"]
    page.goto(BOZZA)
    with nav.controllo(BOZZA, "Guarda le tre proposte di esempio", "si aprono gli esempi dello stesso modulo", ruolo):
        page.get_by_role("link", name="Guarda le tre proposte di esempio", exact=True).click()
        expect(page).to_have_url(f"{BASE}/ai-demo/link")
        expect(page.locator(".concept")).to_have_count(3)
    page.goto(BOZZA)
    for versione in ("Primavera", "Autunno"):
        compila(page, {**TESTI, "title": versione})
        with nav.controllo(BOZZA, GENERA, f"{versione}: tre proposte con i testi scritti e una versione in piu'", ruolo):
            page.get_by_role("button", name=GENERA, exact=True).click()
            expect(page.locator(".concept h3")).to_have_text([versione] * 3)
            expect(page.locator(".concept h2")).to_have_text(list(PROPOSTE))
            ultima = bozze(db, account)[-1]
            assert (ultima["action"], ultima["prompt"]["title"], ultima["prompt"]["company"]) == ("generate", versione, "Bottega Prova")
            assert ultima["proposals"] == list(PROPOSTE)
    assert len(bozze(db, account)) == 2
    for numero in range(3):
        page.goto(BOZZA)
        with nav.controllo(BOZZA, SCEGLI, f"proposta {numero + 1}: si personalizza proprio quella", ruolo):
            page.get_by_role("link", name=SCEGLI, exact=True).nth(numero).click()
            expect(page).to_have_url(f"{BASE}{SCELTA}?choice={numero}#choice")
            titolo(page, "2 di 4 · Personalizza")
            expect(page.get_by_text(f"Grafica {PROPOSTE[numero]} · Bottega Prova", exact=True)).to_be_visible()
    with nav.controllo(SCELTA, "← Link", "si torna alla scelta della grafica", ruolo):
        page.get_by_role("link", name="← Link", exact=True).click()
        expect(page).to_have_url(BASE + BOZZA)
        expect(page.get_by_role("heading", name="Scegli la grafica", exact=True)).to_be_visible()
    for numero, invito in enumerate(("Esplora", "Scopri di più", "Contattaci")):
        page.goto(BOZZA)
        with nav.controllo(BOZZA, f"Personalizza · {invito} →", "il pulsante dell'anteprima apre la stessa proposta", ruolo):
            page.get_by_role("link", name=f"Personalizza · {invito} →", exact=True).click()
            expect(page).to_have_url(f"{BASE}{SCELTA}?choice={numero}")
            titolo(page, "2 di 4 · Personalizza")
    page.goto(BOZZA)
    with nav.controllo(BOZZA, "Ritira la bozza", "la bozza e' ritirata e lo storico resta", ruolo):
        page.get_by_role("button", name="Ritira la bozza", exact=True).click()
        expect(page.get_by_role("link", name="Guarda le tre proposte di esempio", exact=True)).to_be_visible()
        expect(page.get_by_role("link", name=SCEGLI)).to_have_count(0)
        assert [b["action"] for b in bozze(db, account)] == ["generate", "generate", "cancel"]
    page.get_by_text("Storico · Ripristina una versione", exact=True).click()
    with nav.controllo(BOZZA, "Ripristina", "torna la versione scelta, come nuova bozza", ruolo):
        page.locator(".history", has_text="Primavera").get_by_role("button", name="Ripristina", exact=True).click()
        expect(page.locator(".concept h3")).to_have_text(["Primavera"] * 3)
        tutte = bozze(db, account)
        assert (len(tutte), tutte[-1]["action"], tutte[-1]["source_id"]) == (4, "restore", tutte[0]["id"])
        assert tutte[-1]["prompt"]["title"] == "Primavera"


def prova_dalla_scelta_al_qr_di_prova(nav, db, account):
    page, ruolo = nav.page, account["ruolo"]
    siti_finti(nav.contesto, "sito.example.test")
    scegli_grafica(db, account, "link")
    page.goto(f"{SCELTA}?choice=1")
    compila(page, {"title": "Prima uscita", "kind": "site", "label": "Vedi il catalogo", "target": SITO})
    with nav.controllo(SCELTA, SALVA, "testi, stile e pulsante salvati, con la pagina da provare", ruolo):
        page.get_by_role("button", name=SALVA, exact=True).click()
        expect(page).to_have_url(BASE + SCELTA)
        titolo(page, "3 di 4 · Prova la pagina")
        expect(page.locator(".phone h3")).to_have_text("Prima uscita")
        ultima = bozze(db, account)[-1]
        assert (ultima["action"], ultima["selected"], ultima["prompt"]["title"]) == ("approve_preview", 1, "Prima uscita")
        assert ultima["prompt"]["actions"] == [["site", "Vedi il catalogo", SITO]]
    with nav.controllo(SCELTA, "Modifica la pagina", "si riapre la stessa proposta con i testi salvati", ruolo):
        page.get_by_role("link", name="Modifica la pagina", exact=True).click()
        expect(page).to_have_url(f"{BASE}{SCELTA}?choice=1")
        expect(page.locator('[name="title"]')).to_have_value("Prima uscita")
    page.goto(SCELTA)
    with nav.controllo(SCELTA, "Genera il QR di prova · 0 €", "un solo QR privato, legato a questa versione", ruolo):
        page.get_by_role("button", name="Genera il QR di prova · 0 €", exact=True).click()
        expect(page).to_have_url(BASE + CODICE)
        titolo(page, "4 di 4 · QR pronto")
        prova, = qr_di_prova(db, account)
        assert prova["active"] and prova["design_id"] == bozze(db, account)[-1]["id"]
    pubblico = f"{BASE}/prova-ai/link/{prova['slug']}"
    with nav.controllo(CODICE, "Scarica PNG", "file valido con il QR giusto", ruolo):
        nome, dati = scarica(page, page.get_by_role("link", name="Scarica PNG", exact=True))
        assert nome == "prova-link.png" and leggi_file(nav, nome, dati) == pubblico
    with nav.controllo(CODICE, "Scarica SVG", "file valido con il QR giusto", ruolo):
        nome, dati = scarica(page, page.get_by_role("link", name="Scarica SVG", exact=True))
        assert nome == "prova-link.svg" and leggi_file(nav, nome, dati) == pubblico
    with nav.controllo(CODICE, "Apri come visitatore", "si apre la pagina del QR con i testi salvati", ruolo):
        page.get_by_role("link", name="Apri come visitatore", exact=True).click()
        expect(page).to_have_url(pubblico)
        expect(page.locator(".phone h3")).to_have_text("Prima uscita")
    with nav.controllo("/prova-ai/link/…", "Vedi il catalogo ↗", f"si apre {SITO}", ruolo):
        page.get_by_role("link", name="Vedi il catalogo ↗", exact=True).click()
        expect(page).to_have_url(SITO)
        expect(page).to_have_title("Sito finto")
    page.goto(CODICE)
    with nav.controllo(CODICE, "Modifica mantenendo il QR", "si riapre la proposta scelta", ruolo):
        page.get_by_role("link", name="Modifica mantenendo il QR", exact=True).click()
        expect(page).to_have_url(f"{BASE}{SCELTA}?choice=1")
        titolo(page, "2 di 4 · Personalizza")
    compila(page, {"title": "Seconda uscita"})
    page.get_by_role("button", name=SALVA, exact=True).click()
    titolo(page, "3 di 4 · Prova la pagina")
    with nav.controllo(SCELTA, "Aggiorna lo stesso QR di prova", "stesso codice, con la nuova versione", ruolo):
        page.get_by_role("button", name="Aggiorna lo stesso QR di prova", exact=True).click()
        expect(page).to_have_url(BASE + CODICE)
        nuova, = qr_di_prova(db, account)
        assert nuova["slug"] == prova["slug"] and nuova["design_id"] == bozze(db, account)[-1]["id"] != prova["design_id"]
        page.goto(pubblico)
        expect(page.locator(".phone h3")).to_have_text("Seconda uscita")
    page.goto(CODICE)
    with nav.controllo(CODICE, "← Link", "si torna alla bozza del modulo", ruolo):
        page.get_by_role("link", name="← Link", exact=True).click()
        expect(page).to_have_url(BASE + BOZZA)
        expect(page.get_by_role("heading", name="Scegli la grafica", exact=True)).to_be_visible()
    with nav.controllo(BOZZA, "Continua con Officina →", "si riprende la proposta scelta", ruolo):
        page.get_by_role("link", name="Continua con Officina →", exact=True).click()
        expect(page).to_have_url(BASE + SCELTA)
        expect(page.locator(".phone h3")).to_have_text("Seconda uscita")
    page.goto(BOZZA)
    with nav.controllo(BOZZA, "Apri il QR di prova", "si riapre il QR gia' creato", ruolo):
        page.get_by_role("link", name="Apri il QR di prova", exact=True).click()
        expect(page).to_have_url(BASE + CODICE)
        titolo(page, "4 di 4 · QR pronto")
    with nav.controllo(CODICE, "Sospendi QR di prova", "il QR di prova e' sospeso e sparisce dalla bozza", ruolo):
        page.get_by_role("button", name="Sospendi QR di prova", exact=True).click()
        expect(page).to_have_url(BASE + BOZZA)
        expect(page.get_by_role("link", name="Apri il QR di prova")).to_have_count(0)
        assert [q["active"] for q in qr_di_prova(db, account)] == [False]
    nav.ammetti("404")
    assert page.goto(pubblico).status == 404
