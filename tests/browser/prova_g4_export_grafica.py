"""«Applica grafica» con il doppio clic e avvisi dei file di stampa quando manca il permesso di scaricare."""
from __future__ import annotations

import io
import re
import time
import zipfile

import pypdfium2
import pytest
import zxingcpp
from aiuti_etichette import RICERCA, collegamento_a, crea_etichetta, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from biglietti_comuni import crea_biglietto
from grafica_comuni2 import confermate, grafica_applicata, scegli_grafica
from passi_comuni2 import assegna, collega, persona
from playwright.sync_api import expect
from prova_comuni2_grafica import APPLICA, APPLICATA, GRAFICA, RIPRISTINA, entra, pagina_pubblicata, pronto  # noqa: F401 - pronto e' una fixture
from strumenti import leggi_pdf, scarica

pytestmark = pytest.mark.area("g4_export_grafica")
STAMPA, ZIP = "/app/labels/printpack.pdf", "/app/labels/export-zip"
CHIEDI = "Per scaricare il QR chiedi il permesso alla cantina."


def attende(db, account, quanti):
    """Tanti invii sono arrivati all'app e sono fermi sul blocco di questo account."""
    for _ in range(100):
        if db.execute("SELECT count(*) AS n FROM pg_locks WHERE locktype='advisory' AND objid=%s AND NOT granted",
                      (account["id"],)).fetchone()["n"] >= quanti:
            return
        time.sleep(0.05)
    raise AssertionError("l'invio non e' arrivato all'app")


def doppio_invio(page, db, account, nome):
    """L'app aspetta questo blocco: il secondo clic parte mentre il primo invio e' ancora in corso."""
    pulsante = page.get_by_role("button", name=nome, exact=True)
    pulsante.scroll_into_view_if_needed()
    riquadro = pulsante.bounding_box()
    punto = riquadro["x"] + riquadro["width"] / 2, riquadro["y"] + riquadro["height"] / 2
    db.execute("SELECT pg_advisory_lock(%s)", (account["id"],))
    try:
        for clic in (1, 2):
            page.mouse.click(*punto)
            attende(db, account, clic)
    finally:
        db.execute("SELECT pg_advisory_unlock(%s)", (account["id"],))


@pytest.mark.parametrize("modulo", ["wine", "vcard", "menu"])
def prova_doppio_clic_su_applica_grafica(nav, db, cantina, request, modulo):
    page, account = nav.page, {**cantina, "ruolo": "cantina"} if modulo == "wine" else persona(db, "studio")
    entra(nav, account)
    page.goto("/app/piani")
    page.get_by_role("button", name="Avvia 90 giorni gratis", exact=True).click()
    expect(page.get_by_text(re.compile("Prova attiva fino al"))).to_be_visible()
    _, _, slug = pagina_pubblicata(nav, db, account, modulo, request)
    grafica = scegli_grafica(db, account, modulo)
    page.goto(f"/app/ai/{modulo}/prova")
    with nav.controllo(GRAFICA, APPLICA, f"{modulo}: il doppio clic applica una volta e usa una sola conferma", account["ruolo"]):
        doppio_invio(page, db, account, APPLICA)
        expect(page).to_have_url(f"{BASE}/app/ai/{modulo}/prova#grafica")
        expect(page.get_by_text(APPLICATA, exact=True)).to_be_visible()
        assert grafica_applicata(db, account) == [(modulo, slug, grafica)]
        assert len(confermate(db, account)) == 1
    page.goto(f"/app/ai/{modulo}/prova")
    with nav.controllo(GRAFICA, RIPRISTINA, f"{modulo}: il doppio clic rimette la pagina di prima, senza altre conferme", account["ruolo"]):
        doppio_invio(page, db, account, RIPRISTINA)
        expect(page).to_have_url(f"{BASE}/app/ai/{modulo}/prova#grafica")
        expect(page.get_by_role("button", name=APPLICA, exact=True)).to_be_visible()
        assert grafica_applicata(db, account) == []
        assert len(confermate(db, account)) == 1


def prova_aggiorna_elenco_piu_volte(nav, db):
    """Ogni volta l'elenco si ricarica, la pagina resta sulla grafica e l'indirizzo conserva i suoi parametri."""
    page, account = nav.page, persona(db, "studio")
    scegli_grafica(db, account, "vcard")
    entra(nav, account)
    page.goto("/app/ai/vcard/prova?da=menu#grafica")
    for volta in ("prima", "seconda"):
        slug = crea_biglietto(db, account)
        with nav.controllo(GRAFICA, "Aggiorna elenco QR", f"{volta} volta: compare il biglietto appena pubblicato", "studio"):
            page.get_by_role("link", name="Aggiorna elenco QR", exact=True).click()
            expect(page.locator("#grafica")).to_contain_text(slug)
            expect(page).to_have_url(re.compile(r"/app/ai/vcard/prova\?da=menu&[^#]*#grafica$"))
            expect(page.locator("#grafica")).to_be_in_viewport()


def prova_file_di_stampa_senza_permesso(nav, db, cantina, prepara):  # noqa: F811
    dati, page, studio = prepara("bozza"), nav.page, persona(db, "studio")
    altra = crea_etichetta(db, cantina, dati["w"], "back")
    collega(db, cantina, studio)
    assegna(db, dati["l"], studio, export=True)
    assegna(db, altra, studio, export=False)
    entra(nav, studio)
    with nav.controllo(STAMPA, "Scarica il PDF", "avvisa che per un'etichetta serve il permesso e scarica l'altra", "studio"):
        page.goto(STAMPA)
        expect(testo_pagina(page)).to_contain_text("Etichette che puoi vedere ma non scaricare: 1")
        expect(testo_pagina(page)).to_contain_text(CHIEDI)
        page.wait_for_load_state()  # senza lo stile la larghezza non vale
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        _, contenuto = scarica(page, page.get_by_role("link", name="Scarica il PDF"))
        assert leggi_pdf(contenuto) == f"{BASE}/e/{dati['slug']}"
    with nav.controllo(STAMPA, "Torna alle etichette", "si torna alla ricerca", "studio"):
        page.goto(STAMPA)
        collegamento_a(page, "Torna alle etichette", "/app/labels/search").click()
        expect(testo_pagina(page)).to_contain_text(RICERCA)
    with nav.controllo(ZIP, "file aperto dall'indirizzo", "nello ZIP c'è la spiegazione", "studio"):
        risposta = page.request.get(f"{BASE}{ZIP}?ids={dati['l']},{altra}")
        with zipfile.ZipFile(io.BytesIO(risposta.body())) as file:
            assert CHIEDI in file.read("LEGGIMI-QR-saltati.txt").decode("utf-8")
    db.execute("UPDATE label_collaborators SET can_export=FALSE WHERE collaborator_user_id=%s", (studio["id"],))
    nav.ammetti("404")
    for indirizzo in (STAMPA, f"{ZIP}?ids={dati['l']},{altra}"):
        with nav.controllo(indirizzo.split("?")[0], "file aperto dall'indirizzo", "senza nessun permesso la pagina dice a chi chiederlo", "studio"):
            assert page.goto(indirizzo).status == 404
            expect(testo_pagina(page)).to_contain_text("Etichette che puoi vedere ma non scaricare: 2")
            expect(testo_pagina(page)).to_contain_text(CHIEDI)


def prova_pdf_oltre_il_massimo(nav, db, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    crea_etichetta(db, cantina, dati["w"], "back")
    entra(nav, cantina)
    with nav.controllo(STAMPA, "Prepara un solo PDF con tutte", "le etichette rimaste fuori entrano nello stesso PDF"):
        page.goto(f"{STAMPA}?limit=1")
        expect(testo_pagina(page)).to_contain_text("Etichette oltre il massimo di 1 per file: 1")
        page.wait_for_load_state()  # senza lo stile la larghezza non vale
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        _, contenuto = scarica(page, page.get_by_role("link", name="Prepara un solo PDF con tutte", exact=True))
        documento = pypdfium2.PdfDocument(contenuto)
        trovati = zxingcpp.read_barcodes(documento[0].render(scale=4).to_pil().convert("RGB"))
        documento.close()
        assert [qr.text for qr in trovati] == [f"{BASE}/e/{dati['slug']}"] * 2
