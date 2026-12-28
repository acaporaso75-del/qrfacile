"""Menù, Quiz, Eventi e Magazzino: ciò che ogni modulo ha di suo, dalla scheda alla pagina del visitatore."""
from __future__ import annotations

import re

import pytest
from ambiente import BASE, crea_account
from playwright.sync_api import expect
from prova_moduli_comuni import entra, nuova_bozza, pubblica
from strumenti_moduli import accendi, compila, larghezza_in_piu, rete_lenta, riga, righe

pytestmark = pytest.mark.area("moduli_dettagli")


@pytest.fixture(scope="session", autouse=True)
def moduli_accesi(dsn):
    accendi(dsn, "menu", "quiz", "events", "warehouse")


def salva(page):
    """Aspetta la pagina nuova: "Bozza salvata." puo' essere ancora quella del salvataggio precedente."""
    with page.expect_navigation():
        page.get_by_role("button", name="Salva la bozza", exact=True).click()


def prova_menu_completo(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/menu/new")
    compila(page, {"menu_title": "Osteria del Colle", "menu_s1_title": "Primi", "menu_s1_d1_name": "Tagliatelle al ragù",
                   "menu_s1_d1_price": "dodici"})
    with nav.controllo("/app/menu/new", "Salva la bozza", "prezzo sbagliato: avviso, testo conservato, niente di salvato"):
        nav.ammetti("status of 422")
        page.get_by_role("button", name="Salva la bozza", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("Indica il prezzo in euro, per esempio 12,50.")
        expect(page.locator('[name="menu_s1_d1_price"]')).to_have_value("dodici")
        assert righe(db, cantina, "menu") == []
    with nav.controllo("/app/menu/new", "Salva la bozza", "due sezioni, prezzo, allergeni e inglese salvati"):
        compila(page, {"menu_s1_title_en": "First courses", "menu_s1_d1_price": "12.5", "menu_s1_d1_allergens": "Glutine, uova",
                       "menu_s1_d1_name_en": "Tagliatelle with ragù", "menu_s1_d1_description": "Pasta fresca\nfatta in casa",
                       "menu_s2_title": "Dolci", "menu_s2_d1_name": "Crostata <di> more", "menu_s2_d2_name": "Gelato"})
        page.get_by_role("button", name="Salva la bozza", exact=True).click()
        expect(page.get_by_text("Bozza salvata.")).to_be_visible()
        expect(page.locator('[name="menu_s2_d2_name"]')).to_be_visible()
        salvato = righe(db, cantina, "menu")[0]
        sezioni = salvato["payload"]["content"]["restaurant_menu"]["sections"]
        assert [s["title"] for s in sezioni] == ["Primi", "Dolci"] and sezioni[0]["dishes"][0]["price"] == "12,50"
    pubblica(page, "menu", salvato["id"])
    telefono = nav.nuovo_contesto().new_page()
    with nav.controllo("/r/…", "scansione del menù completo", "prezzi, allergeni, inglese e testo con simboli", "visitatore"):
        telefono.goto(f"/r/{salvato['slug']}")
        expect(telefono.get_by_text("€ 12,50")).to_be_visible()
        expect(telefono.get_by_text("Glutine, uova")).to_be_visible()
        expect(telefono.get_by_text("Tagliatelle with ragù")).to_be_visible()
        expect(telefono.get_by_role("heading", name="Crostata <di> more")).to_be_visible()
        assert larghezza_in_piu(nav, telefono) == 0


def domanda(numero, testo, giusta, risposte=("Sughero", "Vetro", "Carta")):
    q = f"quiz_q{numero}"
    return {f"{q}_prompt": testo, **{f"{q}_choice_{n}": r for n, r in enumerate(risposte, 1)}, f"{q}_correct": giusta}


def prova_quiz_dalla_scheda_alla_risposta(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/quiz/new")
    compila(page, {"quiz_title": "Riciclo", **domanda(1, "Dove va il tappo?", "1", ("Sughero", "sughero", "Carta"))})
    with nav.controllo("/app/quiz/new", "Salva la bozza", "risposte uguali: avviso e niente di salvato"):
        nav.ammetti("status of 422")
        page.get_by_role("button", name="Salva la bozza", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("Inserisci risposte diverse per la domanda 1.")
        assert righe(db, cantina, "quiz") == []
    compila(page, domanda(1, "Dove va il tappo?", "1"))
    salva(page)
    expect(page.get_by_text("Bozza salvata.")).to_be_visible()
    quiz = righe(db, cantina, "quiz")[0]
    indirizzo = f"/app/quiz/{quiz['id']}"
    prova = nav.contesto.new_page()
    prova.goto(f"{indirizzo}/preview")
    with nav.controllo("/app/quiz/…/preview", "Verifica le risposte", "nessuna risposta: il browser segnala la domanda"):
        prova.get_by_role("button", name="Verifica le risposte", exact=True).click()
        assert prova.locator('[name="answer_1"]').first.evaluate("e => e.validity.valueMissing")
        expect(prova.get_by_role("heading", level=1)).to_have_text("Riciclo")
    compila(page, domanda(2, "Dove va la bottiglia?", "2"))
    salva(page)
    expect(page.get_by_text("Bozza salvata.")).to_be_visible()
    assert "Dove va la bottiglia?" in str(righe(db, cantina, "quiz")[0]["payload"])
    prova.get_by_label("Sughero").check()
    prova.get_by_role("button", name="Verifica le risposte", exact=True).click()
    expect(prova.get_by_role("alert")).to_contain_text("Scegli una risposta per la domanda 2.")
    with nav.controllo("/app/quiz/…/preview", "Riprova l’anteprima", "quiz cambiato nel frattempo: si riparte con tutte le domande"):
        prova.get_by_role("link", name="Riprova l’anteprima", exact=True).click()
        expect(prova.get_by_text("Dove va la bottiglia?")).to_be_visible()
    with nav.controllo("/app/quiz/…/preview", "Verifica le risposte", "risultato di prova corretto e niente di salvato"):
        prova.locator("#quiz-answer-1-1").check()
        prova.locator("#quiz-answer-2-3").check()
        prova.get_by_role("button", name="Verifica le risposte", exact=True).click()
        expect(prova.get_by_role("heading", level=1)).to_have_text("Risultato: 1 su 2")
        expect(prova.get_by_text("Da rivedere. Risposta corretta: Vetro")).to_be_visible()
    with nav.controllo("/app/quiz/…/preview", "Torna alla bozza", "dal risultato si torna alla scheda"):
        prova.get_by_role("link", name="Torna alla bozza", exact=True).click()
        expect(prova).to_have_url(f"{BASE}{indirizzo}")
        expect(prova.locator('[name="quiz_q2_prompt"]')).to_have_value("Dove va la bottiglia?")
    pubblica(page, "quiz", quiz["id"])
    telefono = nav.nuovo_contesto().new_page()
    telefono.goto(f"/q/{quiz['slug']}")
    with nav.controllo("/q/…", "Verifica le risposte", "risposte del visitatore valutate", "visitatore"):
        telefono.locator("#quiz-answer-1-1").check()
        telefono.locator("#quiz-answer-2-2").check()
        telefono.get_by_role("button", name="Verifica le risposte", exact=True).click()
        expect(telefono.get_by_role("heading", level=1)).to_have_text("Risultato: 2 su 2")
        assert larghezza_in_piu(nav, telefono) == 0
    with nav.controllo("/q/…", "Riprova il quiz", "domande di nuovo vuote", "visitatore"):
        telefono.get_by_role("link", name="Riprova il quiz", exact=True).click()
        expect(telefono.get_by_text("Scegli una risposta per ogni domanda.")).to_be_visible()
        expect(telefono.locator("input:checked")).to_have_count(0)


def prova_eventi_orari_sbagliati(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/events/new")
    nav.ammetti("status of 422")
    compila(page, {"event_title": "Cantine aperte", "event_start": "2027-05-01T10:00", "event_end": "2027-05-01T09:00",
                   "agenda_1_title": "Visita", "agenda_1_start": "2027-05-01T11:00"})
    with nav.controllo("/app/events/new", "Salva la bozza", "fine prima dell'inizio: avviso e niente di salvato"):
        page.get_by_role("button", name="Salva la bozza", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("La fine dell'evento deve essere dopo l'inizio.")
        assert righe(db, cantina, "events") == []
    with nav.controllo("/app/events/new", "Salva la bozza", "appuntamento fuori orario: avviso e dati conservati"):
        compila(page, {"event_end": "2027-05-01T18:00", "agenda_1_start": "2027-05-02T11:00"})
        page.get_by_role("button", name="Salva la bozza", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("L'appuntamento 1 è fuori dagli orari dell'evento.")
        expect(page.locator('[name="agenda_1_start"]')).to_have_value("2027-05-02T11:00")
        assert righe(db, cantina, "events") == []


@pytest.fixture
def evento_con_inviti(nav, db, cantina):
    """Programma pubblicato con due appuntamenti e gli inviti accesi."""
    page = nav.page
    entra(nav, cantina)
    numero = nuova_bozza(page, "events", "Cantine aperte")
    compila(page, {"agenda_2_title": "Degustazione", "agenda_2_start": "2027-05-01T12:00", "agenda_2_room": "Sala botti"})
    page.locator("#allow-invites").check()
    salva(page)
    expect(page.get_by_text("Bozza salvata.")).to_be_visible()
    pubblica(page, "events", numero)
    return riga(db, numero)


def inviti(db, evento):
    return db.execute("SELECT * FROM event_passes WHERE event_id=%s", (evento["id"],)).fetchall()


def prova_inviti_e_conferme(nav, db, evento_con_inviti):
    page, evento = nav.page, evento_con_inviti
    with nav.controllo("/app/events/…", "Inviti, conferme e preferenze", "pagina degli inviti, ancora a zero"):
        page.get_by_role("link", name="Inviti, conferme e preferenze", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/events/{evento['id']}/invites")
        expect(page.get_by_text("Inviti emessi 0 · Conferme 0")).to_be_visible()
        assert larghezza_in_piu(nav, page) == 0
    with nav.controllo("/app/events/…/invites", "Genera codici", "numero fuori misura: il browser lo segnala e non emette nulla"):
        page.get_by_label("Numero di inviti").fill("101")
        page.get_by_role("button", name="Genera codici", exact=True).click()
        assert page.get_by_label("Numero di inviti").evaluate("e => e.validity.rangeOverflow")
        assert inviti(db, evento) == []
    with nav.controllo("/app/events/…/invites", "Genera codici", "due codici mostrati, nel database solo l'impronta"):
        page.get_by_label("Numero di inviti").fill("2")
        page.get_by_role("button", name="Genera codici", exact=True).click()
        expect(page.get_by_text("Inviti emessi 2 · Conferme 0")).to_be_visible()
        codici = page.locator("li code").all_inner_texts()
        assert len(set(codici)) == 2 and all(len(c) == 22 for c in codici)
        assert len(inviti(db, evento)) == 2 and not any(c in str(inviti(db, evento)) for c in codici)
        assert larghezza_in_piu(nav, page) == 0
    telefono = nav.nuovo_contesto().new_page()

    def presenta(codice, preferenza=None):
        telefono.goto(f"/a/{evento['slug']}")
        telefono.get_by_text("Conferma la partecipazione con il codice invito").click()
        telefono.get_by_label("Codice invito").fill(codice)
        if preferenza:
            telefono.get_by_label("Vota un appuntamento (facoltativo)").select_option(label=preferenza)
        telefono.get_by_role("button", name="Conferma una sola volta", exact=True).click()

    with nav.controllo("/a/…", "Conferma una sola volta", "codice vuoto: il browser segnala il campo", "visitatore"):
        presenta("")
        assert telefono.get_by_label("Codice invito").evaluate("e => e.validity.valueMissing")
    with nav.controllo("/a/…", "Conferma una sola volta", "codice inventato: rifiutato con un messaggio chiaro", "visitatore"):
        nav.ammetti("status of 409")
        presenta("x" * 22)
        expect(telefono.get_by_text("Codice non valido o già utilizzato.")).to_be_visible()
    with nav.controllo("/a/…", "Conferma una sola volta", "presenza e preferenza registrate", "visitatore"):
        presenta(codici[0], "01/05/2027 12:00 · Degustazione")
        expect(telefono.get_by_role("heading", level=1)).to_have_text("Partecipazione confermata")
        usati = [r for r in inviti(db, evento) if r["confirmed_at"]]
        assert len(usati) == 1 and usati[0]["preference"].endswith("Degustazione")
    with nav.controllo("/a/…/confirm", "Torna al programma", "si riapre il programma", "visitatore"):
        telefono.get_by_role("link", name="Torna al programma", exact=True).click()
        expect(telefono).to_have_url(f"{BASE}/a/{evento['slug']}")
        expect(telefono.get_by_role("heading", level=1)).to_have_text("Cantine aperte")
    with nav.controllo("/a/…", "Conferma una sola volta", "lo stesso codice non vale due volte", "visitatore"):
        presenta(codici[0])
        expect(telefono.get_by_text("Codice non valido o già utilizzato.")).to_be_visible()
        assert len([r for r in inviti(db, evento) if r["confirmed_at"]]) == 1
    with nav.controllo("/app/events/…/invites", "← Programma", "si torna alla scheda; conteggi e voti aggiornati"):
        page.goto(f"/app/events/{evento['id']}/invites")
        expect(page.get_by_text("Inviti emessi 2 · Conferme 1")).to_be_visible()
        expect(page.get_by_text(re.compile("Degustazione · 1$"))).to_be_visible()
        page.get_by_role("link", name="← Programma", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/events/{evento['id']}")
        expect(page.get_by_role("heading", name="Programma pubblicato", exact=True)).to_be_visible()


def prova_inviti_doppio_clic(nav, db, evento_con_inviti):
    page = nav.page
    page.goto(f"/app/events/{evento_con_inviti['id']}/invites")
    with nav.controllo("/app/events/…/invites", "Genera codici", "doppio clic con la rete lenta: esistono solo i codici mostrati"):
        page.get_by_label("Numero di inviti").fill("3")
        with rete_lenta(page):
            page.get_by_role("button", name="Genera codici", exact=True).click(click_count=2, delay=150)
        expect(page.locator("li code")).to_have_count(3)
        page.wait_for_timeout(500)
        assert len(inviti(db, evento_con_inviti)) == 3


def movimenti(db, numero):
    return [r["delta"] for r in db.execute("SELECT delta FROM warehouse_movements WHERE item_id=%s ORDER BY id", (numero,))]


def registra(page, verso, unita, causale):
    page.get_by_label("Movimento").select_option(verso)
    page.get_by_label("Unità").fill(unita)
    page.get_by_label("Causale").fill(causale)


def prova_magazzino_giacenza(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    numero = nuova_bozza(page, "warehouse", "Tappi in sughero")
    pubblica(page, "warehouse", numero)
    giacenza = f"/app/warehouse/{numero}/stock"
    with nav.controllo("/app/warehouse/qr/…", "Giacenza e movimenti", "dalla scheda interna alla giacenza a zero"):
        page.get_by_role("link", name="Giacenza e movimenti", exact=True).click()
        expect(page).to_have_url(f"{BASE}{giacenza}")
        expect(page.get_by_text("Giacenza attuale 0 unità")).to_be_visible()
        assert larghezza_in_piu(nav, page) == 0
    with nav.controllo("/app/warehouse/…/stock", "Registra movimento", "campi vuoti: il browser li segnala e non registra nulla"):
        page.get_by_role("button", name="Registra movimento", exact=True).click()
        assert page.get_by_label("Unità").evaluate("e => e.validity.valueMissing")
        assert movimenti(db, numero) == []
    with nav.controllo("/app/warehouse/…/stock", "Registra movimento", "carico con doppio clic: registrato una volta sola"):
        registra(page, "in", "10", "Arrivo <fornitore>")
        with rete_lenta(page):
            page.get_by_role("button", name="Registra movimento", exact=True).click(click_count=2, delay=150)
        expect(page.get_by_text("Giacenza attuale 10 unità")).to_be_visible()
        expect(page.get_by_text("Arrivo <fornitore>")).to_be_visible()
        assert movimenti(db, numero) == [10]
    with nav.controllo("/app/warehouse/…/stock", "Registra movimento", "scarico: la giacenza scende"):
        registra(page, "out", "3", "Imbottigliamento")
        page.get_by_role("button", name="Registra movimento", exact=True).click()
        expect(page.get_by_text("Giacenza attuale 7 unità")).to_be_visible()
        assert movimenti(db, numero) == [10, -3]
    with nav.controllo("/app/warehouse/…/stock", "Registra movimento", "scarico oltre la giacenza: rifiutato e giacenza invariata"):
        nav.ammetti("status of 409")
        registra(page, "out", "8", "Troppo")
        page.get_by_role("button", name="Registra movimento", exact=True).click()
        expect(page.get_by_text("Quantità superiore alla giacenza disponibile.")).to_be_visible()
        assert movimenti(db, numero) == [10, -3]
    with nav.controllo("/app/warehouse/…/stock", "← Scheda articolo", "si torna alla scheda"):
        page.goto(giacenza)
        page.get_by_role("link", name="← Scheda articolo", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/warehouse/{numero}")
        expect(page.locator('[name="warehouse_title"]')).to_have_value("Tappi in sughero")
    with nav.controllo("/app/warehouse/…", "Giacenza e movimenti", "dalla scheda alla giacenza"):
        page.get_by_role("link", name="Giacenza e movimenti", exact=True).click()
        expect(page.get_by_text("Giacenza attuale 7 unità")).to_be_visible()
    slug = riga(db, numero)["slug"]
    with nav.controllo("/app/warehouse/qr/…", "Torna alle schede", "elenco con la scheda pronta"):
        page.goto(f"/app/warehouse/qr/{slug}")
        page.get_by_role("link", name="Torna alle schede", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/warehouse")
        expect(page.get_by_role("listitem").filter(has_text="Tappi in sughero")).to_contain_text("QR interno pronto")
    altro = nav.altro_accesso(crea_account(db, "business"))
    with nav.controllo("/app/warehouse/qr/…", "scansione da un altro account", "scheda e giacenza non visibili", "business"):
        nav.ammetti("status of 404")
        for indirizzo in (f"/app/warehouse/qr/{slug}", giacenza):
            altro.goto(indirizzo)
            expect(altro.get_by_role("heading", level=1)).to_have_text("Pagina non trovata")
            expect(altro.get_by_text("Tappi in sughero")).to_have_count(0)
