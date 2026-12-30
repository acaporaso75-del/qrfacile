"""Area tipografia: ricerca etichette, copia dei lotti sospesa, PDF con piu' QR e invio del singolo file."""
from __future__ import annotations

import io
import re

import pytest
from aiuti_collaboratore import affida, collega_persona
from aiuti_etichette import (  # noqa: F401 - prepara e amministratore sono fixture condivise
    ASSEGNA, CRUSCOTTO, ETICHETTA, EXPORT, NUOVO_LOTTO, PRIMO_VINO, RICERCA, SCHEDA, STUDI, Errori, amministratore, arrivo, assegna, collega,
    collegamento_a, crea_etichetta, entra, prepara, segui, testo_pagina,
)
from ambiente import BASE, VINO, crea_account
from passi_comuni2 import persona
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
        ("Nuovo lotto", "/app/new-wine", NUOVO_LOTTO), ("Ricerca etichette", "/app/labels/search", RICERCA),
        ("Torna alla dashboard", "/app/dashboard", PRIMO_VINO),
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
            with errori.voce(partenza), nav.controllo(pagina, "Esci", "sessione chiusa: la pagina torna a chiedere l'accesso"):
                entra(nav, cantina)
                page.goto(partenza)
                collegamento_a(page, "Esci", "/logout").click()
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
        expect(page.get_by_role("heading", name="Pannello di amministrazione")).to_be_visible()
    db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], amministratore["id"]))
    nav.ammetti("403")
    with nav.controllo("/app/labels/search", "Admin", "dalla ricerca si torna alla console", "admin"):
        page.goto("/app/labels/search")
        collegamento_a(page, "Admin", "/admin").click()
        expect(page.get_by_role("heading", name="Pannello di amministrazione")).to_be_visible()
    with nav.controllo("/app/labels/search", "Scegli la cantina attiva", "cantina diversa da quella attiva: spiegato, e si va a sceglierla", "admin"):
        page.goto(f"/app/labels/search?winery_id={altra['cantina_id']}")
        expect(testo_pagina(page)).to_contain_text("Cantina non attiva")
        collegamento_a(page, "Scegli la cantina attiva", "/admin").click()
        expect(page.get_by_role("heading", name="Pannello di amministrazione")).to_be_visible()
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


# ------------------------------------------------------------------ copia dei lotti (sospesa) e PDF con piu' QR


COPIA, SOSPESA = "/app/bulk/clone", "La copia dei lotti è sospesa"


def vecchio_modulo(page, etichetta, lotti):
    """Invia il modulo che c'era prima, come da una scheda del browser rimasta aperta."""
    with page.expect_navigation():
        page.evaluate("""([indirizzo, campi]) => {
            const modulo = document.createElement('form');
            modulo.method = 'post'; modulo.action = indirizzo;
            for (const [nome, valore] of Object.entries(campi)) {
              const campo = document.createElement('textarea');
              campo.name = nome; campo.value = valore; modulo.append(campo);
            }
            document.body.append(modulo); modulo.submit();
        }""", [COPIA, {"label_id": str(etichetta), "lots": lotti}])


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "collaboratore", "admin"])
def prova_copia_dei_lotti_sospesa(nav, db, cantina, prepara, ruolo):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    account = cantina if ruolo == "cantina" else persona(db, ruolo)
    if ruolo in ("studio", "collaboratore"):
        collega_persona(db, cantina, account, crea=True)
        affida(db, dati["l"], account)
    elif ruolo == "admin":
        db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], account["id"]))

    def etichette():
        return [r["id"] for r in db.execute("SELECT id FROM wine_labels WHERE winery_id=%s ORDER BY id", (cantina["cantina_id"],))]

    entra(nav, account)
    nav.ammetti("409")
    for lotti in ("L24-001\nL24-002", "  \n "):
        with nav.controllo(COPIA, "invio del vecchio modulo", "rifiutato con una spiegazione, senza creare nulla", ruolo):
            page.goto(f"{COPIA}?label_id={dati['l']}")
            vecchio_modulo(page, dati["l"], lotti)
            expect(testo_pagina(page)).to_contain_text(f"{SOSPESA}: non è stata creata nessuna etichetta.")
            assert etichette() == [dati["l"]]
    with nav.controllo(COPIA, "Ricerca etichette", "c'e' solo l'etichetta di partenza", ruolo):
        page.goto(COPIA)
        collegamento_a(page, "Ricerca etichette", "/app/labels/search").click()
        expect(page).to_have_url(re.compile("/app/labels/search$"))
        expect(page.get_by_role("link", name="Apri etichetta")).to_have_count(1)
    with nav.controllo(COPIA, "Nuovo lotto", "la pagina spiega la sospensione e il percorso indicato crea un lotto con un QR che apre la sua pagina", ruolo):
        page.goto(f"{COPIA}?label_id={dati['l']}")
        expect(page.get_by_role("heading", name=SOSPESA)).to_be_visible()
        expect(page.get_by_role("button", name="Clona")).to_have_count(0)
        page.wait_for_load_state()  # senza lo stile la larghezza non vale
        larga, visibile = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
        assert larga <= visibile, (larga, visibile)
        collegamento_a(page, "Nuovo lotto", f"/app/new-wine?winery_id={cantina['cantina_id']}").click()
        page.get_by_label("Codice lotto").fill("L24-001")
        page.get_by_role("button", name="Crea il lotto (usa 1 QR)").click()
        expect(page).to_have_url(re.compile(r"/app/wine/\d+/compliance#ingredienti$"))
        nuovo = db.execute("""SELECT i.slug, q.lot FROM qr_wines q JOIN qr_items i ON i.id=q.qr_item_id
                              WHERE q.winery_id=%s AND q.id<>%s""", (cantina["cantina_id"], dati["w"])).fetchall()
        assert [r["lot"] for r in nuovo] == ["L24-001"] and nuovo[0]["slug"] != dati["slug"]
        assert page.goto(f"/preview/{nuovo[0]['slug']}").status == 200
        expect(testo_pagina(page)).to_contain_text(VINO)


def prova_copia_di_un_altra_cantina(nav, db, cantina, prepara):  # noqa: F811
    dati, page, altra = prepara("bozza"), nav.page, altra_cantina(db)
    nav.ammetti("403")
    entra(nav, altra)
    with nav.controllo(COPIA, "etichetta di un'altra cantina", "pagina e invio sono rifiutati"):
        assert page.goto(f"{COPIA}?label_id={dati['l']}").status == 403
        expect(testo_pagina(page)).to_contain_text("Accesso non consentito")
        page.goto(COPIA)
        vecchio_modulo(page, dati["l"], "L99")
        expect(testo_pagina(page)).to_contain_text("Accesso non consentito")
        assert db.execute("SELECT count(*) AS n FROM wine_labels WHERE winery_id=%s", (cantina["cantina_id"],)).fetchone()["n"] == 1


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
