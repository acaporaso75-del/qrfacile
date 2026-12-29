"""Biglietti da visita e SmartCard Social: scheda, pagina pubblica, stampa, kit e collaboratori."""
from __future__ import annotations

import io
import re
import zipfile
from urllib.parse import unquote

import pypdfium2
import pytest
import zxingcpp
from ambiente import BASE
from area_biglietti_rubrica import PUBBLICO
from PIL import Image
from playwright.sync_api import expect
from strumenti import leggi_file, leggi_qr, scarica
from strumenti_moduli import (
    attendi, compila, immagine, indirizzo_pubblico, larghezza_in_piu, navigazioni_chieste, siti_finti,
)

pytestmark = pytest.mark.area("biglietti_rubrica")
RADICE = "/app/business-cards"
MINIMI = {"first_name": "Anna", "last_name": "D'Arco <Prova>"}
COMPLETI = {
    "first_name": "Anna", "last_name": "Verdi", "job_title": "Enologa", "job_title_en": "Winemaker", "company": "Cantina Colle",
    "mobile": "+39 333 1234567", "office_phone": "+39 0824 123456", "whatsapp": "+39 333 7654321",
    "direct_email": "anna@example.test", "office_email": "info@example.test",
    "website": "https://sito.example.test/home", "shop": "https://sito.example.test/shop", "maps": "https://sito.example.test/mappa",
    "linkedin": "https://sito.example.test/linkedin", "social": "https://sito.example.test/social",
    "division1": "Vini bianchi", "division1_url": "https://sito.example.test/bianchi",
    "description": "Consulenze in vigna", "description_en": "Vineyard consulting",
}
# Testo in italiano, testo in inglese, indirizzo chiesto al browser.
COLLEGAMENTI = [
    ("WhatsApp", "WhatsApp", "https://wa.me/393337654321"),
    ("Indicazioni stradali", "Directions", COMPLETI["maps"]),
    ("Chiama", "Call", "tel:+393331234567"),
    ("Telefono ufficio", "Office phone", "tel:+390824123456"),
    ("Invia email", "Email", "mailto:anna@example.test"),
    ("Email aziendale", "Company email", "mailto:info@example.test"),
    ("Sito internet", "Website", COMPLETI["website"]),
    ("Shop", "Shop", COMPLETI["shop"]),
    ("LinkedIn", "LinkedIn", COMPLETI["linkedin"]),
    ("Social", "Social", COMPLETI["social"]),
    ("Vini bianchi", "Vini bianchi", COMPLETI["division1_url"]),
]


def prepara(contesto):
    indirizzo_pubblico(contesto, PUBBLICO)
    siti_finti(contesto, "sito.example.test", "wa.me")
    contesto.grant_permissions(["clipboard-read", "clipboard-write"])


def entra(nav, account):
    prepara(nav.contesto)
    nav.entra(account["email"], account["parola"])
    expect(nav.page).to_have_url(re.compile("/app/(dashboard|start)"))


def biglietti(db, account):
    return db.execute("SELECT * FROM business_cards WHERE owner_user_id=%s ORDER BY updated_at", (account["id"],)).fetchall()


def pubblicato(nav, db, account, dati=None, foto=False):
    """Biglietto compilato e pubblicato dalla pagina, come fa il cliente."""
    page = nav.page
    page.goto(f"{RADICE}/new")
    compila(page, dati or COMPLETI)
    if foto:
        page.locator('[name="photo"]').set_input_files({"name": "foto.jpg", "mimeType": "image/jpeg", "buffer": immagine("JPEG", (900, 900))})
    page.get_by_role("button", name="Salva e pubblica", exact=True).click()
    expect(page).to_have_url(re.compile(f"{RADICE}/[0-9a-f]{{24}}$"))
    return biglietti(db, account)[-1]["slug"]


def leggi_stampa(dati):
    """Fronte e retro alla misura con l'abbondanza (91 x 61 mm): il QR e' su una sola faccia."""
    documento = pypdfium2.PdfDocument(dati)
    try:
        assert len(documento) == 2
        for faccia in documento:
            assert [round(v * 25.4 / 72) for v in faccia.get_size()] == [91, 61]
        trovati = [codice.text for faccia in documento for codice in zxingcpp.read_barcodes(faccia.render(scale=6).to_pil().convert("RGB"))]
        assert len(trovati) == 1, trovati
        return trovati[0]
    finally:
        documento.close()


def prova_scheda_dalla_bozza_alla_pubblicazione(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto(RADICE)
    assert larghezza_in_piu(nav, page) == 0
    with nav.controllo(RADICE, "Nuovo biglietto", "si apre il biglietto vuoto", "cantina"):
        page.get_by_role("link", name="Nuovo biglietto", exact=True).click()
        expect(page).to_have_url(f"{BASE}{RADICE}/new")
        expect(page.get_by_role("heading", name="Biglietto digitale", exact=True)).to_be_visible()
        assert larghezza_in_piu(nav, page) == 0
    with nav.controllo(f"{RADICE}/new", "Salva bozza", "nome vuoto: il browser lo segnala e non salva nulla"):
        page.get_by_role("button", name="Salva bozza", exact=True).click()
        assert page.locator('[name="first_name"]').evaluate("e => e.validity.valueMissing")
        assert biglietti(db, cantina) == []
    with nav.controllo(f"{RADICE}/new", "Salva bozza", "telefono senza prefisso: avviso, dati conservati, niente di salvato"):
        nav.ammetti("status of 422")
        compila(page, {**MINIMI, "mobile": "333 1234567"})
        page.get_by_role("button", name="Salva bozza", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("inserire il prefisso internazionale")
        expect(page.locator('[name="mobile"]')).to_have_value("333 1234567")
        expect(page.locator('[name="last_name"]')).to_have_value(MINIMI["last_name"])
        assert biglietti(db, cantina) == []
    with nav.controllo(f"{RADICE}/new", "Salva bozza", "bozza salvata, non pubblica"):
        compila(page, {"mobile": "+39 333 1234567"})
        page.get_by_role("button", name="Salva bozza", exact=True).click()
        expect(page).to_have_url(re.compile(f"{RADICE}/[0-9a-f]{{24}}$"))
        salvato = biglietti(db, cantina)[0]
        assert salvato["published"] is None and salvato["draft"]["mobile"] == "+393331234567"
    slug = salvato["slug"]
    telefono = nav.nuovo_contesto().new_page()
    nav.ammetti("status of 404")
    telefono.goto(f"/c/{slug}")
    expect(telefono.get_by_role("heading", level=1)).to_have_text("Pagina non trovata")
    with nav.controllo(f"{RADICE}/…", "Anteprima bozza", "anteprima con i dati salvati"):
        page.get_by_role("link", name="Anteprima bozza", exact=True).click()
        expect(page).to_have_url(f"{BASE}{RADICE}/{slug}/preview")
        expect(page.get_by_role("heading", level=1)).to_have_text("Anna D'Arco <Prova>")
        assert larghezza_in_piu(nav, page) == 0
    with nav.controllo(f"{RADICE}/…/preview", "Salva in rubrica", "contatto valido con nome e telefono"):
        nome, dati = scarica(page, page.get_by_role("link", name="Salva in rubrica", exact=True))
        assert nome == "contact.vcf" and "FN:Anna D'Arco <Prova>" in dati.decode() and "+393331234567" in dati.decode()
    with nav.controllo(f"{RADICE}/…/preview", "English", "anteprima in inglese"):
        page.get_by_role("link", name="English", exact=True).click()
        expect(page.get_by_role("link", name="Save contact", exact=True)).to_be_visible()
    with nav.controllo(f"{RADICE}/…/preview", "Save contact", "stesso contatto dalla versione inglese"):
        nome, dati = scarica(page, page.get_by_role("link", name="Save contact", exact=True))
        assert nome == "contact.vcf" and "FN:Anna D'Arco <Prova>" in dati.decode()
    with nav.controllo(f"{RADICE}/…/preview", "Italiano", "di nuovo in italiano"):
        page.get_by_role("link", name="Italiano", exact=True).click()
        expect(page.get_by_role("link", name="Salva in rubrica", exact=True)).to_be_visible()
    page.goto(f"{RADICE}/{slug}")
    with nav.controllo(f"{RADICE}/…", "Salva e pubblica", "la pagina del QR mostra i dati"):
        page.get_by_role("button", name="Salva e pubblica", exact=True).click()
        expect(page.get_by_role("link", name="Apri pubblicazione", exact=True)).to_be_visible()
        assert biglietti(db, cantina)[0]["published"]["first_name"] == "Anna"
        telefono.goto(f"/c/{slug}")
        expect(telefono.get_by_role("heading", level=1)).to_have_text("Anna D'Arco <Prova>")
        assert larghezza_in_piu(nav, page) == 0 and larghezza_in_piu(nav, telefono) == 0
    with nav.controllo(f"{RADICE}/…", "Salva bozza", "la pagina pubblica resta quella di prima"):
        compila(page, {"first_name": "Maria"})
        page.get_by_role("button", name="Salva bozza", exact=True).click()
        attendi(page, lambda: biglietti(db, cantina)[0]["draft"]["first_name"] == "Maria")
        telefono.reload()
        expect(telefono.get_by_role("heading", level=1)).to_have_text("Anna D'Arco <Prova>")


@pytest.mark.parametrize("lingua", ["it", "en"])
def prova_pagina_pubblica(nav, db, cantina, lingua):
    entra(nav, cantina)
    slug = pubblicato(nav, db, cantina)
    contesto = nav.nuovo_contesto()
    prepara(contesto)
    telefono = contesto.new_page()
    telefono.goto(f"/c/{slug}")
    if lingua == "en":
        with nav.controllo("/c/…", "English", "ruolo e presentazione in inglese", "visitatore"):
            telefono.get_by_role("link", name="English", exact=True).click()
            expect(telefono.get_by_text("Winemaker")).to_be_visible()
            expect(telefono.get_by_text("Vineyard consulting")).to_be_visible()
    else:
        with nav.controllo("/c/…", "Italiano", "ruolo e presentazione in italiano", "visitatore"):
            telefono.goto(f"/c/{slug}?lang=en")
            telefono.get_by_role("link", name="Italiano", exact=True).click()
            expect(telefono.get_by_text("Enologa")).to_be_visible()
            expect(telefono.get_by_text("Consulenze in vigna")).to_be_visible()
    assert larghezza_in_piu(nav, telefono) == 0
    pagina = telefono.url
    chieste = navigazioni_chieste(telefono)
    for italiano, inglese, arrivo in COLLEGAMENTI:
        nome = italiano if lingua == "it" else inglese
        with nav.controllo("/c/…", nome, f"{lingua}: chiede {arrivo}", "visitatore"):
            telefono.goto(pagina)
            chieste.clear()
            if not arrivo.startswith("https:"):  # il computer della CI non ha un telefono ne' una posta: basta la richiesta
                nav.ammetti(f"richiesta esterna non riuscita: {arrivo}")
            telefono.get_by_role("link", name=nome, exact=True).click()
            assert unquote(attendi(telefono, lambda: chieste, f"nessuna richiesta per {nome}")[0]) == arrivo
            if arrivo.startswith("https:"):
                expect(telefono.get_by_role("heading", level=1)).to_have_text(arrivo)
    telefono.goto(pagina)
    salva = "Salva in rubrica" if lingua == "it" else "Save contact"
    with nav.controllo("/c/…", salva, f"{lingua}: contatto con telefono ed email", "visitatore"):
        nome, dati = scarica(telefono, telefono.get_by_role("link", name=salva, exact=True))
        testo = dati.decode()
        assert nome == "contact.vcf" and testo.startswith("BEGIN:VCARD") and "FN:Anna Verdi" in testo
        assert "+393331234567" in testo and "anna@example.test" in testo
    condividi = "Condividi contatto" if lingua == "it" else "Share contact"
    with nav.controllo("/c/…", condividi, f"{lingua}: compare il link da copiare", "visitatore"):
        telefono.evaluate("Object.defineProperty(navigator, 'share', {value: undefined, configurable: true})")
        telefono.get_by_role("button", name=condividi, exact=True).click()
        expect(telefono.locator("#share-link")).to_have_value(f"{BASE}/c/{slug}")


def prova_qr_stampa_e_sospensione(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    slug = pubblicato(nav, db, cantina)
    pubblico = f"{PUBBLICO}/c/{slug}"
    for formato in ("SVG", "PNG"):
        with nav.controllo(f"{RADICE}/…", f"Scarica QR {formato}", "file valido con l'indirizzo del biglietto"):
            nome, dati = scarica(page, page.get_by_role("link", name=f"Scarica QR {formato}", exact=True))
            assert leggi_file(nav, nome, dati) == pubblico
    with nav.controllo(f"{RADICE}/…", "Scarica PDF tipografia", "fronte e retro alla misura giusta, con il QR giusto"):
        nome, dati = scarica(page, page.get_by_role("link", name="Scarica PDF tipografia", exact=True))
        assert nome.endswith(".pdf") and leggi_stampa(dati) == pubblico
    with nav.controllo(f"{RADICE}/…", "Anteprima PDF", "stesso PDF, da vedere senza scaricarlo"):
        with page.expect_response(re.compile(r"/stampa\.pdf\?preview=1")) as risposta:
            page.get_by_role("link", name="Anteprima PDF", exact=True).click()
        assert risposta.value.headers["content-disposition"].startswith("inline")
        corpo = nav.contesto.request.get(f"{BASE}{RADICE}/{slug}/stampa.pdf?preview=1").body()
        assert leggi_stampa(corpo) == pubblico
    page.goto(f"{RADICE}/{slug}")
    with nav.controllo(f"{RADICE}/…", "Apri pubblicazione", "si apre la pagina del QR"):
        page.get_by_role("link", name="Apri pubblicazione", exact=True).click()
        expect(page).to_have_url(f"{BASE}/c/{slug}")
        expect(page.get_by_role("heading", level=1)).to_have_text("Anna Verdi")
    telefono = nav.nuovo_contesto().new_page()
    page.goto(f"{RADICE}/{slug}")
    with nav.controllo(f"{RADICE}/…", "Sospendi", "il QR non mostra più i dati"):
        nav.ammetti("status of 404")
        page.get_by_role("button", name="Sospendi", exact=True).click()
        expect(page.get_by_role("button", name="Riattiva ultima pubblicazione", exact=True)).to_be_visible()
        telefono.goto(f"/c/{slug}")
        expect(telefono.get_by_text("Anna Verdi")).to_have_count(0)
    with nav.controllo(f"{RADICE}/…", "Riattiva ultima pubblicazione", "il QR mostra di nuovo i dati"):
        page.get_by_role("button", name="Riattiva ultima pubblicazione", exact=True).click()
        expect(page.get_by_role("button", name="Sospendi", exact=True)).to_be_visible()
        telefono.goto(f"/c/{slug}")
        expect(telefono.get_by_role("heading", level=1)).to_have_text("Anna Verdi")
    with nav.controllo(f"{RADICE}/…", "Tutti i biglietti", "elenco con il biglietto pubblicato"):
        page.get_by_role("link", name="Tutti i biglietti", exact=True).click()
        expect(page).to_have_url(f"{BASE}{RADICE}")
        expect(page.locator("section").filter(has_text="Anna Verdi")).to_contain_text("Pubblicato")
    with nav.controllo(RADICE, "Gestisci", "si riapre il biglietto"):
        page.get_by_role("link", name="Gestisci", exact=True).click()
        expect(page).to_have_url(f"{BASE}{RADICE}/{slug}")
        expect(page.locator('[name="last_name"]')).to_have_value("Verdi")
    with nav.controllo(RADICE, "Centro moduli", "si torna al centro moduli"):
        page.goto(RADICE)
        page.get_by_role("link", name="Centro moduli", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/start")
        expect(page).to_have_title("QRFACILE · Centro Moduli")


def prova_stampa_impossibile(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    slug = pubblicato(nav, db, cantina, {**MINIMI, "last_name": "Rossi " * 14})
    nav.ammetti("status of 422")
    page.get_by_role("link", name="Anteprima PDF", exact=True).click()
    expect(page.get_by_role("alert")).to_be_visible()
    with nav.controllo(f"{RADICE}/…/stampa.pdf", "Modifica biglietto", "dall'avviso si torna al biglietto da correggere"):
        page.get_by_role("link", name="Modifica biglietto", exact=True).click()
        expect(page).to_have_url(f"{BASE}{RADICE}/{slug}")
        expect(page.locator('[name="first_name"]')).to_have_value("Anna")


def prova_social_prova_gratuita_e_kit(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    slug = pubblicato(nav, db, cantina, foto=True)
    pubblico, social = f"{PUBBLICO}/c/{slug}", f"{RADICE}/{slug}/social"
    with nav.controllo(f"{RADICE}/…", "SmartCard Social", "senza prova attiva si arriva dove si attiva"):
        page.get_by_role("link", name="SmartCard Social", exact=True).click()
        expect(page).to_have_url(f"{BASE}{RADICE}#smartcard")
        expect(page.get_by_role("button", name="Attiva 90 giorni gratis", exact=True)).to_be_visible()
    with nav.controllo(RADICE, "Attiva 90 giorni gratis", "doppio clic: una prova di 90 giorni"):
        page.get_by_role("button", name="Attiva 90 giorni gratis", exact=True).click(click_count=2)
        expect(page.get_by_text("Prova attiva fino al")).to_be_visible()
        durata = db.execute("SELECT expires_at - started_at AS d FROM smartcard_trials WHERE owner_id=%s", (cantina["id"],)).fetchall()
        assert [r["d"].days for r in durata] == [90]
    with nav.controllo(RADICE, "SmartCard Social", "si apre il kit del biglietto"):
        page.get_by_role("link", name="SmartCard Social", exact=True).click()
        expect(page).to_have_url(f"{BASE}{social}")
        expect(page.locator(".sc-name")).to_have_text("Anna Verdi")
        assert larghezza_in_piu(nav, page) == 0
    page.wait_for_load_state()
    formati = {"profilo": "Profilo 1080 × 1080", "post": "Post quadrato 1080 × 1080", "verticale": "Post verticale 1080 × 1350",
               "storia": "Storia e stato WhatsApp 1080 × 1920", "link": "Anteprima link 1200 × 630", "firma": "Firma email 960 × 270"}
    for chiave, testo in formati.items():
        with nav.controllo(f"{RADICE}/…/social", testo, "anteprima grande e file da scaricare di quel formato"):
            page.locator(f'button[data-kind="{chiave}"]').click()
            expect(page.locator(f'button[data-kind="{chiave}"]')).to_have_attribute("aria-pressed", "true")
            expect(page.locator("#hero")).to_have_attribute("src", re.compile(f"/{chiave}\\.png"))
            nome, dati = scarica(page, page.locator("#single"))
            larga, alta = map(int, re.findall(r"\d+", testo)[-2:])
            with Image.open(io.BytesIO(dati)) as figura:
                assert figura.size == (larga, alta) and chiave in nome
    with nav.controllo(f"{RADICE}/…/social", "Scarica PNG", "post quadrato con il QR giusto"):
        page.locator('button[data-kind="post"]').click()
        nome, dati = scarica(page, page.get_by_role("link", name="Scarica PNG", exact=True))
        assert leggi_qr(Image.open(io.BytesIO(dati))) == pubblico
    with nav.controllo(f"{RADICE}/…/social", "Scarica foto · 1080 × 1080", "foto quadrata con il QR giusto"):
        nome, dati = scarica(page, page.get_by_role("link", name="Scarica foto · 1080 × 1080", exact=True))
        with Image.open(io.BytesIO(dati)) as figura:
            assert figura.size == (1080, 1080) and leggi_qr(figura) == pubblico
    with nav.controllo(f"{RADICE}/…/social", "Scarica tutto · ZIP", "tutti i formati, la firma e il link"):
        nome, dati = scarica(page, page.get_by_role("link", name="Scarica tutto · ZIP", exact=True))
        with zipfile.ZipFile(io.BytesIO(dati)) as kit:
            assert {f"{k}.png" for k in formati} | {"profilo-discreto.png", "firma.html", "testo.txt", "link.txt"} <= set(kit.namelist())
            assert kit.read("link.txt").decode() == pubblico
    with nav.controllo(f"{RADICE}/…/social", "Firma HTML", "firma con immagine e collegamento al biglietto"):
        nome, dati = scarica(page, page.get_by_role("link", name="Firma HTML", exact=True))
        assert nome.endswith(".html") and dati.decode().count(f'href="{pubblico}"') == 2
    with nav.controllo(f"{RADICE}/…/social/…/firma.html", f"Salva il contatto · {pubblico}", "dalla firma si apre il biglietto"):
        posta = nav.contesto.new_page()
        posta.set_content(dati.decode())
        posta.get_by_role("link", name=f"Salva il contatto · {pubblico}", exact=True).click()
        expect(posta).to_have_url(pubblico)
        expect(posta.get_by_role("heading", level=1)).to_have_text("Anna Verdi")
        posta.wait_for_load_state()  # altrimenti si lascia la pagina mentre uno script e' ancora in arrivo
    with nav.controllo(f"{RADICE}/…/social/…/firma.html", "immagine della firma", "anche dall'immagine si apre il biglietto"):
        posta.set_content(dati.decode())
        posta.get_by_role("img", name="Anna Verdi", exact=True).click()
        expect(posta).to_have_url(pubblico)
        posta.wait_for_load_state()
        posta.close()
    with nav.controllo(f"{RADICE}/…/social", "Copia link", "indirizzo del biglietto negli appunti"):
        page.get_by_role("button", name="Copia link", exact=True).click()
        expect(page.locator("#feedback")).to_have_text("Copiato.")
        assert page.evaluate("navigator.clipboard.readText()") == pubblico
    with nav.controllo(f"{RADICE}/…/social", "Copia testo", "testo completo negli appunti"):
        page.evaluate("navigator.clipboard.writeText('')")
        page.get_by_role("button", name="Copia testo", exact=True).click()
        attendi(page, lambda: page.evaluate("navigator.clipboard.readText()"))
        assert page.evaluate("navigator.clipboard.readText()").splitlines() == [
            "Anna Verdi", "Enologa · Cantina Colle", "Salva il mio contatto", pubblico]
    with nav.controllo(f"{RADICE}/…/social", "Condividi", "senza condivisione del telefono il testo si copia"):
        page.evaluate("navigator.clipboard.writeText('')")
        page.evaluate("Object.defineProperty(navigator, 'share', {value: undefined, configurable: true})")
        page.get_by_role("button", name="Condividi", exact=True).click()
        assert attendi(page, lambda: page.evaluate("navigator.clipboard.readText()")).endswith(pubblico)
    for nome, lato in (("QR a destra", "right"), ("QR a sinistra", "left")):
        with nav.controllo(f"{RADICE}/…/social", nome, "la foto ha il QR dal lato scelto, leggibile"):
            page.get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(re.compile(f"side={lato}#ritratto$"))
            _, dati = scarica(page, page.get_by_role("link", name="Scarica foto · 1080 × 1080", exact=True))
            figura = Image.open(io.BytesIO(dati)).convert("RGB")
            meta = figura.crop((540, 0, 1080, 1080) if lato == "right" else (0, 0, 540, 1080))
            assert leggi_qr(figura) == pubblico and leggi_qr(meta) == pubblico
    for nome, stile in (("Studio", "studio"), ("Linea", "linea"), ("Avorio", "classico")):
        with nav.controllo(f"{RADICE}/…/social", nome, "le immagini passano allo stile scelto"):
            page.get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(re.compile(f"style={stile}"))
            expect(page.locator("#hero")).to_have_attribute("src", re.compile(f"/social/{stile}/post\\.png"))
            expect(page.get_by_role("link", name=nome, exact=True)).to_have_attribute("aria-current", "true")
    with nav.controllo(f"{RADICE}/…/social", "Apri il biglietto", "si apre la pagina pubblica"):
        page.get_by_role("link", name="Apri il biglietto", exact=True).click()
        expect(page).to_have_url(pubblico)
        expect(page.get_by_role("heading", level=1)).to_have_text("Anna Verdi")
    with nav.controllo(f"{RADICE}/…/social", "← Gestisci biglietto", "si torna al biglietto"):
        page.goto(social)
        page.get_by_role("link", name="← Gestisci biglietto", exact=True).click()
        expect(page).to_have_url(f"{BASE}{RADICE}/{slug}")
        expect(page.locator('[name="last_name"]')).to_have_value("Verdi")


def prova_collaboratori(nav, db, cantina, nuovo_studio):
    page, studio = nav.page, nuovo_studio()
    entra(nav, cantina)
    slug = pubblicato(nav, db, cantina)
    altro = nav.altro_accesso(studio)
    altro.goto(RADICE)
    altro.get_by_text("Il mio codice collaboratore").click()
    codice = altro.locator("details code").inner_text()
    with nav.controllo(f"{RADICE}/…", "Salva accesso", "codice sbagliato: avviso e nessun accesso"):
        nav.ammetti("status of 422")
        page.get_by_label("Collaboratore con accesso alla bozza").fill(studio["email"])
        page.get_by_label("Codice collaboratore").fill("0" * 16)
        page.get_by_role("button", name="Salva accesso", exact=True).click()
        expect(page.get_by_text("Verifica email e codice del collaboratore.")).to_be_visible()
        assert biglietti(db, cantina)[0]["editor_user_id"] is None
    page.goto(f"{RADICE}/{slug}")
    with nav.controllo(f"{RADICE}/…", "Salva accesso", "codice giusto: il collaboratore vede la bozza"):
        page.get_by_label("Collaboratore con accesso alla bozza").fill(studio["email"])
        page.get_by_label("Codice collaboratore").fill(codice)
        page.get_by_role("button", name="Salva accesso", exact=True).click()
        expect(page.get_by_label("Collaboratore con accesso alla bozza")).to_have_value(studio["email"])
        assert biglietti(db, cantina)[0]["editor_user_id"] == studio["id"]
    with nav.controllo(RADICE, "Modifica bozza condivisa", "si apre la bozza, senza i comandi del titolare", "studio"):
        altro.goto(RADICE)
        altro.get_by_role("link", name="Modifica bozza condivisa", exact=True).click()
        expect(altro).to_have_url(f"{BASE}{RADICE}/{slug}")
        expect(altro.get_by_text("Hai accesso alla bozza.")).to_be_visible()
        expect(altro.get_by_role("button", name=re.compile("pubblica|Sospendi|accesso"))).to_have_count(0)
    with nav.controllo(f"{RADICE}/…", "Salva bozza", "modifica in bozza, pagina pubblica invariata", "studio"):
        compila(altro, {"job_title": "Direttrice"})
        altro.get_by_role("button", name="Salva bozza", exact=True).click()
        attendi(altro, lambda: biglietti(db, cantina)[0]["draft"]["job_title"] == "Direttrice")
        assert biglietti(db, cantina)[0]["published"]["job_title"] == "Enologa"
    page.goto(f"{RADICE}/{slug}")
    with nav.controllo(f"{RADICE}/…", "Salva accesso", "email svuotata: accesso tolto subito"):
        page.get_by_label("Collaboratore con accesso alla bozza").fill("")
        page.get_by_role("button", name="Salva accesso", exact=True).click()
        attendi(page, lambda: biglietti(db, cantina)[0]["editor_user_id"] is None)
        nav.ammetti("status of 404")
        altro.goto(f"{RADICE}/{slug}")
        expect(altro.get_by_role("heading", level=1)).to_have_text("Pagina non trovata")
    page.goto(RADICE)
    with nav.controllo(RADICE, "Aggiungi collaboratore con lo stesso stile", "azienda già scritta, persona da scrivere"):
        page.get_by_role("link", name="Aggiungi collaboratore con lo stesso stile", exact=True).click()
        expect(page).to_have_url(f"{BASE}{RADICE}/{slug}/colleague")
        expect(page.locator('[name="company"]')).to_have_value("Cantina Colle")
        expect(page.locator('[name="first_name"]')).to_have_value("")
    with nav.controllo(f"{RADICE}/…/colleague", "Salva e pubblica", "secondo biglietto con la stessa azienda"):
        compila(page, {"first_name": "Luca", "last_name": "Neri"})
        page.get_by_role("button", name="Salva e pubblica", exact=True).click()
        expect(page.get_by_role("link", name="Apri pubblicazione", exact=True)).to_be_visible()
        nuovi = [b["published"] for b in biglietti(db, cantina) if b["slug"] != slug]
        assert [(b["first_name"], b["company"], b["mobile"]) for b in nuovi] == [("Luca", "Cantina Colle", "")]
