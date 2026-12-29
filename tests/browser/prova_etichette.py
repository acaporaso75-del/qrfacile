"""Area etichette: scheda, studio assegnato, storico, immagine e centro accessi."""
from __future__ import annotations

import io
import re

import pytest
from aiuti_etichette import (  # noqa: F401 - prepara e' una fixture condivisa
    ASSEGNA, DATI, ETICHETTA, FOTO, MENU, NUOVA_ETICHETTA, PRIMO_VINO, RICERCA, SCHEDA, STORICO, STUDI, Errori, arrivo, assegna,
    assegnato, collega, collegamento_a, entra, prepara, segui, testo_pagina,
)
from ambiente import VINO
from PIL import Image
from playwright.sync_api import expect
from prova_primo_qr import figura
from strumenti import stesso_aspetto

pytestmark = pytest.mark.area("etichette")
S, L = "/app/wine/{w}", "/app/label/{l}"
ACCESSI = "Chi lavora su ogni etichetta"


@pytest.fixture(autouse=True)
def tabella_storico(db):
    """La tabella dello storico non e' nelle migrazioni del repository: qui ha le colonne che l'app legge e scrive."""
    db.execute("""CREATE TABLE IF NOT EXISTS wine_label_history (
        id BIGSERIAL PRIMARY KEY, wine_label_id BIGINT NOT NULL REFERENCES wine_labels(id) ON DELETE CASCADE,
        actor_user_id BIGINT, action TEXT, snapshot JSONB, created_at BIGINT NOT NULL)""")


CASI = {
    "scheda": ("bozza", L, "/app/label/…", [
        ("← Vino", S, SCHEDA), ("Dashboard", "/app/dashboard", PRIMO_VINO), ("Ricerca", "/app/labels/search", RICERCA),
        ("Immagini", S + "/images", FOTO), ("Dati obbligatori", S + "/compliance", DATI), ("Storico", L + "/history", STORICO),
        ("Studio o collaboratore", L + "/acl", ASSEGNA), ("Assegna a studio o collaboratore", L + "/acl", ASSEGNA),
        ("Studi e collaboratori", "/app/winery/settings", STUDI),
    ]),
    "scheda-pubblicata": ("pubblicato", L, "/app/label/…", [("Apri pagina pubblica", "/e/{slug}", VINO)]),
    "scheda-assegnata": ("assegnata", L, "/app/label/…", [("Cambia studio o collaboratore", L + "/acl", ASSEGNA)]),
    "studio-senza-studi": ("bozza", L + "/acl", "/app/label/…/acl", [
        ("← Etichetta", L, ETICHETTA), ("Dashboard", "/app/dashboard", PRIMO_VINO),
        ("Gestisci studi e collaboratori", "/app/winery/settings", STUDI),
    ]),
    "studio-con-studi": ("assegnata", L + "/acl", "/app/label/…/acl", [("Torna etichetta", L, ETICHETTA)]),
    "dati": ("bozza", L + "/compliance", "/app/label/…/compliance", [
        ("← Etichetta", L, ETICHETTA), ("Ricerca avanzata", "/app/labels/search", RICERCA),
    ]),
    "storico": ("bozza", L + "/history", "/app/label/…/history", [
        ("← Etichetta", L, ETICHETTA), ("Ricerca avanzata", "/app/labels/search", RICERCA),
    ]),
    "immagine": ("bozza", L + "/image", "/app/label/…/image", [
        ("← Etichetta", L, ETICHETTA), ("Vino", S, SCHEDA), ("Ricerca avanzata", "/app/labels/search", RICERCA),
        ("Torna etichetta", L, ETICHETTA),
    ]),
    "accessi": ("bozza", S + "/access-center", "/app/wine/…/access-center", [
        ("1. Studi e collaboratori", "/app/winery/settings", STUDI), ("Torna al vino", S, SCHEDA),
        ("Invita prima uno studio", "/app/winery/settings#invite-studio", STUDI),
    ]),
    "logo": ("vuoto", "/app/winery/logo", "/app/winery/logo", [
        ("Dashboard", "/app/dashboard", PRIMO_VINO), ("Menu", "/app/start", MENU), ("Torna alla dashboard", "/app/dashboard", PRIMO_VINO),
        ("Vedi esempio pagina QR", "/demo/public-label", "DEMO"),
    ]),
    "impostazioni": ("bozza", "/app/winery/settings", "/app/winery/settings", [
        ("Dashboard", "/app/dashboard", PRIMO_VINO), ("Nuova etichetta", "/app/new-label", NUOVA_ETICHETTA),
        ("Ricerca", "/app/labels/search", RICERCA), ("Menu", "/app/start", MENU),
    ]),
}


@pytest.fixture
def stato(db, cantina, nuovo_studio, prepara):  # noqa: F811
    def fai(nome):
        dati = prepara("bozza" if nome == "assegnata" else nome)
        if nome == "assegnata":
            studio = nuovo_studio()
            collega(db, cantina, studio)
            assegna(db, dati["l"], studio)
        return dati
    return fai


@pytest.mark.parametrize("caso", list(CASI))
def prova_link_delle_etichette(nav, cantina, stato, caso):
    nome, partenza, pagina, voci = CASI[caso]
    dati, page = stato(nome), nav.page
    entra(nav, cantina)
    with Errori() as errori:
        for elemento, href, testo in voci:
            href = href.format(**dati)
            with errori.voce(elemento), nav.controllo(pagina, elemento, f"si apre {href} con «{testo}»"):
                page.goto(partenza.format(**dati))
                dove = "main" if page.locator("main").count() else "body"
                scheda = segui(page, collegamento_a(page, elemento, href, dove))
                expect(scheda).to_have_url(arrivo(href))
                expect(testo_pagina(scheda)).to_contain_text(testo, use_inner_text=True, ignore_case=True)
                if scheda is not page:
                    scheda.close()


def prova_uscita_dalle_pagine_etichetta(nav, db, cantina, stato):
    dati, page = stato("bozza"), nav.page
    with Errori() as errori:
        for pagina, partenza in (
            ("/app/label/…", L), ("/app/label/…/acl", L + "/acl"), ("/app/label/…/compliance", L + "/compliance"),
            ("/app/label/…/history", L + "/history"), ("/app/label/…/image", L + "/image"),
            ("/app/winery/logo", "/app/winery/logo"), ("/app/winery/settings", "/app/winery/settings"),
        ):
            with errori.voce(partenza), nav.controllo(pagina, "Logout", "sessione chiusa: la pagina torna a chiedere l'accesso"):
                entra(nav, cantina)
                page.goto(partenza.format(**dati))
                uscita = collegamento_a(page, "Logout", "/logout", "main" if page.locator("main").count() else "body")
                accanto = page.locator(".topbar a:not(.menuJump):visible").filter(has_not_text="Menu").last
                stesso_aspetto(uscita, accanto)
                uscita.click()
                expect(page).to_have_url(re.compile("/login$"))
                assert db.execute("SELECT count(*) AS n FROM sessions WHERE user_id=%s", (cantina["id"],)).fetchone()["n"] == 0
                page.goto(partenza.format(**dati))
                expect(page).to_have_url(re.compile("/login"))


def prova_assegnazione_dalla_pagina_dello_studio(nav, db, cantina, nuovo_studio, prepara):  # noqa: F811
    dati, studio, page = prepara("bozza"), nuovo_studio(), nav.page
    collega(db, cantina, studio)
    entra(nav, cantina)
    page.goto(f"/app/label/{dati['l']}/acl")
    with nav.controllo("/app/label/…/acl", "Assegna l’etichetta", "senza scegliere lo studio il browser ferma l'invio"):
        page.get_by_role("button", name="Assegna l’etichetta").click()
        assert page.get_by_label("Studio o collaboratore", exact=True).evaluate("e => e.validity.valueMissing")
        assert assegnato(db, dati["l"]) is None
    with nav.controllo("/app/label/…/acl", "Assegna l’etichetta", "studio assegnato con i permessi scritti nella pagina, mai la pubblicazione"):
        page.get_by_label("Studio o collaboratore", exact=True).select_option(str(studio["id"]))
        page.get_by_role("button", name="Assegna l’etichetta").click()
        expect(page).to_have_url(re.compile(f"/app/wine/{dati['w']}/access-center"))
        expect(page.locator(".accessWho")).to_contain_text(f"Assegnata a: {studio['nome']}")
        assert assegnato(db, dati["l"]) == (studio["id"], True, True)
        assert db.execute("SELECT can_publish FROM label_collaborators WHERE wine_label_id=%s AND active", (dati["l"],)).fetchone()["can_publish"] is False
    page.goto(f"/app/label/{dati['l']}/acl")
    with nav.controllo("/app/label/…/acl", "Gestisco io", "l'etichetta torna alla cantina e lo studio non la apre più"):
        page.get_by_role("button", name="Gestisco io").click()
        expect(page.locator(".accessWho")).to_contain_text("Gestione diretta della cantina")
        assert assegnato(db, dati["l"]) is None
        nav.ammetti("403")
        assert nav.altro_accesso(studio).goto(f"/app/label/{dati['l']}").status == 403


def prova_centro_accessi(nav, db, cantina, nuovo_studio, prepara):  # noqa: F811
    dati, primo, secondo, page = prepara("bozza"), nuovo_studio(), nuovo_studio(), nav.page
    collega(db, cantina, primo)
    collega(db, cantina, secondo)
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/access-center")
    with nav.controllo("/app/wine/…/access-center", "Assegna a studio o collaboratore", "«Può soltanto vedere»: assegnato senza modifica né export"):
        page.get_by_label("Assegna a studio o collaboratore", exact=True).select_option(str(primo["id"]))
        page.get_by_label("Permessi sull'etichetta").select_option("view")
        page.get_by_role("button", name="Assegna a studio o collaboratore").click()
        expect(page.locator(".accessWho")).to_contain_text(f"Assegnata a: {primo['nome']}")
        assert assegnato(db, dati["l"]) == (primo["id"], False, False)
    with nav.controllo("/app/wine/…/access-center", "Cambia studio o collaboratore", "l'altro studio prende il posto del primo"):
        page.get_by_label("Cambia studio o collaboratore", exact=True).select_option(str(secondo["id"]))
        page.get_by_role("button", name="Cambia studio o collaboratore").click()
        expect(page.locator(".accessWho")).to_contain_text(f"Assegnata a: {secondo['nome']}")
        assert assegnato(db, dati["l"]) == (secondo["id"], True, True)
    with nav.controllo("/app/wine/…/access-center", "Rimuovi assegnazione · Gestisco io", "chiede conferma e toglie l'assegnazione, non il collegamento"):
        nav.finestre.clear()
        page.get_by_role("button", name="Rimuovi assegnazione · Gestisco io").click()
        expect(page.locator(".accessWho")).to_contain_text("Gestione diretta della cantina")
        assert [f[0] for f in nav.finestre] == ["confirm"] and assegnato(db, dati["l"]) is None
        assert db.execute("SELECT count(*) AS n FROM studio_clients WHERE winery_id=%s", (cantina["cantina_id"],)).fetchone()["n"] == 2


def prova_ritorno_a_una_versione_precedente(nav, db, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    db.execute("UPDATE wine_labels SET title_override='Titolo nuovo', lot_override='L-NUOVO' WHERE id=%s", (dati["l"],))
    numero = db.execute(
        """INSERT INTO wine_label_history (wine_label_id, actor_user_id, action, snapshot, created_at)
           VALUES (%s,%s,'update','{"title_override": "Titolo storico", "lot_override": "L-STORICO", "public_enabled": false}',1) RETURNING id""",
        (dati["l"], cantina["id"])).fetchone()["id"]
    entra(nav, cantina)
    page.goto(f"/app/label/{dati['l']}/history")
    expect(testo_pagina(page)).to_contain_text(f"Versione #{numero}")
    expect(testo_pagina(page)).to_contain_text(cantina["email"])
    with nav.controllo("/app/label/…/history", "Ripristina", "titolo e lotto tornano quelli dello storico, con conferma"):
        page.get_by_role("button", name="Ripristina").click()
        expect(page.get_by_text("Versione ripristinata")).to_be_visible()
        riga = db.execute("SELECT title_override, lot_override, public_enabled FROM wine_labels WHERE id=%s", (dati["l"],)).fetchone()
        assert tuple(riga.values()) == ("Titolo storico", "L-STORICO", False)


def carica_immagine(page, nome, dati):
    page.get_by_label("Immagine dell'etichetta").set_input_files({"name": nome, "mimeType": "image/png", "buffer": dati})
    page.get_by_role("button", name="Carica", exact=True).click()


def prova_immagine_dell_etichetta(nav, db, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    entra(nav, cantina)
    page.goto(f"/app/label/{dati['l']}/image")
    with nav.controllo("/app/label/…/image", "Carica", "senza file il browser ferma l'invio"):
        page.get_by_role("button", name="Carica", exact=True).click()
        assert page.get_by_label("Immagine dell'etichetta").evaluate("e => e.validity.valueMissing")
    with nav.controllo("/app/label/…/image", "Carica", "un file che non è un'immagine viene rifiutato con un messaggio"):
        carica_immagine(page, "finta.png", b"questo non e' un file immagine " * 10)
        expect(page.get_by_role("alert")).to_contain_text("Formato immagine non valido")
        assert db.execute("SELECT label_img_thumb AS t FROM wine_labels WHERE id=%s", (dati["l"],)).fetchone()["t"] is None
    with nav.controllo("/app/label/…/image", "Carica", "tre versioni salvate e visibili"):
        carica_immagine(page, "etichetta.png", figura("PNG", "#7a1230"))
        expect(page.get_by_text("Caricato")).to_be_visible()
        expect(page.locator(".section img")).to_have_count(3)
        for immagine in page.locator(".section img").all():
            page.wait_for_function("e => e.complete && e.naturalWidth > 0", arg=immagine.element_handle())
    percorsi = db.execute("SELECT label_img_thumb, label_img_optimized, label_img_original FROM wine_labels WHERE id=%s", (dati["l"],)).fetchone()
    with Errori() as errori:
        for colonna, percorso in percorsi.items():
            with errori.voce(colonna), nav.controllo("/app/label/…/image", "Apri file", f"{colonna}: si apre l'immagine valida"):
                scheda = segui(page, collegamento_a(page, "Apri file", f"/uploads/{percorso}", "body"))
                risposta = nav.contesto.request.get(scheda.url)
                with Image.open(io.BytesIO(risposta.body())) as immagine:
                    immagine.load()
                    assert abs(immagine.width / immagine.height - 0.75) < 0.01
                scheda.close()


def prova_lo_studio_non_gestisce_l_etichetta(nav, db, cantina, nuovo_studio, prepara):  # noqa: F811
    dati, studio, page = prepara("bozza"), nuovo_studio(), nav.page
    collega(db, cantina, studio)
    assegna(db, dati["l"], studio)
    entra(nav, studio)
    with nav.controllo("/app/label/…/acl", "permesso mancante", "lo studio non ha i pulsanti e il server rifiuta", "studio"):
        page.goto(f"/app/label/{dati['l']}/acl")
        expect(testo_pagina(page)).to_contain_text("Il tuo accesso")
        expect(page.locator("main button")).to_have_text(["Logout"])  # solo l'uscita, nessun pulsante di gestione
        nav.ammetti("403")
        for azione in ("assign", "clear"):
            stato_risposta = page.evaluate(
                "u => fetch(u, {method: 'POST', body: new URLSearchParams({studio_user_id: '1'})}).then(r => r.status)", f"/app/label/{dati['l']}/acl/{azione}")
            assert stato_risposta == 403, azione
        assert assegnato(db, dati["l"])[0] == studio["id"]
    with nav.controllo("/app/label/…", "Immagini", "lo studio apre le foto del vino assegnato", "studio"):
        page.goto(f"/app/label/{dati['l']}")
        collegamento_a(page, "Immagini", f"/app/wine/{dati['w']}/images").click()
        expect(testo_pagina(page)).to_contain_text(FOTO)


def prova_logo_della_cantina(nav, db, app, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/winery/logo")

    def carica_logo(nome, contenuto):
        page.get_by_label("File logo").set_input_files({"name": nome, "mimeType": "image/png", "buffer": contenuto})
        page.get_by_role("button", name="Salva logo").click()

    with nav.controllo("/app/winery/logo", "Salva logo", "un file finto viene rifiutato"):
        carica_logo("finto.png", b"non e' un'immagine " * 20)
        expect(page.get_by_role("alert")).to_contain_text("Logo non valido")
        assert db.execute("SELECT logo_path FROM wineries WHERE id=%s", (cantina["cantina_id"],)).fetchone()["logo_path"] is None
    with nav.controllo("/app/winery/logo", "Salva logo", "logo salvato, file valido e anteprima visibile"):
        carica_logo("logo.png", figura("PNG", "#1f4d3a"))
        expect(page.get_by_text("Logo cantina aggiornato")).to_be_visible()
        anteprima = page.get_by_alt_text("Logo cantina")
        page.wait_for_function("e => e.complete && e.naturalWidth > 0", arg=anteprima.element_handle())
        percorso = db.execute("SELECT logo_path FROM wineries WHERE id=%s", (cantina["cantina_id"],)).fetchone()["logo_path"]
        with Image.open(app / percorso.removeprefix("/uploads/")) as salvato:
            assert salvato.format == "PNG"


def prova_invito_in_attesa_si_vede(nav, db, cantina, nuovo_studio, prepara):  # noqa: F811
    """Dopo l'invito per una sola etichetta le pagine non dicono piu' «Gestisco io»."""
    dati, studio, page = prepara("bozza"), nuovo_studio(), nav.page
    entra(nav, cantina)
    page.goto("/app/invitations")
    page.get_by_label("Email del destinatario").fill(studio["email"])
    page.get_by_label("Tipo di invito").select_option("label")
    page.get_by_label("Numero dell'etichetta, solo per una singola etichetta").fill(str(dati["l"]))
    page.get_by_role("button", name="Crea invito").click()
    expect(page.get_by_label("Link di invito")).to_be_visible()
    with Errori() as errori:
        with errori.voce("etichetta"), nav.controllo("/app/label/…", "Inviti, studi e collaboratori", "la pagina dice che l'invito è in attesa e porta agli studi"):
            page.goto(f"/app/label/{dati['l']}")
            expect(page.get_by_text("Invito in attesa")).to_be_visible()
            collegamento_a(page, "Inviti, studi e collaboratori", "/app/winery/settings").click()
            expect(testo_pagina(page)).to_contain_text(STUDI)
        with errori.voce("cruscotto"), nav.controllo("/app/dashboard", "Cerca", "il filtro «Invito in attesa» trova il vino"):
            page.goto("/app/dashboard?view=full")
            expect(page.locator(".dashboardManagementText")).to_contain_text("Invito in attesa")
            page.get_by_label("Chi lavora").select_option("pending")
            page.get_by_role("button", name="Cerca", exact=True).click()
            expect(page).to_have_url(re.compile("work=pending"))
            expect(page.locator(f"#wine-{dati['w']}")).to_have_count(1)
        with errori.voce("ricerca"), nav.controllo("/app/labels/search", "Cerca", "il filtro «Invito in attesa» trova l'etichetta"):
            page.goto("/app/labels/search")
            page.get_by_label("Chi lavora").select_option("pending")
            page.get_by_role("button", name="Cerca", exact=True).click()
            expect(page).to_have_url(re.compile("work=pending"))
            expect(page.locator(".labelManagement-pending")).to_contain_text("Invito in attesa")
        with errori.voce("scaduto"), nav.controllo("/app/label/…", "Assegna a studio o collaboratore", "un invito scaduto non è più in attesa"):
            db.execute("UPDATE invites SET expires_at=now()-interval '1 day' WHERE label_id=%s", (dati["l"],))
            page.goto(f"/app/label/{dati['l']}")
            collegamento_a(page, "Assegna a studio o collaboratore", f"/app/label/{dati['l']}/acl").click()
            expect(testo_pagina(page)).to_contain_text(ASSEGNA)
