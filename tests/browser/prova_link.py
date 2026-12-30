"""Area QR Link: registrazione azienda, creazione, pubblicazione, scansione, statistiche."""
from __future__ import annotations

import re
import secrets

import psycopg
import pytest
from ambiente import BASE, SITO_FINTO, crea_account
from biglietti_comuni import doppio_invio
from playwright.sync_api import expect
from strumenti import leggi_file, scarica

pytestmark = pytest.mark.area("link")


@pytest.fixture(scope="session", autouse=True)
def modulo_link(dsn):
    """Il modulo e' spento per default: qui si accende come farebbe l'amministratore."""
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute("UPDATE module_switches SET enabled=TRUE WHERE key='link'")


@pytest.fixture
def azienda(db):
    account = crea_account(db, "business")
    db.execute("UPDATE users SET display_name=%s WHERE id=%s", (f"Bar Prova {account['codice']}", account["id"]))
    return account


def accetta(page):
    page.goto("/app/link")
    page.locator("#link-accept").check()
    page.get_by_role("button", name="Accetto e continuo").click()
    expect(page.get_by_text("Condizioni accettate")).to_be_visible()


def crea_qr(page, destinazione):
    page.goto("/app/link/new")
    page.get_by_label("Nome del QR (lo vedi solo tu)").fill("Listino del bar")
    page.locator("#kind-link").check()
    page.get_by_role("button", name="Crea il QR").click()
    expect(page).to_have_url(re.compile(r"/app/link/\d+$"))
    salva_destinazione(page, destinazione)
    expect(page.get_by_text("Contenuto salvato")).to_be_visible()
    return int(re.search(r"/app/link/(\d+)", page.url).group(1))


def salva_destinazione(page, destinazione):
    page.get_by_label("Indirizzo a cui porta il QR").fill(destinazione)
    page.get_by_role("button", name="Usa Link e salva").click()


def qr(db, numero):
    return db.execute("SELECT * FROM qr_items WHERE id=%s", (numero,)).fetchone()


def pubblica_link(page):
    page.get_by_role("button", name="Pubblica", exact=True).click()
    expect(page.get_by_text("QR pubblicato")).to_be_visible()


def entra_nel_modulo(nav, azienda):
    nav.entra(azienda["email"], azienda["parola"])
    nav.page.wait_for_url(re.compile("/app/"))
    accetta(nav.page)


def prova_registrazione_azienda(nav, db, posta):
    page, codice, parola = nav.page, secrets.token_hex(5), secrets.token_urlsafe(16)
    email = f"bar-{codice}@example.test"
    with nav.controllo("/register-business", "Crea account", "account azienda, accettazioni ed email di verifica", "visitatore"):
        page.goto("/register-business")
        page.get_by_label("Nome dell'attività o tuo nome").fill(f"Bar {codice}")
        page.get_by_label("Email", exact=True).fill(email)
        page.get_by_label("Password", exact=True).fill(parola)
        page.get_by_label("Conferma password", exact=True).fill(parola)
        page.locator("#rb-terms").check()
        page.locator("#rb-privacy").check()
        page.get_by_role("button", name="Crea account").click()
        expect(page).to_have_url(re.compile("/login\\?created=1"))
        riga = db.execute("SELECT * FROM users WHERE email=%s", (email,)).fetchone()
        assert riga["role"] == "business" and riga["display_name"] == f"Bar {codice}"
        assert db.execute("SELECT count(*) AS n FROM legal_acceptances WHERE user_id=%s", (riga["id"],)).fetchone()["n"] == 2
    with nav.controllo("/app/link", "Accetto e continuo", "dopo la verifica si entra e si accettano le condizioni", "business"):
        page.goto(re.search(r"https?://\S+", posta.attendi(email)[0].get_content()).group(0))
        expect(page.get_by_text("Email verificata", exact=True)).to_be_visible()
        nav.entra(email, parola)
        page.wait_for_url(re.compile("/app/"))
        accetta(page)
        expect(page.get_by_text("Il tuo primo QR in 3 passi")).to_be_visible()


def prova_nuovo_qr_doppio_clic(nav, db, azienda):
    page = nav.page
    entra_nel_modulo(nav, azienda)
    page.goto("/app/link/new")
    page.get_by_label("Nome del QR (lo vedi solo tu)").fill("Una sola volta")
    with nav.controllo("/app/link/new", "Crea il QR", "doppio clic con la rete lenta: un solo QR", "business"):
        doppio_invio(page, page.get_by_role("button", name="Crea il QR", exact=True), "/app/link/new")
        expect(page).to_have_url(re.compile(r"/app/link/\d+$"))
        assert db.execute("SELECT count(*) AS n FROM qr_items WHERE owner_user_id=%s", (azienda["id"],)).fetchone()["n"] == 1


def prova_crea_pubblica_e_scansiona(nav, db, azienda):
    page = nav.page
    entra_nel_modulo(nav, azienda)
    with nav.controllo("/app/link/new", "Crea il QR", "QR in bozza con la destinazione salvata", "business"):
        numero = crea_qr(page, f"{SITO_FINTO}/estate")
        riga = qr(db, numero)
        assert riga["status"] == "bozza" and riga["module"] == "link"
        assert riga["payload"]["content"]["link"]["url"] == f"{SITO_FINTO}/estate"
    pubblico = f"{BASE}/d/{riga['slug']}"
    telefono = nav.nuovo_contesto().new_page()
    with nav.controllo("/d/…", "scansione prima della pubblicazione", "QR non attivo", "visitatore"):
        nav.ammetti("404")
        assert telefono.goto(pubblico).status == 404
        expect(telefono.get_by_role("heading", name="QR non attivo")).to_be_visible()
    with nav.controllo("/app/link/…", "Usa Link e salva", "indirizzo non valido: errore e destinazione invariata", "business"):
        salva_destinazione(page, "javascript:alert(1)")
        expect(page.get_by_role("alert")).to_contain_text("Inserisci un indirizzo web valido")
        assert qr(db, numero)["payload"]["content"]["link"]["url"] == f"{SITO_FINTO}/estate"
    with nav.controllo("/app/link/…", "Pubblica", "QR attivo", "business"):
        pubblica_link(page)
        assert qr(db, numero)["status"] == "attiva"
    with nav.controllo("/app/link/…", "Scarica PNG", "file valido con il QR giusto", "business"):
        assert leggi_file(nav, *scarica(page, page.get_by_role("link", name="Scarica PNG"))) == pubblico
    with nav.controllo("/app/link/…", "Scarica SVG", "file valido con il QR giusto", "business"):
        assert leggi_file(nav, *scarica(page, page.get_by_role("link", name="Scarica SVG"))) == pubblico
    with nav.controllo("/app/link/…", "Scarica PDF", "file valido con il QR giusto", "business"):
        letto = leggi_file(nav, *scarica(page, page.get_by_role("link", name="Scarica PDF")))
        assert letto == pubblico
    with nav.controllo("/d/…", "QR letto dal decoder", "si apre la destinazione scelta", "visitatore"):
        telefono.goto(letto)
        expect(telefono.get_by_role("heading", level=1)).to_have_text("Listino /estate")
    with nav.controllo("/app/link/…", "Usa Link e salva", "dopo la stampa lo stesso QR apre il nuovo indirizzo", "business"):
        salva_destinazione(page, f"{SITO_FINTO}/inverno")
        expect(page.get_by_text("Contenuto salvato")).to_be_visible()
        telefono.goto(letto)
        expect(telefono.get_by_role("heading", level=1)).to_have_text("Listino /inverno")
    with nav.controllo("/app/link/…", "Metti in bozza", "il QR non apre più nulla", "business"):
        page.get_by_role("button", name="Metti in bozza").click()
        expect(page.get_by_text("QR messo in bozza")).to_be_visible()
        assert telefono.goto(letto).status == 404


@pytest.mark.parametrize("livello", ["counts", "detailed"])
def prova_statistiche_dopo_la_prima_scansione(nav, db, azienda, livello):
    page = nav.page
    entra_nel_modulo(nav, azienda)
    numero = crea_qr(page, f"{SITO_FINTO}/estate")
    pubblica_link(page)
    with nav.controllo("/app/link/…", "Salva scelta statistiche", f"{livello}: scelta salvata, zero scansioni", "business"):
        page.locator(f"#stats-{livello}").check()
        page.get_by_role("button", name="Salva scelta statistiche").click()
        expect(page.get_by_text("Scelta statistiche salvata")).to_be_visible()
        assert qr(db, numero)["stats_level"] == livello
        expect(page.get_by_text("0 scansioni negli ultimi 30 giorni.")).to_be_visible()
    with nav.controllo("/d/…", "prima scansione", "una riga aggregata nel database", "visitatore"):
        telefono = nav.nuovo_contesto().new_page()
        telefono.goto(f"/d/{qr(db, numero)['slug']}")
        expect(telefono.get_by_role("heading", level=1)).to_have_text("Listino /estate")
        righe = db.execute("SELECT * FROM qr_scan_daily WHERE qr_item_id=%s", (numero,)).fetchall()
        assert [r["scans"] for r in righe] == [1]
        assert (righe[0]["lang"], righe[0]["device"]) == (("it", "computer") if livello == "detailed" else ("", ""))
    with nav.controllo("/app/link", "elenco dei QR", "mostra 1 scansione", "business"):
        page.goto("/app/link")
        expect(page.get_by_text("1 scansioni negli ultimi 30 giorni")).to_be_visible()
    with nav.controllo("/app/link/…", "apertura del QR dopo la prima scansione", "la pagina si apre e mostra 1 scansione", "business"):
        risposta = page.goto(f"/app/link/{numero}")
        assert risposta.status == 200, f"risposta {risposta.status}"
        expect(page.get_by_text("1 scansioni negli ultimi 30 giorni.")).to_be_visible()
