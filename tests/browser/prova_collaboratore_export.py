"""Area collaboratore, file e immagini: QR per la stampa, permesso di scaricare, storico e immagine dell'etichetta."""
from __future__ import annotations

import io
import re
import zipfile

import pytest
from aiuti_collaboratore import RUOLO, aperta, collaboratore, incarico, richiesta, scade  # noqa: F401 - fixture comprese
from aiuti_etichette import FINE, Errori, collegamento_a, entra, prepara, segui, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from PIL import Image
from playwright.sync_api import expect
from prova_etichette import carica_immagine, tabella_storico  # noqa: F401 - tabella_storico e' una fixture automatica
from prova_primo_qr import figura
from strumenti import leggi_file, leggi_qr, scarica

pytestmark = pytest.mark.area("collaboratore_export")
PAGINA = "/app/wine/…/export"
SINGOLO = "Scarica questo formato File singolo nel formato scelto"
TUTTI = "Scarica tutti i formati (ZIP) PNG, SVG, PDF e A4 in un solo file"
NOTA = "Per scaricare il QR chiedi il permesso alla cantina."


def apri_avanzate(page):
    riquadro = page.locator("details.exportAdvanced")
    if riquadro.get_attribute("open") is None:
        riquadro.locator("summary").click()


def prova_scarica_i_file(nav, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("completo")
    indirizzo = f"{BASE}/e/{dati['slug']}"
    entra(nav, collaboratore)
    page.goto(f"/app/wine/{dati['w']}/export")
    with nav.controllo(PAGINA, "Scarica PDF per la tipografia", "PDF valido con il QR di questo vino", RUOLO):
        nome, contenuto = scarica(page, page.get_by_role("link", name="Scarica PDF per la tipografia"))
        assert nome.endswith("_A4.pdf") and leggi_file(nav, nome, contenuto) == indirizzo
    for formato, finale in (("label_pro", ".png"), ("vector_svg", ".svg"), ("square_pdf", ".pdf")):
        with nav.controllo(PAGINA, "Aggiorna l’anteprima", f"{formato}: anteprima del formato e nome scelti", RUOLO):
            apri_avanzate(page)
            page.get_by_label("Formato per la tipografia").select_option(formato)
            page.get_by_label("Nome file", exact=True).fill("lavoro grafico")
            page.get_by_role("button", name="Aggiorna l’anteprima").click()
            expect(page).to_have_url(re.compile(f"preset={formato}"))
            anteprima = page.get_by_alt_text("Anteprima del QR")
            page.wait_for_function("e => e.complete && e.naturalWidth > 0", arg=anteprima.element_handle())
        with nav.controllo(PAGINA, SINGOLO, f"{formato}: file valido con il QR giusto", RUOLO):
            apri_avanzate(page)
            nome, contenuto = scarica(page, page.get_by_role("link", name=SINGOLO))
            assert nome.startswith("lavoro_grafico") and nome.endswith(finale), nome
            assert leggi_file(nav, nome, contenuto) == indirizzo
    with nav.controllo(PAGINA, TUTTI, "archivio valido: ogni file porta a questo vino", RUOLO):
        nome, contenuto = scarica(page, page.get_by_role("link", name=TUTTI))
        with zipfile.ZipFile(io.BytesIO(contenuto)) as archivio:
            assert nome.endswith(".zip") and len(archivio.namelist()) == 5
            for voce in archivio.namelist():
                assert leggi_file(nav, voce, archivio.read(voce)) == indirizzo, voce


def prova_invio_riservato_alla_cantina(nav, posta, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("completo")
    email = f"tipografia-{collaboratore['codice']}@example.test"
    entra(nav, collaboratore)
    page.goto(f"/app/wine/{dati['w']}/export")
    nav.ammetti("403")
    with nav.controllo(PAGINA, "Invia alla tipografia", "l'invio per email non c'è e il server lo rifiuta: nessun messaggio parte", RUOLO):
        expect(page.get_by_role("button", name="Invia alla tipografia")).to_have_count(0)
        expect(page.get_by_role("link", name="Invialo per email alla tipografia")).to_have_count(0)
        esito = page.evaluate(
            """([u, email]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'},
                 body: JSON.stringify({to_email: email})}).then(async r => [r.status, await r.text()])""",
            [f"/app/wine/{dati['w']}/export/send", email])
        assert esito[0] == 403 and "riservato alla cantina" in esito[1], esito
        stato, testo = richiesta(page, "/app/print/send", {"slug": dati["slug"], "to_email": email})
        assert stato == 403 and "riservato alla cantina" in testo
        assert posta.per(email) == []


def prova_file_dalla_pagina_finale(nav, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("pubblicato")
    pagina, indirizzo = "/app/wine/…/complete", f"{BASE}/e/{dati['slug']}"
    entra(nav, collaboratore)
    page.goto(f"/app/wine/{dati['w']}/complete")
    expect(testo_pagina(page)).to_contain_text(FINE)
    expect(page.get_by_role("link", name="Invialo per email")).to_have_count(0)
    for elemento in ("Scarica PDF per la tipografia", "Scarica QR"):
        with nav.controllo(pagina, elemento, "file valido con il QR del vino pubblicato", RUOLO):
            nome, contenuto = scarica(page, page.get_by_role("link", name=elemento, exact=True))
            assert leggi_file(nav, nome, contenuto) == indirizzo
    with nav.controllo(pagina, "Visualizza QR", "si apre l'immagine del QR", RUOLO):
        scheda = segui(page, collegamento_a(page, "Visualizza QR", f"/app/wine/{dati['w']}/export/preview.png"))
        immagine = nav.contesto.request.get(scheda.url)
        assert immagine.headers["content-type"] == "image/png"
        assert leggi_qr(Image.open(io.BytesIO(immagine.body()))) == indirizzo


def prova_senza_permesso_di_scaricare(nav, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("pubblicato", export=False)
    w = f"/app/wine/{dati['w']}"
    entra(nav, collaboratore)
    nav.ammetti("403")
    with Errori() as errori:
        for pagina, indirizzo in (("/app/dashboard", "/app/dashboard"), ("/app/wine/…", w), ("/app/wine/…/images", w + "/images"),
                                  ("/app/wine/…/complete", w + "/complete")):
            with errori.voce(pagina), nav.controllo(pagina, "pulsanti del QR", "non ci sono e la pagina dice a chi chiedere il permesso", RUOLO):
                aperta(page.goto(indirizzo))
                expect(page.get_by_text(NOTA).first).to_be_attached()
                expect(page.locator('main a[href*="export"]')).to_have_count(0)
    with nav.controllo(PAGINA, "pagina e file del QR", "senza permesso sono rifiutati, con la spiegazione", RUOLO):
        assert page.goto(w + "/export").status == 403
        expect(page.get_by_text("Non hai il permesso di scaricare questo QR")).to_be_visible()
        for coda in ("/export/file?preset=a4_pdf", "/export/zip", "/export/preview.png"):
            assert page.request.get(w + coda).status == 403, coda


def prova_sessione_scaduta_sull_export(nav, db, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("completo")
    entra(nav, collaboratore)
    page.goto(f"/app/wine/{dati['w']}/export")
    scade(db, collaboratore)
    with nav.controllo(PAGINA, "Aggiorna l’anteprima", "sessione scaduta: si torna all'accesso", RUOLO):
        page.locator("details.exportAdvanced > summary").click()
        page.get_by_role("button", name="Aggiorna l’anteprima").click()
        expect(page).to_have_url(re.compile("/login"))
        expect(page.get_by_text("La sessione è scaduta. Accedi di nuovo.")).to_be_visible()


def prova_immagine_dell_etichetta(nav, db, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("bozza")
    pagina = "/app/label/…/image"
    entra(nav, collaboratore)
    page.goto(f"/app/label/{dati['l']}/image")

    def percorsi():
        return db.execute("SELECT label_img_thumb, label_img_optimized, label_img_original FROM wine_labels WHERE id=%s", (dati["l"],)).fetchone()

    with nav.controllo(pagina, "Carica", "senza file il browser ferma l'invio", RUOLO):
        page.get_by_role("button", name="Carica", exact=True).click()
        assert page.get_by_label("Immagine dell'etichetta").evaluate("e => e.validity.valueMissing")
    with nav.controllo(pagina, "Carica", "un file finto viene rifiutato con un messaggio", RUOLO):
        carica_immagine(page, "finta.png", b"questo non e' un file immagine " * 10)
        expect(page.get_by_role("alert")).to_contain_text("Formato immagine non valido")
        assert not any(percorsi().values())
    with nav.controllo(pagina, "Carica", "tre versioni salvate e visibili", RUOLO):
        carica_immagine(page, "etichetta.png", figura("PNG", "#7a1230"))
        expect(page.get_by_text("Caricato")).to_be_visible()
        expect(page.locator(".section img")).to_have_count(3)
        for immagine in page.locator(".section img").all():
            page.wait_for_function("e => e.complete && e.naturalWidth > 0", arg=immagine.element_handle())
    for colonna, percorso in percorsi().items():
        with nav.controllo(pagina, "Apri file", f"{colonna}: si apre l'immagine valida", RUOLO):
            scheda = segui(page, collegamento_a(page, "Apri file", f"/uploads/{percorso}", "body"))
            with Image.open(io.BytesIO(nav.contesto.request.get(scheda.url).body())) as immagine:
                immagine.load()
                assert abs(immagine.width / immagine.height - 0.75) < 0.01
            scheda.close()


def prova_ritorno_a_una_versione_precedente(nav, db, cantina, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("bozza")
    db.execute("UPDATE wine_labels SET title_override='Titolo nuovo', lot_override='L-NUOVO' WHERE id=%s", (dati["l"],))
    db.execute("""INSERT INTO wine_label_history (wine_label_id, actor_user_id, action, snapshot, created_at)
                  VALUES (%s,%s,'update','{"title_override": "Titolo storico", "lot_override": "L-STORICO", "public_enabled": false}',1)""",
               (dati["l"], cantina["id"]))
    entra(nav, collaboratore)
    page.goto(f"/app/label/{dati['l']}/history")
    with nav.controllo("/app/label/…/history", "Ripristina", "titolo e lotto tornano quelli dello storico, con conferma", RUOLO):
        page.get_by_role("button", name="Ripristina").click()
        expect(page.get_by_text("Versione ripristinata")).to_be_visible()
        riga = db.execute("SELECT title_override, lot_override, public_enabled FROM wine_labels WHERE id=%s", (dati["l"],)).fetchone()
        assert tuple(riga.values()) == ("Titolo storico", "L-STORICO", False)


def prova_storico_in_sola_vista(nav, db, cantina, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("bozza")
    db.execute("UPDATE wine_labels SET title_override='Titolo nuovo' WHERE id=%s", (dati["l"],))
    db.execute("""INSERT INTO wine_label_history (wine_label_id, actor_user_id, action, snapshot, created_at)
                  VALUES (%s,%s,'update','{"title_override": "Titolo storico"}',1)""", (dati["l"], cantina["id"]))
    entra(nav, collaboratore)
    nav.ammetti("403")
    page.goto(f"/app/label/{dati['l']}/history")
    # Il permesso viene tolto a pagina gia' aperta: il server rifiuta anche il pulsante rimasto sullo schermo.
    db.execute("UPDATE studio_clients SET can_edit=FALSE, can_create=FALSE WHERE studio_user_id=%s", (collaboratore["id"],))
    db.execute("UPDATE label_collaborators SET can_edit=FALSE, can_media=FALSE WHERE collaborator_user_id=%s", (collaboratore["id"],))
    with nav.controllo("/app/label/…/history", "Ripristina", "in sola vista viene rifiutato e l'etichetta non cambia", RUOLO):
        page.get_by_role("button", name="Ripristina").click()
        expect(page.get_by_role("heading", name="Accesso non consentito")).to_be_visible()
        riga = db.execute("SELECT title_override FROM wine_labels WHERE id=%s", (dati["l"],)).fetchone()
        assert riga["title_override"] == "Titolo nuovo"
    with nav.controllo("/app/label/…/history", "Ripristina in sola vista", "riaprendo lo storico il pulsante non c'e' piu'", RUOLO):
        aperta(page.goto(f"/app/label/{dati['l']}/history"))
        expect(page.get_by_text("Versione #")).to_have_count(1)
        expect(page.get_by_role("button", name="Ripristina")).to_have_count(0)
