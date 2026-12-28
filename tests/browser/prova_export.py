"""Area export: tutti i formati, invio alla tipografia, ritiro, durata di 25 anni."""
from __future__ import annotations

import io
import re
import time
import zipfile

import pypdfium2
import pytest
from ambiente import BASE, VINO
from PIL import Image
from playwright.sync_api import expect
from strumenti import crediti, leggi_file, scarica, vino

pytestmark = pytest.mark.area("export")
FORMATI = {
    "label_std": (".png", 22, 300), "label_pro": (".png", 25, 600), "carton": (".png", 30, 300), "fair": (".png", 40, 300),
    "vector_svg": (".svg", None, None), "square_pdf": (".pdf", 25, None), "a4_pdf": ("_A4.pdf", 210, None),
}


def indirizzo(db, wine_id):
    return f"{BASE}/e/{vino(db, wine_id)['slug']}"


@pytest.mark.parametrize("formato", list(FORMATI))
def prova_formato_di_stampa(nav, db, cantina, vino_completo, formato):
    page, (finale, misura, punti) = nav.page, FORMATI[formato]
    nav.entra(cantina["email"], cantina["parola"])
    expect(nav.page).to_have_url(re.compile("/app/dashboard"))
    page.goto(f"/app/wine/{vino_completo}/export")
    with nav.controllo("/app/wine/…/export", "Aggiorna l’anteprima", f"{formato}: anteprima del formato scelto e nome file rispettato"):
        page.locator("details.exportAdvanced > summary").click()
        page.get_by_label("Formato per la tipografia").select_option(formato)
        page.get_by_label("Nome file", exact=True).fill("retro prova")
        page.get_by_role("button", name="Aggiorna l’anteprima").click()
        expect(page).to_have_url(re.compile(f"preset={formato}"))
        anteprima = page.get_by_alt_text("Anteprima del QR")
        page.wait_for_function("e => e.complete && e.naturalWidth > 0", arg=anteprima.element_handle())
    with nav.controllo("/app/wine/…/export", "Scarica questo formato File singolo nel formato scelto", f"{formato}: file valido, alla misura dichiarata, con il QR giusto"):
        page.locator("details.exportAdvanced > summary").click()
        nome, dati = scarica(page, page.get_by_role("link", name="Scarica questo formato File singolo nel formato scelto"))
        assert nome.startswith("retro_prova") and nome.endswith(finale), nome
        assert leggi_file(nav, nome, dati) == indirizzo(db, vino_completo)
        if nome.endswith(".pdf"):
            documento = pypdfium2.PdfDocument(dati)
            assert abs(documento[0].get_width() * 25.4 / 72 - misura) < 0.5
            documento.close()
        elif nome.endswith(".png"):
            with Image.open(io.BytesIO(dati)) as immagine:
                attesi = misura / 25.4 * punti
                assert f"{misura}mm" in page.locator(f"option[value={formato}]").inner_text()
                assert abs(immagine.width - attesi) <= 2, f"{immagine.width} px: a {punti} dpi sono {immagine.width / punti * 25.4:.1f} mm, non {misura}"


def invia(page, email):
    page.get_by_label("Email destinatario").fill(email)
    page.get_by_role("button", name="Invia alla tipografia").click()


def prova_invio_alla_tipografia(nav, db, posta, cantina, vino_completo):
    page, email = nav.page, f"tipografia-{cantina['codice']}@example.test"
    messaggio = page.locator("[data-package-send-message]")
    nav.entra(cantina["email"], cantina["parola"])
    expect(nav.page).to_have_url(re.compile("/app/dashboard"))
    page.goto(f"/app/wine/{vino_completo}/export")
    with nav.controllo("/app/wine/…/export", "Invia alla tipografia", "senza email il browser segnala il campo e non parte nulla"):
        page.get_by_role("button", name="Invia alla tipografia").click()
        assert page.get_by_label("Email destinatario").evaluate("e => e.validity.valueMissing")
        assert messaggio.inner_text() == ""
    with nav.controllo("/app/wine/…/export", "Invia alla tipografia", "conferma e un solo messaggio con lo ZIP dei QR giusti"):
        invia(page, email)
        expect(messaggio).to_have_text("Pacchetti inviati correttamente")
        arrivati = posta.attendi(email)
        assert len(arrivati) == 1 and VINO in arrivati[0]["Subject"]
        allegati = list(arrivati[0].iter_attachments())
        assert len(allegati) == 1 and allegati[0].get_filename().endswith(".zip")
        with zipfile.ZipFile(io.BytesIO(allegati[0].get_content())) as archivio:
            assert len(archivio.namelist()) == 5
            for voce in archivio.namelist():
                assert leggi_file(nav, voce, archivio.read(voce)) == indirizzo(db, vino_completo), voce
        assert db.execute("SELECT 1 FROM audit_log WHERE action='export_send_email' AND entity_id=%s", (vino_completo,)).fetchone()
    with nav.controllo("/app/wine/…/export", "Invia alla tipografia", "il doppio invio viene fermato"):
        nav.ammetti("409")
        invia(page, email)
        expect(messaggio).to_have_text("Invio già effettuato. Attendi prima di riprovare.")
        assert len(posta.per(email)) == 1
    with nav.controllo("/app/wine/…/export", "Invia alla tipografia", "casella inesistente: messaggio «Destinatario non trovato»"):
        nav.ammetti("404")
        invia(page, f"rifiutato-{cantina['codice']}@example.test")
        expect(messaggio).to_have_text("Destinatario non trovato")


def pubblica_vino(nav, wine_id):
    nav.page.goto(f"/app/wine/{wine_id}/review")
    nav.page.get_by_role("button", name="Pubblica etichetta").first.click()
    expect(nav.page.get_by_text("Etichetta pubblicata correttamente")).to_be_visible()


def prova_ritiro_e_nuova_pubblicazione(nav, db, cantina, vino_completo):
    page = nav.page
    nav.entra(cantina["email"], cantina["parola"])
    expect(nav.page).to_have_url(re.compile("/app/dashboard"))
    pubblica_vino(nav, vino_completo)
    pagina = indirizzo(db, vino_completo)
    esterno = nav.nuovo_contesto().new_page()
    esterno.goto(pagina)
    expect(esterno.get_by_role("heading", level=1)).to_have_text(VINO)
    with nav.controllo("/app/wine/…", "Togli dalla pubblicazione", "chiede conferma, vino in bozza e pagina pubblica senza dati"):
        page.goto(f"/app/wine/{vino_completo}")
        page.locator("#altre-opzioni > summary").click()
        page.get_by_role("button", name="Togli dalla pubblicazione").click()
        expect(page).to_have_url(re.compile("msg=pubblicazione_tolta"))
        assert [f[0] for f in nav.finestre] == ["confirm"]
        assert vino(db, vino_completo)["status"] == "bozza"
        esterno.goto(pagina)
        expect(esterno.get_by_text("Etichetta non ancora pubblicata", exact=True)).to_be_visible()
        expect(esterno.get_by_text(VINO)).to_have_count(0)
    with nav.controllo("/app/wine/…/review", "Pubblica etichetta", "di nuovo, con lo stesso indirizzo del QR già stampato"):
        pubblica_vino(nav, vino_completo)
        assert indirizzo(db, vino_completo) == pagina
        esterno.goto(pagina)
        expect(esterno.get_by_role("heading", level=1)).to_have_text(VINO)


def prova_ritiro_conferma_a_schermo(nav, cantina, vino_completo):
    page = nav.page
    nav.entra(cantina["email"], cantina["parola"])
    expect(nav.page).to_have_url(re.compile("/app/dashboard"))
    pubblica_vino(nav, vino_completo)
    page.goto(f"/app/wine/{vino_completo}")
    with nav.controllo("/app/wine/…", "Togli dalla pubblicazione", "la pagina conferma che il vino non è più pubblicato"):
        page.locator("#altre-opzioni > summary").click()
        page.get_by_role("button", name="Togli dalla pubblicazione").click()
        expect(page.get_by_text("Il vino non è più pubblicato. I dati restano salvati.")).to_be_visible()


def prova_durata_di_25_anni(nav, db, cantina):
    page = nav.page
    db.execute("INSERT INTO wines_master (winery_id, name, created_at, updated_at) VALUES (%s,%s,1,1)", (cantina["cantina_id"], VINO))
    nav.entra(cantina["email"], cantina["parola"])
    expect(nav.page).to_have_url(re.compile("/app/dashboard"))
    page.goto("/app/new-wine")
    with nav.controllo("/app/new-wine", "Crea il lotto (usa 2 QR)", "25 anni: usa 2 crediti e scade tra 25 anni"):
        page.get_by_label("Durata QR vino").select_option("25")
        page.get_by_label("Codice lotto").fill("L25")
        page.get_by_role("button", name="Crea il lotto (usa 2 QR)").click()
        expect(page).to_have_url(re.compile(r"/app/wine/\d+/compliance#ingredienti$"))
        riga = vino(db, int(re.search(r"/app/wine/(\d+)", page.url).group(1)))
        assert riga["qr_duration_years"] == 25
        assert abs((riga["expires_at"] - time.time()) / 86400 - 25 * 365.25) < 2
        assert crediti(db, cantina) == 1
    with nav.controllo("/app/new-wine", "Crea il lotto (usa 2 QR)", "con un solo credito rimanda ai crediti e non crea nulla"):
        page.goto("/app/new-wine")
        page.get_by_label("Durata QR vino").select_option("25")
        page.get_by_label("Codice lotto").fill("L26")
        page.get_by_role("button", name="Crea il lotto (usa 2 QR)").click()
        expect(page).to_have_url(re.compile("/app/billing"))
        expect(page.get_by_text("QR vino insufficienti: acquista un pacchetto")).to_be_visible()
        assert db.execute("SELECT count(*) AS n FROM qr_wines WHERE winery_id=%s", (cantina["cantina_id"],)).fetchone()["n"] == 1
        assert crediti(db, cantina) == 1
