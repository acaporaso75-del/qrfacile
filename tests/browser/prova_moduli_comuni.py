"""Menù, Quiz, Eventi e Magazzino: percorso comune dalla prima bozza al QR letto dal telefono."""
from __future__ import annotations

import re
import time

import pytest
from ambiente import BASE, crea_account
from biglietti_comuni import doppio_invio
from playwright.sync_api import expect
from strumenti import leggi_file, scarica
from strumenti_moduli import accendi, compila, larghezza_in_piu, riga, righe

pytestmark = pytest.mark.area("moduli_comuni")

MODULI = {
    "menu": {
        "elenco": "I miei menù", "vuoto": "Non hai ancora menù.", "crea": "Crea un menù", "bozza": "Bozza del menù",
        "anteprima": "Anteprima del menù", "indietro": "Torna ai menù", "pubblica": "Pubblica il menù",
        "pubblicato": "Menù pubblicato", "apri": "Apri il menù", "aggiornato": "Menù aggiornato.",
        "pdf": "Scarica PDF per la stampa", "png": "Scarica QR PNG", "svg": "Scarica QR SVG",
        "titolo": "menu_title", "senza_titolo": "Indica il titolo del menù.",
        "campi": {"menu_s1_title": "Primi", "menu_s1_d1_name": "Tagliatelle al ragù"}, "testo": "Tagliatelle al ragù", "prefisso": "/r/",
    },
    "quiz": {
        "elenco": "I miei quiz", "vuoto": "Non hai ancora quiz.", "crea": "Crea un quiz", "bozza": "Bozza del quiz",
        "anteprima": "Prova il quiz", "indietro": "Torna ai quiz", "pubblica": "Pubblica il quiz",
        "pubblicato": "Quiz pubblicato", "apri": "Apri il quiz", "aggiornato": "",
        "pdf": "Scarica PDF per la stampa", "png": "Scarica QR PNG", "svg": "Scarica QR SVG",
        "titolo": "quiz_title", "senza_titolo": "Indica il titolo del quiz.",
        "campi": {"quiz_q1_prompt": "Dove si butta il tappo?", "quiz_q1_choice_1": "Sughero", "quiz_q1_choice_2": "Vetro",
                  "quiz_q1_choice_3": "Carta", "quiz_q1_correct": "1"}, "testo": "Dove si butta il tappo?", "prefisso": "/q/",
    },
    "events": {
        "elenco": "I miei programmi", "vuoto": "Non hai ancora programmi.", "crea": "Crea un programma", "bozza": "Bozza del programma",
        "anteprima": "Controlla il programma", "indietro": "Torna ai programmi", "pubblica": "Pubblica il programma",
        "pubblicato": "Programma pubblicato", "apri": "Apri il programma", "aggiornato": "Programma aggiornato.",
        "pdf": "Scarica PDF per la stampa", "png": "Scarica QR PNG", "svg": "Scarica QR SVG",
        "titolo": "event_title", "senza_titolo": "Inserisci il nome dell'evento.",
        "campi": {"event_start": "2027-05-01T10:00", "event_end": "2027-05-01T18:00", "agenda_1_title": "Visita in cantina",
                  "agenda_1_start": "2027-05-01T11:00"}, "testo": "Visita in cantina", "prefisso": "/a/",
    },
    "warehouse": {
        "elenco": "Le mie schede articolo", "vuoto": "Non hai ancora schede.", "crea": "Aggiungi un articolo", "bozza": "Bozza della scheda articolo",
        "anteprima": "Controlla la scheda", "indietro": "Torna alle schede", "pubblica": "Prepara il QR interno",
        "pubblicato": "Scheda pronta per il QR interno", "apri": "Apri QR interno", "aggiornato": "Scheda aggiornata.",
        "pdf": "Scarica QR interno PDF A4", "png": "Scarica QR interno PNG", "svg": "Scarica QR interno SVG",
        "titolo": "warehouse_title", "senza_titolo": "Indica il nome dell’articolo.",
        "campi": {"warehouse_code": "0007-AB", "warehouse_location": "Scaffale 4"}, "testo": "Scaffale 4", "prefisso": "/app/warehouse/qr/",
    },
}


@pytest.fixture(scope="session", autouse=True)
def moduli_accesi(dsn):
    accendi(dsn, *MODULI)


@pytest.fixture(params=list(MODULI))
def modulo(request):
    return request.param


def entra(nav, account):
    nav.entra(account["email"], account["parola"])
    expect(nav.page).to_have_url(re.compile("/app/(dashboard|start)"))


def nuova_bozza(page, modulo, titolo):
    page.goto(f"/app/{modulo}/new")
    compila(page, {MODULI[modulo]["titolo"]: titolo, **MODULI[modulo]["campi"]})
    page.get_by_role("button", name="Salva la bozza", exact=True).click()
    expect(page.get_by_text("Bozza salvata.")).to_be_visible()
    return int(re.search(r"/(\d+)\?salvata=1$", page.url).group(1))


def pubblica(page, modulo, numero):
    page.goto(f"/app/{modulo}/{numero}")
    page.get_by_role("button", name=MODULI[modulo]["pubblica"], exact=True).click()
    # Il Magazzino apre subito la scheda interna, gli altri moduli tornano alla scheda di lavoro.
    expect(page).to_have_url(re.compile(r"/app/warehouse/qr/\w+$" if modulo == "warehouse" else rf"/app/{modulo}/{numero}$"))


def prova_dalla_prima_bozza_all_anteprima(nav, db, cantina, modulo):
    page, m, radice = nav.page, MODULI[modulo], f"/app/{modulo}"
    entra(nav, cantina)
    page.goto(radice)
    expect(page.get_by_text(m["vuoto"])).to_be_visible()
    with nav.controllo(radice, m["crea"], "si apre la scheda vuota"):
        page.get_by_role("link", name=m["crea"], exact=True).click()
        expect(page).to_have_url(f"{BASE}{radice}/new")
        expect(page.get_by_role("heading", name=m["bozza"], exact=True)).to_be_visible()
        assert larghezza_in_piu(nav, page) == 0
    with nav.controllo(f"{radice}/new", "Salva la bozza", "campi vuoti: avviso chiaro e niente di salvato"):
        nav.ammetti("status of 422")
        page.get_by_role("button", name="Salva la bozza", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text(m["senza_titolo"])
        assert righe(db, cantina, modulo) == []
    with nav.controllo(f"{radice}/new", "Salva la bozza", "manca il resto: avviso e titolo ancora scritto"):
        page.locator(f'[name="{m["titolo"]}"]').fill("Prova <b>uno</b> & due")
        page.get_by_role("button", name="Salva la bozza", exact=True).click()
        expect(page.get_by_role("alert")).to_be_visible()
        expect(page.locator(f'[name="{m["titolo"]}"]')).to_have_value("Prova <b>uno</b> & due")
        assert righe(db, cantina, modulo) == []
    with nav.controllo(f"{radice}/new", "Salva la bozza", "dati completi: una bozza con i dati scritti"):
        compila(page, m["campi"])
        page.get_by_role("button", name="Salva la bozza", exact=True).click()
        expect(page.get_by_text("Bozza salvata.")).to_be_visible()
        salvate = righe(db, cantina, modulo)
        assert [(r["title"], r["status"]) for r in salvate] == [("Prova <b>uno</b> & due", "bozza")]
        assert m["testo"] in str(salvate[0]["payload"])
    numero = salvate[0]["id"]
    with nav.controllo(f"{radice}/…", "Salva la bozza", "modifica salvata sulla stessa bozza"):
        page.locator(f'[name="{m["titolo"]}"]').fill("Titolo corretto")
        page.get_by_role("button", name="Salva la bozza", exact=True).click()
        expect(page.get_by_text("Bozza salvata.")).to_be_visible()
        expect(page.locator(f'[name="{m["titolo"]}"]')).to_have_value("Titolo corretto")
        assert [(r["id"], r["title"]) for r in righe(db, cantina, modulo)] == [(numero, "Titolo corretto")]
    with nav.controllo(f"{radice}/…", m["anteprima"], "anteprima privata con il contenuto salvato"):
        page.get_by_role("link", name=m["anteprima"], exact=True).click()
        expect(page).to_have_url(f"{BASE}{radice}/{numero}/preview")
        expect(page.get_by_role("heading", level=1)).to_have_text("Titolo corretto")
        expect(page.get_by_text(m["testo"])).to_be_visible()
        expect(page.get_by_text("Anteprima privata.")).to_be_visible()
        assert larghezza_in_piu(nav, page) == 0
    with nav.controllo(f"{radice}/…/preview", "Torna alla bozza", "si torna alla scheda da modificare"):
        page.get_by_role("link", name="Torna alla bozza", exact=True).click()
        expect(page).to_have_url(f"{BASE}{radice}/{numero}")
        expect(page.locator(f'[name="{m["titolo"]}"]')).to_have_value("Titolo corretto")
    with nav.controllo(f"{radice}/…", m["indietro"], "elenco con la bozza"):
        page.get_by_role("link", name=m["indietro"], exact=True).click()
        expect(page).to_have_url(f"{BASE}{radice}")
        expect(page.get_by_role("listitem").filter(has_text="Titolo corretto")).to_contain_text("Bozza")
    with nav.controllo(radice, "Titolo corretto", "dal titolo si riapre la stessa bozza"):
        page.get_by_role("link", name="Titolo corretto", exact=True).click()
        expect(page).to_have_url(f"{BASE}{radice}/{numero}")
        expect(page.locator(f'[name="{m["titolo"]}"]')).to_have_value("Titolo corretto")


def prova_dalla_pubblicazione_alla_scansione(nav, db, cantina, modulo):
    page, m, radice = nav.page, MODULI[modulo], f"/app/{modulo}"
    entra(nav, cantina)
    numero = nuova_bozza(page, modulo, "Prima versione")
    pubblico = f"{BASE}{m['prefisso']}{riga(db, numero)['slug']}"
    interno = modulo == "warehouse"
    telefono = nav.nuovo_contesto().new_page()
    if not interno:
        with nav.controllo(f"{m['prefisso']}…", "scansione prima della pubblicazione", "QR non attivo", "visitatore"):
            nav.ammetti("status of 404")
            telefono.goto(pubblico)
            expect(telefono.get_by_role("heading", name="QR non attivo")).to_be_visible()
    with nav.controllo(f"{radice}/…", m["pubblica"], "contenuto attivo"):
        page.get_by_role("button", name=m["pubblica"], exact=True).click()
        expect(page).to_have_url(re.compile(r"/app/warehouse/qr/\w+$" if interno else rf"{radice}/{numero}$"))
        assert riga(db, numero)["status"] == "attiva"
    with nav.controllo(f"{radice}/…", "tasto Indietro dopo la pubblicazione", "la scheda risulta pubblicata, non piu' in bozza"):
        page.go_back()
        expect(page.get_by_role("heading", name=m["pubblicato"], exact=True)).to_be_visible()
        expect(page.get_by_role("button", name=m["pubblica"], exact=True)).to_have_count(0)
        assert larghezza_in_piu(nav, page) == 0
    with nav.controllo(f"{radice}/…", m["pdf"], "file valido con il QR giusto"):
        nome, dati = scarica(page, page.get_by_role("link", name=m["pdf"], exact=True))
        assert nome.endswith(".pdf") and leggi_file(nav, nome, dati) == pubblico
    with nav.controllo(f"{radice}/…", m["png"], "file valido con il QR giusto"):
        nome, dati = scarica(page, page.get_by_role("link", name=m["png"], exact=True))
        assert nome.endswith(".png") and leggi_file(nav, nome, dati) == pubblico
    with nav.controllo(f"{radice}/…", m["svg"], "file valido con il QR giusto"):
        nome, dati = scarica(page, page.get_by_role("link", name=m["svg"], exact=True))
        assert nome.endswith(".svg") and leggi_file(nav, nome, dati) == pubblico
    with nav.controllo(f"{radice}/…", m["apri"], "si apre la pagina del QR con il contenuto"):
        page.get_by_role("link", name=m["apri"], exact=True).click()
        expect(page).to_have_url(pubblico)
        expect(page.get_by_role("heading", level=1)).to_have_text("Prima versione")
        expect(page.get_by_text(m["testo"])).to_be_visible()
    if interno:
        with nav.controllo("/app/warehouse/qr/…", "scansione senza accesso", "si chiede di entrare e non si vede nulla", "visitatore"):
            telefono.goto(pubblico)
            expect(telefono).to_have_url(re.compile("/login"))
            expect(telefono.get_by_text(m["testo"])).to_have_count(0)
        lettore = page
    else:
        with nav.controllo(f"{m['prefisso']}…", "scansione del QR letto dal file", "contenuto visibile senza accesso", "visitatore"):
            telefono.goto(leggi_file(nav, nome, dati))
            expect(telefono.get_by_role("heading", level=1)).to_have_text("Prima versione")
            expect(telefono.get_by_text(m["testo"])).to_be_visible()
            assert larghezza_in_piu(nav, telefono) == 0
        lettore = telefono
    if modulo == "quiz":
        with nav.controllo("/app/quiz/…", "quiz pubblicato", "sola lettura: nessun pulsante di salvataggio"):
            page.goto(f"{radice}/{numero}")
            expect(page.get_by_text("Il quiz pubblicato è di sola lettura.")).to_be_visible()
            expect(page.get_by_role("button", name=re.compile("Salva"))).to_have_count(0)
        return
    with nav.controllo(f"{radice}/…", "Salva le modifiche", "titolo vuoto: avviso e pagina del QR invariata"):
        nav.ammetti("status of 422")
        page.goto(f"{radice}/{numero}")
        page.locator(f'[name="{m["titolo"]}"]').fill("")
        page.get_by_role("button", name="Salva le modifiche", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text(m["senza_titolo"])
        assert riga(db, numero)["title"] == "Prima versione"
    with nav.controllo(f"{radice}/…", "Salva le modifiche", "lo stesso QR mostra il testo nuovo"):
        page.locator(f'[name="{m["titolo"]}"]').fill("Seconda versione")
        page.get_by_role("button", name="Salva le modifiche", exact=True).click()
        expect(page.get_by_text(m["aggiornato"])).to_be_visible()
        assert (riga(db, numero)["title"], riga(db, numero)["status"]) == ("Seconda versione", "attiva")
        lettore.goto(pubblico)
        expect(lettore.get_by_role("heading", level=1)).to_have_text("Seconda versione")


def prova_doppio_clic(nav, db, cantina, modulo):
    page, m = nav.page, MODULI[modulo]
    entra(nav, cantina)
    page.goto(f"/app/{modulo}/new")
    compila(page, {m["titolo"]: "Una sola volta", **m["campi"]})
    with nav.controllo(f"/app/{modulo}/new", "Salva la bozza", "doppio clic con la rete lenta: una sola bozza"):
        doppio_invio(page, page.get_by_role("button", name="Salva la bozza", exact=True), f"/app/{modulo}/new")
        expect(page.get_by_text("Bozza salvata.")).to_be_visible()
        page.wait_for_timeout(500)
        assert len(righe(db, cantina, modulo)) == 1
    numero = righe(db, cantina, modulo)[0]["id"]
    with nav.controllo(f"/app/{modulo}/…", m["pubblica"], "doppio clic con la rete lenta: pubblicato una volta, nessun errore"):
        doppio_invio(page, page.get_by_role("button", name=m["pubblica"], exact=True), f"/app/{modulo}/{numero}/{'prepare' if modulo == 'warehouse' else 'publish'}")
        expect(page).to_have_url(re.compile(r"/app/warehouse/qr/\w+$" if modulo == "warehouse" else rf"/app/{modulo}/\d+$"))
        assert [r["status"] for r in righe(db, cantina, modulo)] == ["attiva"]


def prova_sessione_scaduta_e_permessi(nav, db, cantina, modulo):
    page, m = nav.page, MODULI[modulo]
    entra(nav, cantina)
    numero = nuova_bozza(page, modulo, "Dati riservati")
    altro = nav.altro_accesso(crea_account(db, "business"))
    with nav.controllo(f"/app/{modulo}/…", "indirizzo della bozza altrui", "un altro account non vede nulla", "business"):
        nav.ammetti("status of 404")
        altro.goto(f"/app/{modulo}/{numero}")
        expect(altro.get_by_text("Dati riservati")).to_have_count(0)
        expect(altro.get_by_role("heading", level=1)).to_have_text("Pagina non trovata")
    with nav.controllo(f"/app/{modulo}/…", "Salva la bozza", "sessione scaduta: si torna al login e la bozza resta com'era"):
        db.execute("UPDATE sessions SET created_at=%s WHERE user_id=%s", (int(time.time()) - 15 * 86400, cantina["id"]))
        page.locator(f'[name="{m["titolo"]}"]').fill("Non deve arrivare")
        page.get_by_role("button", name="Salva la bozza", exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        assert riga(db, numero)["title"] == "Dati riservati"


@pytest.mark.parametrize("ruolo, nome", [("studio", "studio"), ("collaborator", "collaboratore"), ("business", "business"), ("admin", "admin")])
def prova_altri_ruoli_ammessi(nav, db, ruolo, nome):
    """Gli stessi passi principali per chi non e' una cantina, in tutti e quattro i moduli."""
    page, account = nav.page, crea_account(db, ruolo)
    nav.entra(account["email"], account["parola"])
    expect(page).not_to_have_url(re.compile("/login"))
    for modulo, m in MODULI.items():
        radice = f"/app/{modulo}"
        page.goto(radice)
        with nav.controllo(radice, m["crea"], f"{nome}: si apre la scheda vuota", nome):
            page.get_by_role("link", name=m["crea"], exact=True).click()
            expect(page.get_by_role("heading", name=m["bozza"], exact=True)).to_be_visible()
        with nav.controllo(f"{radice}/new", "Salva la bozza", f"{nome}: bozza sua, con i dati scritti", nome):
            compila(page, {m["titolo"]: f"Di {nome}", **m["campi"]})
            page.get_by_role("button", name="Salva la bozza", exact=True).click()
            expect(page.get_by_text("Bozza salvata.")).to_be_visible()
            assert [r["title"] for r in righe(db, account, modulo)] == [f"Di {nome}"]
        with nav.controllo(f"{radice}/…", m["anteprima"], f"{nome}: anteprima privata", nome):
            page.get_by_role("link", name=m["anteprima"], exact=True).click()
            expect(page.get_by_role("heading", level=1)).to_have_text(f"Di {nome}")
        with nav.controllo(f"{radice}/…/preview", "Torna alla bozza", f"{nome}: si torna alla scheda", nome):
            page.get_by_role("link", name="Torna alla bozza", exact=True).click()
            expect(page.locator(f'[name="{m["titolo"]}"]')).to_have_value(f"Di {nome}")
        with nav.controllo(f"{radice}/…", m["pubblica"], f"{nome}: contenuto attivo", nome):
            page.get_by_role("button", name=m["pubblica"], exact=True).click()
            expect(page).to_have_url(re.compile(r"/app/warehouse/qr/\w+$" if modulo == "warehouse" else rf"{radice}/\d+$"))
            assert [r["status"] for r in righe(db, account, modulo)] == ["attiva"]
