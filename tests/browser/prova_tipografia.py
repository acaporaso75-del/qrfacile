"""Area tipografia: ricerca etichette, copia dei lotti, PDF con piu' QR e invio del singolo file."""
from __future__ import annotations

import io
import re

import pytest
from aiuti_etichette import (  # noqa: F401 - prepara e amministratore sono fixture condivise
    ASSEGNA, CRUSCOTTO, ETICHETTA, EXPORT, PRIMO_VINO, RICERCA, SCHEDA, STUDI, Errori, amministratore, arrivo, assegna, collega,
    collegamento_a, crea_etichetta, entra, prepara, segui, testo_pagina,
)
from ambiente import BASE, VINO, crea_account
from playwright.sync_api import expect
from strumenti import leggi_pdf, leggi_qr, leggi_svg, scarica

pytestmark = pytest.mark.area("tipografia")
S, L = "/app/wine/{w}", "/app/label/{l}"

CASI = {
    "ricerca": ("/app/labels/search", "/app/labels/search", [
        ("Dashboard", "/app/dashboard", PRIMO_VINO), ("Studi", "/app/winery/settings", STUDI),
        ("Apri vino", S, SCHEDA), ("Apri etichetta", L, ETICHETTA), ("Cambia gestione", L + "/acl", ASSEGNA),
    ]),
    "copia": ("/app/bulk/clone", "/app/bulk/clone", [
        ("Ricerca", "/app/labels/search", RICERCA), ("Dashboard", "/app/dashboard", PRIMO_VINO),
    ]),
    "export": (S + "/export", "/app/wine/…/export", [
        ("Torna al lotto", S, SCHEDA), ("Dashboard", "/app/dashboard", PRIMO_VINO),
    ]),
}


@pytest.mark.parametrize("caso", list(CASI))
def prova_link_della_tipografia(nav, cantina, prepara, caso):  # noqa: F811
    partenza, pagina, voci = CASI[caso]
    dati, page = prepara("bozza"), nav.page
    entra(nav, cantina)
    with Errori() as errori:
        for elemento, href, testo in voci:
            href = href.format(**dati)
            with errori.voce(elemento), nav.controllo(pagina, elemento, f"si apre {href} con «{testo}»"):
                page.goto(partenza.format(**dati))
                collegamento_a(page, elemento, href, "main" if page.locator("main").count() else "body").click()
                expect(page).to_have_url(arrivo(href))
                expect(testo_pagina(page)).to_contain_text(testo, use_inner_text=True, ignore_case=True)


def prova_uscita_dalle_pagine_di_export(nav, db, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    with Errori() as errori:
        for pagina, partenza in (("/app/labels/search", "/app/labels/search"), ("/app/wine/…/export", f"/app/wine/{dati['w']}/export")):
            with errori.voce(partenza), nav.controllo(pagina, "Logout", "sessione chiusa: la pagina torna a chiedere l'accesso"):
                entra(nav, cantina)
                page.goto(partenza)
                collegamento_a(page, "Logout", "/logout").click()
                expect(page).to_have_url(re.compile("/login$"))
                assert db.execute("SELECT count(*) AS n FROM sessions WHERE user_id=%s", (cantina["id"],)).fetchone()["n"] == 0
                page.goto(partenza)
                expect(page).to_have_url(re.compile("/login"))


def prova_salto_al_modulo_di_invio(nav, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/export")
    with nav.controllo("/app/wine/…/export", "Invialo per email alla tipografia", "scorre fino al modulo di invio"):
        collegamento_a(page, "Invialo per email alla tipografia", "#invio-tipografia").click()
        expect(page).to_have_url(re.compile("#invio-tipografia$"))
        expect(page.get_by_label("Email destinatario")).to_be_in_viewport()
        expect(testo_pagina(page)).to_contain_text(EXPORT)


# ------------------------------------------------------------------ ricerca


def prova_cerca_le_etichette(nav, db, cantina, nuovo_studio, prepara):  # noqa: F811
    dati, studio, page = prepara("bozza"), nuovo_studio(), nav.page
    seconda = crea_etichetta(db, cantina, dati["w"], "back")
    db.execute("UPDATE wine_labels SET title_override='Retro per Berlino', public_enabled=TRUE WHERE id=%s", (seconda,))
    collega(db, cantina, studio)
    assegna(db, seconda, studio)
    entra(nav, cantina)
    page.goto("/app/labels/search")
    prima = dati["l"]
    with Errori() as errori:
        for testo, stato, lavoro, attese in (
            ("falanghina", "all", "all", {prima, seconda}), ("berlino", "all", "all", {seconda}), ("L01", "draft", "all", {prima}),
            ("", "active", "all", {seconda}), ("", "all", "assigned", {seconda}), ("", "all", "self", {prima}), ("inesistente", "all", "all", set()),
        ):
            with errori.voce(f"{testo} {stato} {lavoro}"), nav.controllo("/app/labels/search", "Cerca", f"«{testo or 'tutto'}», stato {stato}, chi lavora {lavoro}: solo le etichette giuste"):
                page.get_by_label("Cerca", exact=True).fill(testo)
                page.get_by_label("Stato", exact=True).select_option(stato)
                page.get_by_label("Chi lavora").select_option(lavoro)
                page.get_by_role("button", name="Cerca", exact=True).click()
                expect(page).to_have_url(re.compile(f"q={testo}&.*f={stato}&work={lavoro}"))
                trovate = {int(a.get_attribute("href").rsplit("/", 1)[1]) for a in page.get_by_role("link", name="Apri etichetta").all()}
                assert trovate == attese
                expect(page.get_by_text("Nessun risultato")).to_have_count(0 if attese else 1)


def altra_cantina(db):
    proprietario = crea_account(db, "winery")
    nome = f"Cantina Altra {proprietario['codice']}"
    numero = db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,1) RETURNING id", (proprietario["id"], nome)).fetchone()["id"]
    return {**proprietario, "cantina_id": numero, "nome": nome}


def prova_ricerca_admin(nav, db, cantina, amministratore):  # noqa: F811
    page, altra = nav.page, altra_cantina(db)
    entra(nav, amministratore)
    with nav.controllo("/app/labels/search", "Apri Admin", "senza cantina scelta si va dove sceglierla", "admin"):
        page.goto("/app/labels/search")
        collegamento_a(page, "Apri Admin", "/admin").click()
        expect(page.get_by_role("heading", name="Admin Console")).to_be_visible()
    db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], amministratore["id"]))
    nav.ammetti("403")
    with nav.controllo("/app/labels/search", "Admin", "dalla ricerca si torna alla console", "admin"):
        page.goto("/app/labels/search")
        collegamento_a(page, "Admin", "/admin").click()
        expect(page.get_by_role("heading", name="Admin Console")).to_be_visible()
    with nav.controllo("/app/labels/search", "Scegli la cantina attiva", "cantina diversa da quella attiva: spiegato, e si va a sceglierla", "admin"):
        page.goto(f"/app/labels/search?winery_id={altra['cantina_id']}")
        expect(testo_pagina(page)).to_contain_text("Cantina non attiva")
        collegamento_a(page, "Scegli la cantina attiva", "/admin").click()
        expect(page.get_by_role("heading", name="Admin Console")).to_be_visible()
    with nav.controllo("/app/labels/search", "Torna all'elenco etichette", "si torna alla cantina attiva", "admin"):
        page.goto(f"/app/labels/search?winery_id={altra['cantina_id']}")
        collegamento_a(page, "Torna all'elenco etichette", "/app/labels/search").click()
        expect(testo_pagina(page)).to_contain_text("Stai lavorando nel contesto della cantina attiva.")


def prova_ricerca_dello_studio(nav, db, cantina, nuovo_studio, prepara):  # noqa: F811
    dati, studio, altra, page = prepara("bozza"), nuovo_studio(), altra_cantina(db), nav.page
    collega(db, cantina, studio)
    assegna(db, dati["l"], studio)
    collega(db, altra, studio)
    db.execute("UPDATE studio_clients SET can_view=FALSE WHERE winery_id=%s", (altra["cantina_id"],))
    entra(nav, studio)
    with nav.controllo("/app/labels/search", "Studio", "si apre l'area dello studio", "studio"):
        page.goto("/app/labels/search")
        collegamento_a(page, "Studio", "/studio").click()
        expect(testo_pagina(page)).to_contain_text("Area Studio")
    nav.ammetti("403")
    with nav.controllo("/app/labels/search", "Apri", "accesso tolto a una cantina: si sceglie un'altra e si vedono le sue etichette", "studio"):
        page.goto(f"/app/labels/search?winery_id={altra['cantina_id']}")
        expect(testo_pagina(page)).to_contain_text("Il tuo account non ha più un accesso attivo a questa cantina")
        expect(testo_pagina(page)).not_to_contain_text(altra["nome"])
        page.get_by_label("Scegli un'altra cantina").select_option(label=cantina["nome"])
        page.get_by_role("button", name="Apri", exact=True).click()
        expect(page).to_have_url(re.compile(f"winery_id={cantina['cantina_id']}$"))
        expect(page.get_by_role("link", name="Apri etichetta")).to_have_count(1)


# ------------------------------------------------------------------ copia dei lotti e PDF con piu' QR


def prova_copia_dei_lotti(nav, db, cantina, prepara):  # noqa: F811
    dati, page, altra = prepara("bozza"), nav.page, altra_cantina(db)

    def lotti():
        return [r["l"] for r in db.execute("SELECT lot_override AS l FROM wine_labels WHERE winery_id=%s AND id<>%s ORDER BY id", (cantina["cantina_id"], dati["l"]))]

    def clona(testo):
        page.goto(f"/app/bulk/clone?label_id={dati['l']}")
        page.get_by_label("Lista lotti (uno per riga)").fill(testo)
        page.get_by_role("button", name="Clona", exact=True).click()

    entra(nav, cantina)
    with nav.controllo("/app/bulk/clone", "Clona", "senza lotti lo dice e non crea nulla"):
        nav.ammetti("400")
        clona("  \n ")
        expect(testo_pagina(page)).to_contain_text("Inserisci almeno un lotto")
        assert lotti() == []
    with nav.controllo("/app/bulk/clone", "Clona", "un'etichetta per ogni riga, ciascuna con il suo lotto e un QR nuovo"):
        clona("L24-001\n\n L24-002 ")
        expect(testo_pagina(page)).to_contain_text("Clonate: 2")
        assert lotti() == ["L24-001", "L24-002"]
        codici = db.execute("SELECT count(DISTINCT i.slug) AS n FROM wine_labels w JOIN qr_items i ON i.id=w.qr_item_id WHERE w.wine_id=%s", (dati["w"],)).fetchone()["n"]
        assert codici == 3
    with nav.controllo("/app/bulk/clone", "Torna alla ricerca", "si vedono la prima etichetta e le due copie"):
        collegamento_a(page, "Torna alla ricerca", "/app/labels/search", "body").click()
        expect(page).to_have_url(re.compile("/app/labels/search$"))
        expect(page.get_by_role("link", name="Apri etichetta")).to_have_count(3)
    with nav.controllo("/app/bulk/clone", "etichetta di un'altra cantina", "la copia è rifiutata"):
        nav.ammetti("403")
        nav.contesto.clear_cookies()
        entra(nav, altra)
        page.goto("/app/bulk/clone")
        page.get_by_label("ID etichetta sorgente").fill(str(dati["l"]))
        page.get_by_label("Lista lotti (uno per riga)").fill("L99")
        page.get_by_role("button", name="Clona", exact=True).click()
        expect(testo_pagina(page)).to_contain_text("Accesso non consentito")
        assert len(lotti()) == 2


def prova_pdf_con_piu_qr(nav, db, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    senza_pagina = db.execute(
        """INSERT INTO qr_items (owner_user_id, winery_id, qr_type, status, slug, created_at, updated_at)
           VALUES (%s,%s,'cantina','bozza',%s,1,1) RETURNING id""", (cantina["id"], cantina["cantina_id"], f"ALTRO{cantina['id']}")).fetchone()["id"]
    db.execute("UPDATE wine_labels SET qr_item_id=%s WHERE id=%s", (senza_pagina, crea_etichetta(db, cantina, dati["w"], "back")))
    entra(nav, cantina)
    with nav.controllo("/app/labels/printpack.pdf", "Scarica il PDF", "avvisa dell'etichetta esclusa e il PDF contiene solo il QR che apre una pagina"):
        page.goto("/app/labels/printpack.pdf")
        expect(testo_pagina(page)).to_contain_text("Etichette con un QR che non apre nessuna pagina: 1")
        expect(testo_pagina(page)).to_contain_text("QR nel PDF: 1")
        nome, contenuto = scarica(page, page.get_by_role("link", name="Scarica il PDF"))
        assert nome == "qrfacile_printpack.pdf"
        assert leggi_pdf(contenuto) == f"{BASE}/e/{dati['slug']}"
    with nav.controllo("/app/labels/printpack.pdf", "Torna alle etichette", "si torna alla ricerca"):
        page.goto("/app/labels/printpack.pdf")
        collegamento_a(page, "Torna alle etichette", "/app/labels/search").click()
        expect(testo_pagina(page)).to_contain_text(RICERCA)


# ------------------------------------------------------------------ invio di un solo file


@pytest.mark.parametrize("formato", ["png", "jpg", "svg"])
def prova_invio_di_un_file(nav, db, posta, cantina, prepara, formato):  # noqa: F811
    from PIL import Image

    dati, page, email = prepara("bozza"), nav.page, f"stampa-{formato}-{cantina['codice']}@example.test"
    entra(nav, cantina)
    page.goto(f"/app/print/send?slug={dati['slug']}&back=/app/labels/search")
    destinatario = page.get_by_label("Email tipografia")
    for sbagliato in ("", "senza-chiocciola"):
        with nav.controllo("/app/print/send", "Invia", f"destinatario «{sbagliato}»: il browser ferma l'invio"):
            destinatario.fill(sbagliato)
            page.get_by_role("button", name="Invia", exact=True).click()
            assert not destinatario.evaluate("e => e.validity.valid")
            expect(page).to_have_url(re.compile("/app/print/send"))
    with nav.controllo("/app/print/send", "Invia", f"un solo messaggio con il file {formato} e il QR giusto, con la conferma a schermo"):
        destinatario.fill(email)
        page.get_by_label("Formato").select_option(formato)
        page.get_by_label("Note (opzionale)").fill("Carta avorio, 500 pezzi")
        page.get_by_role("button", name="Invia", exact=True).click()
        expect(page.get_by_role("status")).to_contain_text("Email inviata alla tipografia")
        expect(page.get_by_role("button", name="Invia", exact=True)).to_have_count(0)
        arrivati = posta.attendi(email)
        assert len(arrivati) == 1 and "Carta avorio, 500 pezzi" in arrivati[0].get_body().get_content()
        allegati = list(arrivati[0].iter_attachments())
        assert len(allegati) == 1 and allegati[0].get_filename().endswith(f".{formato}")
        contenuto = allegati[0].get_content()
        letto = leggi_svg(nav, contenuto) if formato == "svg" else leggi_qr(Image.open(io.BytesIO(contenuto)))
        assert letto == f"{BASE}/e/{dati['slug']}"
        assert db.execute("SELECT 1 FROM audit_log WHERE action='print_send_email' AND entity_id=%s", (dati["l"],)).fetchone()
    with nav.controllo("/app/print/send", "Torna indietro", "dopo la conferma si torna alla ricerca"):
        collegamento_a(page, "Torna indietro", "/app/labels/search").click()
        expect(page).to_have_url(re.compile("/app/labels/search$"))
        expect(testo_pagina(page)).to_contain_text(RICERCA)
    with nav.controllo("/app/print/send", "Invia", "casella inesistente: lo dice"):
        nav.ammetti("404")
        page.goto(f"/app/print/send?slug={dati['slug']}")
        page.get_by_label("Email tipografia").fill(f"rifiutato-{cantina['codice']}@example.test")
        page.get_by_role("button", name="Invia", exact=True).click()
        expect(testo_pagina(page)).to_contain_text("Destinatario non trovato")


def prova_ricerca_di_un_vino_pubblicato(nav, cantina, prepara):  # noqa: F811
    dati, page = prepara("pubblicato"), nav.page
    entra(nav, cantina)
    with nav.controllo("/app/labels/search", "Apri etichetta", "si apre l'etichetta attiva del vino cercato"):
        page.goto("/app/labels/search?f=active")
        segui(page, collegamento_a(page, "Apri etichetta", f"/app/label/{dati['l']}"))
        expect(testo_pagina(page)).to_contain_text(f"Etichetta #{dati['l']}")
        expect(testo_pagina(page)).to_contain_text(VINO)
        page.goto("/app/dashboard")
        expect(testo_pagina(page)).to_contain_text(CRUSCOTTO)
