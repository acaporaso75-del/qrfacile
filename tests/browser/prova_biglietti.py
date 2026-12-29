"""Area biglietti: creare, pubblicare, sospendere, condividere la bozza, stampare e scaricare il QR."""
from __future__ import annotations

import re

import pypdfium2
import pytest
from ambiente import crea_account
from biglietti_comuni import (
    DOMINIO,
    ELENCO,
    SCHEDA,
    accedi,
    biglietti,
    biglietto,
    crea_biglietto,
    dati,
    doppio_invio,
    immagine,
    stato_pubblico,
)
from playwright.sync_api import expect
from strumenti import leggi_file, leggi_qr, scarica

pytestmark = pytest.mark.area("biglietti")
NUOVO = "/app/business-cards/new"
BOZZA, PUBBLICA, SOSPENDI, RIATTIVA = "Salva bozza", "Salva e pubblica", "Sospendi", "Riattiva ultima pubblicazione"


def premi(page, nome):
    page.get_by_role("button", name=nome, exact=True).click()


def apri(page, nome):
    page.get_by_role("link", name=nome, exact=True).click()


def riempi(page, **valori):
    for nome, valore in valori.items():
        page.locator(f"[name={nome}]").fill(valore)


def salvato(page):
    expect(page).to_have_url(re.compile(r"/app/business-cards/[0-9a-f]{24}$"))
    return page.url.rsplit("/", 1)[1]


def prova_nuovo_biglietto_fino_alla_pubblicazione(nav, db, cantina):
    page = nav.page
    accedi(nav, cantina)
    page.goto(ELENCO)
    with nav.controllo(ELENCO, "Nuovo biglietto", "si apre il modulo vuoto"):
        apri(page, "Nuovo biglietto")
        expect(page).to_have_url(re.compile(NUOVO + "$"))
        expect(page.get_by_role("heading", name="Biglietto digitale")).to_be_visible()
        expect(page.get_by_label("Nome", exact=True)).to_have_value("")
    with nav.controllo(NUOVO, BOZZA, "senza nome il browser segnala il campo e non salva nulla"):
        premi(page, BOZZA)
        assert page.get_by_label("Nome", exact=True).evaluate("e => e.validity.valueMissing")
        assert biglietti(db, cantina) == []
    nav.ammetti("422")
    for campo, sbagliato, messaggio in (
        ("mobile", "0823 123456", "Cellulare (internazionale): inserire il prefisso internazionale"),
        ("website", "http://siti.example.test", "Sito istituzionale: usare un URL HTTPS valido"),
    ):
        with nav.controllo(NUOVO, BOZZA, f"{campo} sbagliato: dice quale campo correggere, tiene i dati e non salva"):
            riempi(page, first_name="Ada", last_name="Prova", **{campo: sbagliato})
            premi(page, BOZZA)
            expect(page.get_by_role("alert")).to_have_text(messaggio)
            expect(page.locator(f"[name={campo}]")).to_have_value(sbagliato)
            expect(page.get_by_label("Nome", exact=True)).to_have_value("Ada")
            assert biglietti(db, cantina) == []
            riempi(page, **{campo: ""})
    with nav.controllo(NUOVO, BOZZA, "bozza salvata con dati, modello e logo; nessuna pagina pubblica"):
        riempi(page, mobile="+39 333 0000001", company="Cantina Finta")
        page.locator("[name=template]").select_option("studio")
        page.locator("[name=logo]").set_input_files({"name": "logo.png", "mimeType": "image/png", "buffer": immagine("#eedfc8", (400, 200))})
        premi(page, BOZZA)
        slug = salvato(page)
        riga = biglietto(db, slug)
        assert riga["published"] is None and riga["owner_user_id"] == cantina["id"]
        assert (riga["draft"]["first_name"], riga["draft"]["mobile"], riga["draft"]["template"]) == ("Ada", "+393330000001", "studio")
        assert riga["draft"]["logo"]
        assert stato_pubblico(page, slug) == 404
        expect(page.get_by_role("button", name=SOSPENDI)).to_have_count(0)
    with nav.controllo(SCHEDA, PUBBLICA, "la pagina pubblica mostra i dati"):
        premi(page, PUBBLICA)
        expect(page.get_by_role("button", name=SOSPENDI, exact=True)).to_be_visible()
        assert biglietto(db, slug)["published"]["first_name"] == "Ada"
        ospite = nav.nuovo_contesto().new_page()
        ospite.goto(f"/c/{slug}")
        expect(ospite.get_by_role("heading", level=1)).to_have_text("Ada Prova")
    with nav.controllo(SCHEDA, BOZZA, "la modifica resta in bozza: chi scansiona vede ancora la versione pubblicata"):
        riempi(page, first_name="Bea")
        with page.expect_navigation():
            premi(page, BOZZA)
        expect(page.get_by_label("Nome", exact=True)).to_have_value("Bea")
        assert biglietto(db, slug)["draft"]["first_name"] == "Bea"
        ospite.reload()
        expect(ospite.get_by_role("heading", level=1)).to_have_text("Ada Prova")
    with nav.controllo(SCHEDA, SOSPENDI, "la pagina pubblica non risponde piu' e la bozza resta"):
        premi(page, SOSPENDI)
        expect(page.get_by_role("button", name=RIATTIVA, exact=True)).to_be_visible()
        assert biglietto(db, slug)["suspended_at"] and stato_pubblico(page, slug) == 404
        expect(page.get_by_role("link", name="Apri pubblicazione")).to_have_count(0)
    with nav.controllo(SCHEDA, RIATTIVA, "torna l'ultima versione pubblicata, non la bozza"):
        premi(page, RIATTIVA)
        expect(page.get_by_role("button", name=SOSPENDI, exact=True)).to_be_visible()
        assert biglietto(db, slug)["suspended_at"] is None
        ospite.reload()
        expect(ospite.get_by_role("heading", level=1)).to_have_text("Ada Prova")


def prova_immagini(nav, db, cantina):
    page = nav.page
    slug = crea_biglietto(db, cantina, pubblicato=False, logo=immagine("#eedfc8", (400, 200)))
    accedi(nav, cantina)
    page.goto(f"{ELENCO}/{slug}")
    nav.ammetti("422")
    with nav.controllo(SCHEDA, BOZZA, "un file che non e' un'immagine viene rifiutato e la bozza non cambia"):
        page.locator("[name=photo]").set_input_files({"name": "foto.png", "mimeType": "image/png", "buffer": b"non sono una foto"})
        premi(page, BOZZA)
        expect(page.get_by_role("alert")).to_have_text("Usa un file PNG, JPEG o WebP statico con dimensioni valide")
        assert "photo" not in biglietto(db, slug)["draft"]
    page.goto(f"{ELENCO}/{slug}")
    with nav.controllo(SCHEDA, BOZZA, "foto aggiunta e logo tolto con la sua casella"):
        page.locator("[name=photo]").set_input_files({"name": "foto.jpg", "mimeType": "image/jpeg", "buffer": immagine("#d9c3ae", formato="JPEG")})
        page.get_by_label("Rimuovi logo aziendale").check()
        with page.expect_navigation():
            premi(page, BOZZA)
        expect(page.get_by_label("Rimuovi fotografia")).to_be_visible()
        expect(page.get_by_label("Rimuovi logo aziendale")).to_have_count(0)
        bozza = biglietto(db, slug)["draft"]
        assert bozza["photo"] and "logo" not in bozza
        page.locator("iframe.device").scroll_into_view_if_needed()  # il riquadro si carica quando ci si arriva
        foto = page.frame_locator("iframe.device").locator("img.portrait")
        foto.scroll_into_view_if_needed()
        assert foto.evaluate("e => e.complete && e.naturalWidth > 0")


def prova_collegamenti_dell_elenco_e_della_scheda(nav, db, cantina):
    page = nav.page
    slug = crea_biglietto(db, cantina)
    accedi(nav, cantina)
    page.goto(ELENCO)
    for partenza, nome, arrivo, titolo in (
        (ELENCO, "Centro moduli", r"/app/start$", "Centro Moduli"),
        (ELENCO, "Gestisci", rf"/{slug}$", "Biglietto digitale"),
        (SCHEDA, "Tutti i biglietti", rf"{ELENCO}$", "Biglietti da visita digitali"),
        (SCHEDA, "Anteprima bozza", rf"/{slug}/preview$", "Ada Prova"),
        (SCHEDA, "Apri pubblicazione", rf"/c/{slug}$", "Ada Prova"),
    ):
        page.goto(partenza.replace("…", slug))
        with nav.controllo(partenza, nome, "si apre la pagina giusta"):
            apri(page, nome)
            expect(page).to_have_url(re.compile(arrivo))
            expect(page.get_by_role("heading", level=1)).to_have_text(titolo)
    for partenza in (ELENCO, SCHEDA):
        page.goto(partenza.replace("…", slug))
        with nav.controllo(partenza, "SmartCard Social", "si apre il kit del biglietto giusto"):
            apri(page, "SmartCard Social")
            expect(page).to_have_url(re.compile(rf"/{slug}/social$"))
            expect(page.get_by_role("heading", level=1)).to_have_text("SmartCard Social")
            expect(page.locator(".sc-name")).to_have_text("Ada Prova")
    with nav.controllo(SCHEDA, "Indietro", "il tasto Indietro riporta alla scheda con i suoi dati"):
        page.go_back()
        expect(page).to_have_url(re.compile(rf"/{slug}$"))
        expect(page.get_by_label("Nome", exact=True)).to_have_value("Ada")


def pagine_pdf(contenuto):
    documento = pypdfium2.PdfDocument(contenuto)
    try:
        return [(round(p.get_width() * 25.4 / 72), round(p.get_height() * 25.4 / 72), p.render(scale=4).to_pil(),
                 p.get_textpage().get_text_range()) for p in documento]
    finally:
        documento.close()


def prova_qr_e_pdf(nav, db, cantina):
    page = nav.page
    slug = crea_biglietto(db, cantina, logo=immagine("#eedfc8", (400, 200)))
    accedi(nav, cantina)
    page.goto(f"{ELENCO}/{slug}")
    for tipo in ("SVG", "PNG"):
        with nav.controllo(SCHEDA, f"Scarica QR {tipo}", "file valido con l'indirizzo pubblico del biglietto"):
            nome, contenuto = scarica(page, page.get_by_role("link", name=f"Scarica QR {tipo}", exact=True))
            assert nome == f"business-card-qr.{tipo.lower()}"
            assert leggi_file(nav, nome, contenuto) == f"{DOMINIO}/c/{slug}"
    for nome_link in ("Anteprima PDF", "Scarica PDF tipografia"):
        # Il browser delle prove non ha un lettore PDF: anche l'anteprima arriva come file.
        with nav.controllo(SCHEDA, nome_link, "PDF di due facce, 91 × 61 mm con abbondanza, nome e QR giusti"):
            nome, contenuto = scarica(page, page.get_by_role("link", name=nome_link, exact=True))
            assert nome == f"QRFacile-{slug}.pdf"
            fronte, retro = pagine_pdf(contenuto)
            assert fronte[:2] == retro[:2] == (91, 61)
            assert "Ada Prova" in retro[3]
            assert leggi_qr(retro[2]) == f"{DOMINIO}/c/{slug}"


def prova_pdf_non_stampabile(nav, db, cantina):
    page = nav.page
    slug = crea_biglietto(db, cantina, first_name="Иван")
    accedi(nav, cantina)
    page.goto(f"{ELENCO}/{slug}")
    nav.ammetti("422")
    apri(page, "Scarica PDF tipografia")
    expect(page.get_by_role("alert")).to_contain_text("Caratteri non supportati per la stampa")
    with nav.controllo("/app/business-cards/…/stampa.pdf", "Modifica biglietto", "dall'errore di stampa si torna alla scheda da correggere"):
        apri(page, "Modifica biglietto")
        expect(page).to_have_url(re.compile(rf"/{slug}$"))
        expect(page.get_by_label("Nome", exact=True)).to_have_value("Иван")


def prova_bozza_condivisa_con_un_collaboratore(nav, db, cantina, nuovo_studio):
    page, studio = nav.page, nuovo_studio()
    slug = crea_biglietto(db, cantina)
    altro = nav.altro_accesso(studio)
    altro.goto(ELENCO)
    with nav.controllo(ELENCO, "Il mio codice collaboratore", "mostra il codice da comunicare al titolare", "studio"):
        altro.locator("summary", has_text="Il mio codice collaboratore").click()
        expect(altro.locator("code")).to_be_visible()
        codice = altro.locator("code").inner_text()
        assert re.fullmatch("[0-9a-f]{16}", codice)
    accedi(nav, cantina)
    page.goto(f"{ELENCO}/{slug}")
    nav.ammetti("422")
    with nav.controllo(SCHEDA, "Salva accesso", "codice sbagliato: accesso negato e messaggio chiaro"):
        riempi(page, editor_email=studio["email"], editor_code="0" * 16)
        premi(page, "Salva accesso")
        expect(page.get_by_text("Verifica email e codice del collaboratore.")).to_be_visible()
        assert biglietto(db, slug)["editor_user_id"] is None
    page.goto(f"{ELENCO}/{slug}")
    with nav.controllo(SCHEDA, "Salva accesso", "email e codice giusti: accesso salvato"):
        riempi(page, editor_email=studio["email"], editor_code=codice)
        with page.expect_navigation():
            premi(page, "Salva accesso")
        expect(page.locator("[name=editor_email]")).to_have_value(studio["email"])
        assert biglietto(db, slug)["editor_user_id"] == studio["id"]
    altro.goto(ELENCO)
    with nav.controllo(ELENCO, "Modifica bozza condivisa", "il collaboratore apre la bozza e non puo' pubblicare", "studio"):
        apri(altro, "Modifica bozza condivisa")
        expect(altro).to_have_url(re.compile(rf"/{slug}$"))
        expect(altro.locator("button")).to_have_text([BOZZA])
    with nav.controllo(SCHEDA, BOZZA, "il collaboratore cambia la bozza, non la pagina pubblicata", "studio"):
        riempi(altro, first_name="Bea")
        with altro.expect_navigation():
            premi(altro, BOZZA)
        riga = biglietto(db, slug)
        assert (riga["draft"]["first_name"], riga["published"]["first_name"]) == ("Bea", "Ada")
    nav.ammetti("404")
    page.goto(f"{ELENCO}/{slug}")
    with nav.controllo(SCHEDA, "Salva accesso", "con l'email vuota l'accesso viene tolto davvero"):
        riempi(page, editor_email="")
        with page.expect_navigation():
            premi(page, "Salva accesso")
        assert biglietto(db, slug)["editor_user_id"] is None
        assert altro.goto(f"{ELENCO}/{slug}").status == 404


def prova_collega_con_lo_stesso_stile(nav, db, cantina):
    page = nav.page
    slug = crea_biglietto(db, cantina, template="linea", logo=immagine("#eedfc8", (400, 200)))
    accedi(nav, cantina)
    page.goto(ELENCO)
    with nav.controllo(ELENCO, "Aggiungi collaboratore con lo stesso stile", "azienda e stile gia' scritti, dati personali vuoti"):
        apri(page, "Aggiungi collaboratore con lo stesso stile")
        expect(page).to_have_url(re.compile(rf"/{slug}/colleague$"))
        expect(page.locator("[name=company]")).to_have_value("Cantina Finta")
        expect(page.locator("[name=template]")).to_have_value("linea")
        for vuoto in ("first_name", "last_name", "mobile", "direct_email"):
            expect(page.locator(f"[name={vuoto}]")).to_have_value("")
    with nav.controllo("/app/business-cards/…/colleague", BOZZA, "nuovo biglietto con lo stesso logo, il primo resta com'era"):
        riempi(page, first_name="Carlo", last_name="Collega")
        premi(page, BOZZA)
        nuovo = salvato(page)
        assert nuovo != slug
        assert biglietto(db, nuovo)["draft"]["logo"] == biglietto(db, slug)["draft"]["logo"]
        assert biglietto(db, slug)["draft"]["first_name"] == "Ada"


def prova_doppio_clic_su_un_biglietto_nuovo(nav, db, cantina):
    page = nav.page
    accedi(nav, cantina)
    page.goto(NUOVO)
    with nav.controllo(NUOVO, BOZZA, "il doppio clic crea un solo biglietto"):
        riempi(page, first_name="Ada", last_name="Prova")
        doppio_invio(page, page.get_by_role("button", name=BOZZA, exact=True), NUOVO)
        salvato(page)
        assert len(biglietti(db, cantina)) == 1


@pytest.mark.parametrize("pulsante", [BOZZA, PUBBLICA])
def prova_doppio_clic_su_un_biglietto_salvato(nav, db, cantina, pulsante):
    page = nav.page
    slug = crea_biglietto(db, cantina)
    accedi(nav, cantina)
    page.goto(f"{ELENCO}/{slug}")
    with nav.controllo(SCHEDA, pulsante, "il doppio clic salva e lascia sulla scheda, senza errori"):
        riempi(page, first_name="Bea")
        doppio_invio(page, page.get_by_role("button", name=pulsante, exact=True), f"{ELENCO}/{slug}")
        expect(page.get_by_label("Nome", exact=True)).to_have_value("Bea")
        assert biglietto(db, slug)["published" if pulsante == PUBBLICA else "draft"]["first_name"] == "Bea"


def prova_modifica_in_due_finestre(nav, db, cantina):
    page = nav.page
    slug = crea_biglietto(db, cantina)
    accedi(nav, cantina)
    seconda = nav.contesto.new_page()
    for finestra in (page, seconda):
        finestra.goto(f"{ELENCO}/{slug}")
    riempi(page, first_name="Bea")
    with page.expect_navigation():
        premi(page, BOZZA)
    nav.ammetti("409")
    with nav.controllo(SCHEDA, BOZZA, "la finestra vecchia non cancella le modifiche piu' recenti"):
        riempi(seconda, first_name="Vecchia")
        premi(seconda, BOZZA)
        expect(seconda.get_by_text("Il biglietto è stato modificato: ricarica la pagina")).to_be_visible()
        assert biglietto(db, slug)["draft"]["first_name"] == "Bea"


def prova_sessione_scaduta_e_permesso_mancante(nav, db, cantina, nuovo_studio):
    page, slug = nav.page, crea_biglietto(db, cantina)
    nav.ammetti("404")
    for ruolo, estraneo in (("studio", nuovo_studio()), ("business", crea_account(db, "business"))):
        with nav.controllo(SCHEDA, "biglietto di un altro account", "la scheda non si apre", ruolo):
            altra = nav.altro_accesso(estraneo)
            assert altra.goto(f"{ELENCO}/{slug}").status == 404
            expect(altra.get_by_text("Ada")).to_have_count(0)
    accedi(nav, cantina)
    page.goto(f"{ELENCO}/{slug}")
    # L'anteprima si carica quando diventa visibile: deve farlo prima che la sessione finisca.
    page.locator("iframe.device").scroll_into_view_if_needed()
    expect(page.frame_locator("iframe.device").get_by_role("heading", level=1)).to_have_text("Ada Prova")
    db.execute("DELETE FROM sessions WHERE user_id=%s", (cantina["id"],))
    with nav.controllo(SCHEDA, PUBBLICA, "sessione scaduta: si torna al login e non cambia nulla"):
        riempi(page, first_name="Bea")
        premi(page, PUBBLICA)
        expect(page).to_have_url(re.compile("/login"))
        assert biglietto(db, slug)["draft"] == biglietto(db, slug)["published"] == dati()
