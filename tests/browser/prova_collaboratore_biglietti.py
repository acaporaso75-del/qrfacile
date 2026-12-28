"""Area collaboratore, biglietti da visita: i propri, dalla bozza alla stampa, e quelli di altri."""
from __future__ import annotations

import re

import pypdfium2
import pytest
from aiuti_collaboratore import RUOLO, collaboratore, nuovo_collaboratore, scade  # noqa: F401 - fixture comprese
from biglietti_comuni import DOMINIO, ELENCO, SCHEDA, accedi, biglietti, biglietto, crea_biglietto, dati, doppio_invio, immagine, stato_pubblico
from playwright.sync_api import expect
from prova_biglietti import BOZZA, NUOVO, PUBBLICA, RIATTIVA, SOSPENDI, apri, premi, riempi, salvato
from strumenti import leggi_file, scarica

pytestmark = pytest.mark.area("collaboratore_biglietti")
CODICE, VCARD = "Il mio codice collaboratore", "Biglietti da visita digitali"


def prova_dal_menu_al_biglietto_pubblicato(nav, db, collaboratore):  # noqa: F811
    page = nav.page
    accedi(nav, collaboratore)
    page.goto("/app/start")
    riquadro = page.locator("button[name=mode][value=vcard]")
    elemento = " ".join(riquadro.inner_text().split())
    with nav.controllo("/app/start", elemento, "si apre l'elenco dei biglietti", RUOLO):
        riquadro.click()
        expect(page).to_have_url(re.compile(ELENCO + "$"))
        expect(page.get_by_role("heading", level=1)).to_have_text(VCARD)
    with nav.controllo(ELENCO, "Nuovo biglietto", "si apre il modulo vuoto", RUOLO):
        apri(page, "Nuovo biglietto")
        expect(page).to_have_url(re.compile(NUOVO + "$"))
        expect(page.get_by_label("Nome", exact=True)).to_have_value("")
    with nav.controllo(NUOVO, BOZZA, "senza nome il browser ferma l'invio", RUOLO):
        premi(page, BOZZA)
        assert page.get_by_label("Nome", exact=True).evaluate("e => e.validity.valueMissing") and biglietti(db, collaboratore) == []
    nav.ammetti("422")
    with nav.controllo(NUOVO, BOZZA, "cellulare sbagliato: dice quale campo correggere e tiene i dati", RUOLO):
        riempi(page, first_name="Ada", last_name="Prova", mobile="0823 123456")
        premi(page, BOZZA)
        expect(page.get_by_role("alert")).to_contain_text("inserire il prefisso internazionale")
        expect(page.get_by_label("Nome", exact=True)).to_have_value("Ada")
        assert biglietti(db, collaboratore) == []
    with nav.controllo(NUOVO, BOZZA, "doppio clic: una sola bozza, sua e non pubblica", RUOLO):
        riempi(page, mobile="+39 333 0000001")
        doppio_invio(page, page.get_by_role("button", name=BOZZA, exact=True), NUOVO)
        slug = salvato(page)
        assert [b["slug"] for b in biglietti(db, collaboratore)] == [slug]
        assert biglietto(db, slug)["published"] is None and stato_pubblico(page, slug) == 404
    with nav.controllo(SCHEDA, PUBBLICA, "la pagina pubblica mostra i dati", RUOLO):
        premi(page, PUBBLICA)
        expect(page.get_by_role("button", name=SOSPENDI, exact=True)).to_be_visible()
        ospite = nav.nuovo_contesto().new_page()
        ospite.goto(f"/c/{slug}")
        expect(ospite.get_by_role("heading", level=1)).to_have_text("Ada Prova")
    with nav.controllo(SCHEDA, SOSPENDI, "la pagina pubblica non risponde più", RUOLO):
        premi(page, SOSPENDI)
        expect(page.get_by_role("button", name=RIATTIVA, exact=True)).to_be_visible()
        assert biglietto(db, slug)["suspended_at"] and stato_pubblico(page, slug) == 404
    with nav.controllo(SCHEDA, RIATTIVA, "torna l'ultima versione pubblicata", RUOLO):
        premi(page, RIATTIVA)
        expect(page.get_by_role("button", name=SOSPENDI, exact=True)).to_be_visible()
        assert stato_pubblico(page, slug) == 200


def prova_collegamenti_e_file(nav, db, collaboratore):  # noqa: F811
    page = nav.page
    slug = crea_biglietto(db, collaboratore, logo=immagine("#eedfc8", (400, 200)))
    accedi(nav, collaboratore)
    for partenza, elemento, arrivo, titolo in (
        (ELENCO, "Centro moduli", r"/app/start$", "Centro Moduli"), (ELENCO, "Gestisci", rf"/{slug}$", "Biglietto digitale"),
        (ELENCO, "SmartCard Social", rf"/{slug}/social$", "SmartCard Social"), (SCHEDA, "SmartCard Social", rf"/{slug}/social$", "SmartCard Social"),
        (SCHEDA, "Tutti i biglietti", rf"{ELENCO}$", VCARD), (SCHEDA, "Anteprima bozza", rf"/{slug}/preview$", "Ada Prova"),
        (SCHEDA, "Apri pubblicazione", rf"/c/{slug}$", "Ada Prova"),
    ):
        page.goto(partenza.replace("…", slug))
        with nav.controllo(partenza, elemento, "si apre la pagina giusta", RUOLO):
            apri(page, elemento)
            expect(page).to_have_url(re.compile(arrivo))
            expect(page.get_by_role("heading", level=1)).to_have_text(titolo)
    page.goto(f"{ELENCO}/{slug}")
    for tipo in ("SVG", "PNG"):
        with nav.controllo(SCHEDA, f"Scarica QR {tipo}", "file valido con l'indirizzo pubblico del biglietto", RUOLO):
            nome, contenuto = scarica(page, page.get_by_role("link", name=f"Scarica QR {tipo}", exact=True))
            assert leggi_file(nav, nome, contenuto) == f"{DOMINIO}/c/{slug}"
    for elemento in ("Anteprima PDF", "Scarica PDF tipografia"):
        with nav.controllo(SCHEDA, elemento, "PDF di due facce con il nome giusto", RUOLO):
            _, contenuto = scarica(page, page.get_by_role("link", name=elemento, exact=True))
            documento = pypdfium2.PdfDocument(contenuto)
            try:
                assert len(documento) == 2 and "Ada Prova" in documento[1].get_textpage().get_text_range()
            finally:
                documento.close()
    page.goto(ELENCO)
    with nav.controllo(ELENCO, "Aggiungi collaboratore con lo stesso stile", "azienda già scritta, dati personali vuoti", RUOLO):
        apri(page, "Aggiungi collaboratore con lo stesso stile")
        expect(page).to_have_url(re.compile(rf"/{slug}/colleague$"))
        expect(page.locator("[name=company]")).to_have_value("Cantina Finta")
        expect(page.locator("[name=first_name]")).to_have_value("")


def prova_accesso_dato_a_un_collaboratore(nav, db, cantina, collaboratore):  # noqa: F811
    page, slug = nav.page, crea_biglietto(db, cantina)
    altro = nav.altro_accesso(collaboratore)
    altro.goto(ELENCO)
    altro.locator("summary", has_text=CODICE).click()
    codice = altro.locator("code").inner_text()
    accedi(nav, cantina)
    page.goto(f"{ELENCO}/{slug}")
    with nav.controllo(SCHEDA, "Salva accesso", "email e codice giusti di un collaboratore: accesso salvato"):
        riempi(page, editor_email=collaboratore["email"], editor_code=codice)
        with page.expect_navigation():
            premi(page, "Salva accesso")
        expect(page.locator("[name=editor_email]")).to_have_value(collaboratore["email"])
        assert biglietto(db, slug)["editor_user_id"] == collaboratore["id"]
    altro.goto(ELENCO)
    with nav.controllo(ELENCO, "Modifica bozza condivisa", "il collaboratore apre la bozza e non può pubblicare", RUOLO):
        apri(altro, "Modifica bozza condivisa")
        expect(altro).to_have_url(re.compile(rf"/{slug}$"))
        expect(altro.locator("button")).to_have_text([BOZZA])


def prova_biglietti_di_altri(nav, db, cantina, collaboratore):  # noqa: F811
    page, altro = nav.page, nuovo_collaboratore(db)
    suo, della_cantina = crea_biglietto(db, altro), crea_biglietto(db, cantina)
    mio = crea_biglietto(db, collaboratore, first_name="Mio")
    accedi(nav, collaboratore)
    nav.ammetti("404")
    page.goto(ELENCO)
    with nav.controllo(ELENCO, "elenco", "si vedono solo i propri biglietti", RUOLO):
        expect(page.locator("section.card h2")).to_have_text(["Mio Prova"])
    with nav.controllo(SCHEDA, "biglietto di un altro account", "scheda, anteprima, QR, PDF e modifica non si aprono", RUOLO):
        for slug in (suo, della_cantina):
            for coda in ("", "/preview", "/qr.png", "/stampa.pdf", "/colleague", "/social"):
                assert page.goto(f"{ELENCO}/{slug}{coda}").status == 404, coda
                expect(page.locator("body")).not_to_contain_text("Ada")
        page.goto(f"{ELENCO}/{mio}")
        gettone = page.locator("input[name=csrf_token]").first.input_value()
        esito = page.evaluate(
            """([u, gettone]) => { const f = new FormData(); f.append('csrf_token', gettone); f.append('revision', '0');
                 f.append('intent', 'draft'); f.append('first_name', 'Intruso'); f.append('last_name', 'X');
                 return fetch(u, {method: 'POST', body: f}).then(r => r.status); }""", [f"{ELENCO}/{suo}", gettone])
        assert esito == 404 and biglietto(db, suo)["draft"] == dati()


def prova_sessione_scaduta(nav, db, collaboratore):  # noqa: F811
    page, slug = nav.page, crea_biglietto(db, collaboratore)
    accedi(nav, collaboratore)
    page.goto(f"{ELENCO}/{slug}")
    page.locator("iframe.device").scroll_into_view_if_needed()
    expect(page.frame_locator("iframe.device").get_by_role("heading", level=1)).to_have_text("Ada Prova")
    scade(db, collaboratore)
    with nav.controllo(SCHEDA, BOZZA, "sessione scaduta: si torna al login e non cambia nulla", RUOLO):
        riempi(page, first_name="Bea")
        premi(page, BOZZA)
        expect(page).to_have_url(re.compile("/login"))
        assert biglietto(db, slug)["draft"] == dati()


def prova_codice_collaboratore(nav, collaboratore):  # noqa: F811
    page = nav.page
    accedi(nav, collaboratore)
    page.goto(ELENCO)
    with nav.controllo(ELENCO, CODICE, "si apre il riquadro con il codice, sempre lo stesso", RUOLO):
        page.locator("summary", has_text=CODICE).click()
        expect(page.locator("code")).to_be_visible()
        codice = page.locator("code").inner_text()
        assert re.fullmatch("[0-9a-f]{16}", codice)
        page.reload()
        expect(page.locator("code")).to_have_text(codice, use_inner_text=False)
