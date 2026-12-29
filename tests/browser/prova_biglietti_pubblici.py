"""Area biglietti pubblici: ogni pulsante visto da chi riceve il contatto, in italiano e in inglese."""
from __future__ import annotations

import re

import pytest
from ambiente import BASE, MOTORE
from biglietti_comuni import ELENCO, SITI, accedi, crea_biglietto, siti_finti
from playwright.sync_api import expect
from strumenti import scarica
from strumenti_moduli import attendi

pytestmark = pytest.mark.area("biglietti_pubblici")
# Testo italiano, testo inglese, destinazione esatta.
CONTATTI = (
    ("Chiama", "Call", "tel:+393330000001"),
    ("WhatsApp", "WhatsApp", "https://wa.me/393330000002"),
    ("Invia email", "Email", "mailto:ada@example.test"),
    ("Telefono ufficio", "Office phone", "tel:+390820000003"),
    ("Email aziendale", "Company email", "mailto:ufficio@example.test"),
    ("Sito internet", "Website", f"{SITI}/sito"),
    ("Shop", "Shop", f"{SITI}/shop"),
    ("Indicazioni stradali", "Directions", f"{SITI}/mappa"),
    ("Vigneti", "Vigneti", f"{SITI}/vigneti"),
    ("Accoglienza", "Accoglienza", f"{SITI}/accoglienza"),
    ("LinkedIn", "LinkedIn", f"{SITI}/linkedin"),
    ("Social", "Social", f"{SITI}/social"),
)


@pytest.fixture(params=["pubblica", "anteprima"])
def scheda(request, nav, db, cantina):
    """Indirizzo da aprire, nome della pagina nel registro e ruolo di chi la guarda."""
    slug = crea_biglietto(db, cantina)
    siti_finti(nav.page)
    if request.param == "pubblica":
        return f"/c/{slug}", "/c/…", "visitatore"
    accedi(nav, cantina)
    return f"{ELENCO}/{slug}/preview", "/app/business-cards/…/preview", "cantina"


@pytest.mark.parametrize("lingua", ["it", "en"])
def prova_ogni_contatto(nav, scheda, lingua):
    page, (indirizzo, pagina, ruolo) = nav.page, scheda
    partenza = f"{BASE}{indirizzo}?lang={lingua}"
    page.goto(partenza)
    for italiano, inglese, destinazione in CONTATTI:
        nome = italiano if lingua == "it" else inglese
        with nav.controllo(pagina, nome, f"{lingua}: apre {destinazione}", ruolo):
            elemento = page.get_by_role("link", name=nome, exact=True)
            expect(elemento).to_have_count(1)
            expect(elemento).to_have_attribute("href", destinazione)
            if destinazione.startswith("https:"):
                elemento.click()
                expect(page).to_have_url(destinazione)
                expect(page.get_by_role("heading", level=1)).to_have_text(destinazione)
                page.go_back()
                expect(page).to_have_url(partenza)
            else:
                # Il browser delle prove non ha telefono e posta: segnala l'indirizzo esatto che ha provato ad aprire.
                nav.ammetti(f"richiesta esterna non riuscita: {destinazione}")
                if MOTORE == "firefox":
                    # Firefox non segnala quella richiesta: resta il clic vero, con l'indirizzo annotato dalla pagina.
                    prima = len(nav.clic)
                    elemento.click()
                    attendi(page, lambda da=prima: nav.clic[da:], f"clic su {nome} non arrivato alla pagina")
                    assert [(c["pulsante"], c["schema"], c["destinazione"]) for c in nav.clic[prima:]] == [
                        (nome, destinazione.split(":")[0], f"GET {destinazione.split(':')[1]}")]
                else:
                    with page.expect_event("requestfailed", lambda r, attesa=destinazione: r.url == attesa):
                        elemento.click()
                expect(page).to_have_url(partenza)
                # Si riparte da una scheda nuova: in Firefox, dopo un indirizzo di posta, quella vecchia non riceve
                # piu' i clic nemmeno riaprendo la pagina.
                vecchia, page = page, nav.contesto.new_page()
                siti_finti(page)
                page.goto(partenza)
                vecchia.close()


@pytest.mark.parametrize("lingua", ["it", "en"])
def prova_salva_in_rubrica(nav, scheda, lingua):
    page, (indirizzo, pagina, ruolo) = nav.page, scheda
    page.goto(f"{indirizzo}?lang={lingua}")
    nome = "Salva in rubrica" if lingua == "it" else "Save contact"
    with nav.controllo(pagina, nome, "contatto valido con nome, telefoni, email e indirizzo", ruolo):
        file, contenuto = scarica(page, page.get_by_role("link", name=nome, exact=True))
        assert file == "contact.vcf"
        righe = contenuto.decode("utf-8").replace("\r\n ", "").split("\r\n")
        assert (righe[0], righe[-2]) == ("BEGIN:VCARD", "END:VCARD")
        for riga in ("N:Prova;Ada;;;", "FN:Ada Prova", "ORG:Cantina Finta", "TEL;TYPE=CELL,VOICE:+393330000001",
                     "TEL;TYPE=WORK,VOICE:+390820000003", "EMAIL;TYPE=INTERNET,PREF:ada@example.test",
                     "ADR;TYPE=WORK:;;Via Inventata 1;Borgo;;00000;Italia"):
            assert riga in righe, riga


def prova_cambio_lingua(nav, scheda):
    page, (indirizzo, pagina, ruolo) = nav.page, scheda
    page.goto(indirizzo)
    for nome, codice, qualifica, testo in (("English", "en", "Winemaker", "Test wines"), ("Italiano", "it", "Enologa", "Vini di prova")):
        with nav.controllo(pagina, nome, "la stessa scheda nella lingua scelta", ruolo):
            page.get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(f"{BASE}{indirizzo}?lang={codice}")
            expect(page.locator("html")).to_have_attribute("lang", codice)
            expect(page.get_by_text(qualifica, exact=True)).to_be_visible()
            expect(page.get_by_text(testo, exact=True)).to_be_visible()


@pytest.mark.parametrize("lingua", ["it", "en"])
def prova_condividi_contatto(nav, db, cantina, lingua):
    slug, nome = crea_biglietto(db, cantina), "Condividi contatto" if lingua == "it" else "Share contact"
    page = nav.page
    page.add_init_script("Object.defineProperty(navigator, 'share', {value: undefined, configurable: true})")
    page.goto(f"/c/{slug}?lang={lingua}")
    with nav.controllo("/c/…", nome, "senza condivisione del telefono mostra il link gia' selezionato", "visitatore"):
        campo = page.locator("#share-link")
        expect(campo).to_be_hidden()
        page.get_by_role("button", name=nome, exact=True).click()
        expect(campo).to_be_visible()
        expect(campo).to_have_value(f"{BASE}/c/{slug}")
        assert campo.evaluate("e => e.selectionEnd - e.selectionStart === e.value.length")
    telefono = nav.nuovo_contesto().new_page()
    telefono.add_init_script("""window.condivisi = [];
        Object.defineProperty(navigator, 'share', {value: async dati => { window.condivisi.push(dati); }, configurable: true})""")
    telefono.goto(f"/c/{slug}?lang={lingua}")
    with nav.controllo("/c/…", nome, "con la condivisione del telefono passa nome e link giusti", "visitatore"):
        telefono.get_by_role("button", name=nome, exact=True).click()
        telefono.wait_for_function("window.condivisi.length === 1")
        assert telefono.evaluate("window.condivisi[0]") == {"title": "Ada Prova", "url": f"{BASE}/c/{slug}"}
        expect(telefono.locator("#share-link")).to_be_hidden()


def prova_biglietto_sospeso_o_inesistente(nav, db, cantina):
    slug = crea_biglietto(db, cantina)
    db.execute("UPDATE business_cards SET suspended_at=now() WHERE slug=%s", (slug,))
    nav.ammetti("404")
    with nav.controllo("/c/…", "biglietto sospeso", "nessun dato personale e nessun contatto scaricabile", "visitatore"):
        for indirizzo in (f"/c/{slug}", f"/c/{slug}/contact.vcf", "/c/" + "0" * 24):
            assert nav.page.goto(indirizzo).status == 404
            expect(nav.page.get_by_text(re.compile("Ada|3330000001"))).to_have_count(0)
