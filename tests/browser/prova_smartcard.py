"""Area SmartCard Social: prova gratuita, stili, formati, foto con QR, firma, kit e condivisione."""
from __future__ import annotations

import io
import re
import zipfile

import pytest
from ambiente import BASE
from biglietti_comuni import (
    DOMINIO,
    ELENCO,
    accedi,
    crea_biglietto,
    doppio_invio,
    immagine,
    siti_finti,
)
from PIL import Image
from playwright.sync_api import expect
from strumenti import leggi_qr, scarica

pytestmark = pytest.mark.area("smartcard")
KIT = "/app/business-cards/…/social"
STILI = {"classico": "Avorio", "studio": "Studio", "linea": "Linea"}
FORMATI = {
    "profilo": ("Profilo", 1080, 1080), "post": ("Post quadrato", 1080, 1080), "verticale": ("Post verticale", 1080, 1350),
    "storia": ("Storia e stato WhatsApp", 1080, 1920), "link": ("Anteprima link", 1200, 630), "firma": ("Firma email", 960, 270),
}


def attiva_prova(db, account, giorni_fa=0):
    db.execute(
        """INSERT INTO smartcard_trials (owner_id, started_at, expires_at)
           VALUES (%s, now() - %s * interval '1 day', now() - %s * interval '1 day' + interval '2160 hours')""",
        (account["id"], giorni_fa, giorni_fa))


@pytest.fixture
def kit(nav, db, cantina):
    """Pagina SmartCard gia' aperta di un biglietto pubblicato con foto."""
    slug = crea_biglietto(db, cantina, photo=immagine("#d9c3ae"))
    attiva_prova(db, cantina)
    accedi(nav, cantina)
    nav.page.goto(f"{ELENCO}/{slug}/social")
    expect(nav.page.get_by_role("heading", level=1)).to_have_text("SmartCard Social")
    return slug


def immagine_pronta(page, selettore):
    page.wait_for_function("s => { const e = document.querySelector(s); return e.complete && e.naturalWidth > 0 }", arg=selettore)


def apri(page, nome):
    page.get_by_role("link", name=nome, exact=True).click()


def misura_e_qr(dati):
    with Image.open(io.BytesIO(dati)) as figura:
        figura.load()
        return figura.format, figura.size, leggi_qr(figura)


def prova_attiva_la_prova_gratuita(nav, db, cantina):
    page, slug = nav.page, crea_biglietto(db, cantina)
    accedi(nav, cantina)
    page.goto(ELENCO)
    with nav.controllo(ELENCO, "SmartCard Social", "senza prova attiva si torna al riquadro che la spiega"):
        apri(page, "SmartCard Social")
        expect(page).to_have_url(f"{BASE}{ELENCO}#smartcard")
    with nav.controllo(ELENCO, "Attiva 90 giorni gratis", "una sola prova di 90 giorni e nessun ordine, anche con doppio clic"):
        doppio_invio(page, page.get_by_role("button", name="Attiva 90 giorni gratis", exact=True), f"{ELENCO}/social/trial/start")
        expect(page.get_by_text("Prova attiva fino al")).to_be_visible()
        riga = db.execute("SELECT expires_at - started_at AS durata FROM smartcard_trials WHERE owner_id=%s", (cantina["id"],)).fetchall()
        assert [r["durata"].days for r in riga] == [90]
        assert db.execute("SELECT count(*) AS n FROM orders WHERE user_id=%s", (cantina["id"],)).fetchone()["n"] == 0
    with nav.controllo(ELENCO, "SmartCard Social", "con la prova attiva si apre il kit"):
        apri(page, "SmartCard Social")
        expect(page).to_have_url(re.compile(rf"/{slug}/social$"))
        expect(page.locator(".sc-name")).to_have_text("Ada Prova")


def prova_stili(nav, kit):
    page = nav.page
    for lato in ("left", "right"):
        page.goto(f"{ELENCO}/{kit}/social?side={lato}")
        for chiave, nome in (*list(STILI.items())[1:], ("classico", "Avorio")):
            with nav.controllo(KIT, nome, f"stile scelto e anteprima ridisegnata, QR a {lato}"):
                apri(page, nome)
                expect(page).to_have_url(re.compile(rf"\?style={chiave}" + ("&side=right$" if lato == "right" else "$")))
                expect(page.get_by_role("link", name=nome, exact=True)).to_have_attribute("aria-current", "true")
                expect(page.locator("#hero")).to_have_attribute("src", re.compile(rf"/social/{chiave}/post\.png"))
                immagine_pronta(page, "#hero")
                expect(page.locator(".sc-row a.chosen", has_text="QR a")).to_have_text("QR a destra" if lato == "right" else "QR a sinistra")


def prova_formati(nav, kit):
    page = nav.page
    for chiave, (nome, larghezza, altezza) in FORMATI.items():
        testo = f"{nome} {larghezza} × {altezza}"
        with nav.controllo(KIT, testo, "anteprima grande nel formato scelto"):
            pulsante = page.locator(f"button[data-kind={chiave}]")
            pulsante.click()
            expect(pulsante).to_have_attribute("aria-pressed", "true")
            expect(page.locator("button[data-kind][aria-pressed=true]")).to_have_count(1)
            expect(page.locator("#hero")).to_have_attribute("src", re.compile(rf"/{chiave}\.png"))
            immagine_pronta(page, "#hero")
            assert page.locator("#hero").evaluate("e => [e.naturalWidth, e.naturalHeight]") == [larghezza, altezza]
        with nav.controllo(KIT, "Scarica PNG", f"{chiave}: misura dichiarata e QR del biglietto"):
            file, dati = scarica(page, page.get_by_role("link", name="Scarica PNG", exact=True))
            assert file == f"smartcard-classico-{chiave}.png"
            assert misura_e_qr(dati) == ("PNG", (larghezza, altezza), f"{DOMINIO}/c/{kit}")


def prova_foto_con_qr(nav, kit):
    page = nav.page
    meta = {}
    for nome, lato in (("QR a destra", "right"), ("QR a sinistra", "left")):
        with nav.controllo(KIT, nome, "foto profilo ridisegnata con il QR dal lato scelto"):
            apri(page, nome)
            expect(page).to_have_url(re.compile(rf"side={lato}#ritratto$"))
            expect(page.get_by_text("QR verificato sul PNG")).to_be_visible()
            immagine_pronta(page, ".sc-portrait img")
        with nav.controllo(KIT, "Scarica foto · 1080 × 1080", f"{lato}: foto quadrata con il QR leggibile"):
            file, dati = scarica(page, page.get_by_role("link", name="Scarica foto · 1080 × 1080", exact=True))
            assert file == "smartcard-classico-profilo-discreto.png"
            assert misura_e_qr(dati) == ("PNG", (1080, 1080), f"{DOMINIO}/c/{kit}")
            meta[lato] = dati
            with Image.open(io.BytesIO(dati)) as figura:
                mezzo = figura.crop((0, 540, 540, 1080) if lato == "left" else (540, 540, 1080, 1080))
                assert leggi_qr(mezzo) == f"{DOMINIO}/c/{kit}"
    assert meta["left"] != meta["right"]


def prova_firma_html(nav, kit):
    page = nav.page
    with nav.controllo(KIT, "Firma HTML", "file con immagine e link permanente del biglietto"):
        file, dati = scarica(page, page.get_by_role("link", name="Firma HTML", exact=True))
        assert file == "smartcard-classico-firma.html"
    firma = nav.nuovo_contesto().new_page()
    siti_finti(firma)
    testo = f"Salva il contatto · {DOMINIO}/c/{kit}"
    for elemento, premuto in ((firma.locator("a:has(img)"), "immagine della firma"), (firma.get_by_role("link", name=testo, exact=True), testo)):
        firma.set_content(dati.decode())
        assert firma.locator("img").evaluate("e => e.decode().then(() => e.naturalWidth)") == 960
        with nav.controllo("/app/business-cards/…/social/…/firma.html", premuto, "apre il biglietto pubblicato", "visitatore"):
            elemento.click()
            expect(firma).to_have_url(f"{DOMINIO}/c/{kit}")
            expect(firma.get_by_role("heading", level=1)).to_have_text("Ada Prova")


def prova_kit_completo(nav, kit):
    page = nav.page
    with nav.controllo(KIT, "Scarica tutto · ZIP", "tutti i formati con il QR giusto, foto, firma, testo e link"):
        file, dati = scarica(page, page.get_by_role("link", name="Scarica tutto · ZIP", exact=True))
        assert file == "smartcard-classico-kit.zip"
        with zipfile.ZipFile(io.BytesIO(dati)) as archivio:
            assert archivio.testzip() is None
            assert set(archivio.namelist()) == {*(f"{k}.png" for k in FORMATI), "profilo-discreto.png", "verifica-profilo.txt", "firma.html", "testo.txt", "link.txt"}
            for chiave, (_, larghezza, altezza) in FORMATI.items():
                assert misura_e_qr(archivio.read(f"{chiave}.png")) == ("PNG", (larghezza, altezza), f"{DOMINIO}/c/{kit}"), chiave
            assert archivio.read("link.txt").decode() == f"{DOMINIO}/c/{kit}"
            assert archivio.read("testo.txt").decode() == f"Ada Prova\nEnologa · Cantina Finta\nSalva il mio contatto\n{DOMINIO}/c/{kit}"


def prova_copia_e_condividi(nav, kit):
    page = nav.page
    link, testo = f"{DOMINIO}/c/{kit}", f"Ada Prova\nEnologa · Cantina Finta\nSalva il mio contatto\n{DOMINIO}/c/{kit}"
    nav.contesto.grant_permissions(["clipboard-read", "clipboard-write"], origin=BASE)
    page.add_init_script("Object.defineProperty(navigator, 'share', {value: undefined, configurable: true})")
    page.reload()
    for nome, atteso in (("Copia link", link), ("Copia testo", testo), ("Condividi", testo)):
        with nav.controllo(KIT, nome, "negli appunti c'e' il contenuto giusto e la pagina lo conferma"):
            page.evaluate("navigator.clipboard.writeText('vuoto')")
            page.evaluate("document.getElementById('feedback').textContent = ''")
            page.get_by_role("button", name=nome, exact=True).click()
            expect(page.locator("#feedback")).to_have_text("Copiato.")
            assert page.evaluate("navigator.clipboard.readText()") == atteso
    page.add_init_script("""window.condivisi = [];
        Object.defineProperty(navigator, 'share', {value: async dati => { window.condivisi.push(dati); }, configurable: true})""")
    page.add_init_script("navigator.clipboard.writeText = async () => { throw new Error('negato'); }")
    page.reload()
    with nav.controllo(KIT, "Condividi", "con la condivisione del telefono passa testo e link, una volta sola"):
        page.get_by_role("button", name="Condividi", exact=True).click()
        page.wait_for_function("window.condivisi.length === 1")
        assert page.evaluate("window.condivisi[0]") == {"text": testo.rsplit("\n", 1)[0], "url": link}
    with nav.controllo(KIT, "Copia testo", "se il browser nega gli appunti, il testo resta selezionato da copiare a mano"):
        page.get_by_role("button", name="Copia testo", exact=True).click()
        expect(page.locator("#feedback")).to_have_text("Copia manualmente il testo selezionato.")
        assert link in page.evaluate("getSelection().toString()")


def prova_collegamenti(nav, kit):
    page = nav.page
    siti_finti(page)
    with nav.controllo(KIT, "Apri il biglietto", "pagina pubblica del biglietto sul dominio ufficiale"):
        apri(page, "Apri il biglietto")
        expect(page).to_have_url(f"{DOMINIO}/c/{kit}")
        expect(page.get_by_role("heading", level=1)).to_have_text("Ada Prova")
    page.go_back()
    with nav.controllo(KIT, "← Gestisci biglietto", "torna alla scheda da modificare"):
        apri(page, "← Gestisci biglietto")
        expect(page).to_have_url(f"{BASE}{ELENCO}/{kit}")
        expect(page.get_by_label("Nome", exact=True)).to_have_value("Ada")


def prova_senza_foto(nav, db, cantina):
    page, slug = nav.page, crea_biglietto(db, cantina)
    attiva_prova(db, cantina)
    accedi(nav, cantina)
    page.goto(f"{ELENCO}/{slug}/social")
    with nav.controllo(KIT, "foto mancante", "spiega cosa fare e non offre un file vuoto"):
        expect(page.get_by_text("Aggiungi una foto al biglietto e pubblicalo per creare il profilo con QR.")).to_be_visible()
        for nome in ("Scarica foto · 1080 × 1080", "QR a destra", "QR a sinistra"):
            expect(page.get_by_role("link", name=nome)).to_have_count(0)
    with nav.controllo(KIT, "Scarica tutto · ZIP", "il kit resta completo degli altri formati"):
        _, dati = scarica(page, page.get_by_role("link", name="Scarica tutto · ZIP", exact=True))
        with zipfile.ZipFile(io.BytesIO(dati)) as archivio:
            assert "profilo-discreto.png" not in archivio.namelist() and "storia.png" in archivio.namelist()


def prova_chi_non_puo_entrare(nav, db, cantina, nuovo_studio):
    page, slug, studio = nav.page, crea_biglietto(db, cantina), nuovo_studio()
    attiva_prova(db, cantina, giorni_fa=91)
    attiva_prova(db, studio)
    accedi(nav, cantina)
    with nav.controllo(KIT, "prova terminata", "torna al riquadro che lo spiega; il biglietto pubblico resta attivo"):
        page.goto(f"{ELENCO}/{slug}/social")
        expect(page).to_have_url(f"{BASE}{ELENCO}#smartcard")
        expect(page.get_by_text("Prova terminata il")).to_be_visible()
        assert page.request.get(f"{BASE}/c/{slug}").status == 200
    nav.ammetti("404")
    with nav.controllo(KIT, "biglietto di un altro account", "il kit non si apre", "studio"):
        altra = nav.altro_accesso(studio)
        assert altra.goto(f"{ELENCO}/{slug}/social").status == 404
    db.execute("DELETE FROM smartcard_trials WHERE owner_id=%s", (cantina["id"],))
    attiva_prova(db, cantina)
    page.goto(f"{ELENCO}/{slug}/social")
    db.execute("UPDATE business_cards SET suspended_at=now() WHERE slug=%s", (slug,))
    with nav.controllo(KIT, "Studio", "biglietto sospeso nel frattempo: il kit si chiude"):
        apri(page, "Studio")
        expect(page).to_have_url(re.compile(r"\?style=studio$"))
        expect(page.locator("#hero")).to_have_count(0)
    db.execute("DELETE FROM sessions WHERE user_id=%s", (cantina["id"],))
    with nav.controllo(KIT, "sessione scaduta", "si torna al login"):
        page.goto(f"{ELENCO}/{slug}/social")
        expect(page).to_have_url(re.compile("/login"))
