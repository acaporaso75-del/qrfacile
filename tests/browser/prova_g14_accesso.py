"""Giro 14: frase della pagina di accesso secondo il modulo chiesto e titoli veri nelle pagine senza cantina."""
from __future__ import annotations

import time

import psycopg
import pytest
from aiuti_etichette import Errori, entra
from ambiente import BASE
from area_g8_aspetto_scatti import scatta
from passi_comuni2 import persona, rientra
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g14_accesso")
NEUTRA = "Gestisci i tuoi QR e le pagine che aprono"
FRASI = {
    "/app/dashboard": "Gestisci etichette digitali vino",
    "/app/link": "Gestisci i tuoi QR Link",
    "/app/business-cards": "Gestisci i biglietti da visita digitali",
    "/app/marketing": "Gestisci campagne e pagine promozionali",
    "/app/menu": "Gestisci il tuo menù digitale",
    "/app/events": "Gestisci i programmi dei tuoi eventi",
    "/app/quiz": "Gestisci quiz e formazione",
    "/app/warehouse": "Gestisci gli articoli del magazzino",
    "/app/billing": NEUTRA,
}
TITOLI = {"admin": "Seleziona una cantina", "studio": "Inizia collegando una cantina", "collaboratore": "Inizia collegando una cantina",
          "cantina": "Nessuna cantina disponibile"}
LIVELLI = "[...document.querySelectorAll('h1,h2,h3,h4,h5,h6')].filter(e => e.checkVisibility()).map(e => +e.localName[1])"
# Posizione e stile di ogni elemento della pagina, prima e dopo aver rimesso il div al posto del titolo.
CONFRONTO = """titolo => {
  const misura = () => [...document.querySelectorAll('main *')].map(e => {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return [r.x, r.y, r.width, r.height, ...[...s].map(nome => nome + ':' + s.getPropertyValue(nome))].join('|');
  });
  const prima = misura(), div = document.createElement('div');
  div.className = titolo.className;
  div.innerHTML = titolo.innerHTML;
  titolo.replaceWith(div);
  const dopo = misura();
  div.replaceWith(titolo);
  return {quanti: prima.length, diversi: prima.filter((riga, i) => riga !== dopo[i]).length + Math.abs(prima.length - dopo.length)};
}"""


@pytest.fixture(scope="session", autouse=True)
def moduli_accesi(dsn):
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute("UPDATE module_switches SET enabled=TRUE")


@pytest.mark.parametrize("pagina", FRASI)
def prova_g14_la_frase_segue_il_modulo_e_l_accesso_ci_porta(nav, cantina, pagina):
    page = nav.page
    page.goto(f"/login?next={pagina}")
    inizio = page.locator("h1 + .p")
    with nav.controllo("/login", "frase iniziale", f"per {pagina} si legge «{FRASI[pagina]}»", "visitatore"):
        expect(inizio).to_contain_text(FRASI[pagina])
        assert page.evaluate(LIVELLI) == [1]
        page.wait_for_load_state()  # senza lo stile la larghezza non vale
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert pagina not in page.locator("body").inner_text()
    if pagina == "/app/menu":  # basta una volta: i tentativi sbagliati sono contati
        with nav.controllo("/login", "Entra", "con la password sbagliata restano la frase e la pagina chiesta", "visitatore"):
            rientra(page, {**cantina, "parola": "non-e-questa"})
            expect(page.get_by_text("Email o password sbagliate")).to_be_visible()
            expect(inizio).to_contain_text(FRASI[pagina])
            expect(page.locator("input[name=next]")).to_have_value(pagina)
    with nav.controllo("/login", "Entra", f"si apre la pagina chiesta: {pagina}", "visitatore"):
        rientra(page, cantina)
        expect(page).to_have_url(BASE + pagina)


def prova_g14_con_il_modulo_spento_la_frase_e_neutra(nav, db):
    page, acceso = nav.page, FRASI["/app/menu"]
    try:
        for valore, attesa in ((False, NEUTRA), (True, acceso)):
            db.execute("UPDATE module_switches SET enabled=%s WHERE key='menu'", (valore,))
            time.sleep(11)  # l'app ricorda l'interruttore per 10 secondi
            for pagina in ("/app/menu", "/app/ai/menu"):
                with nav.controllo("/login", "frase iniziale", f"per {pagina} con Menù {'acceso' if valore else 'spento'}: «{attesa}»", "visitatore"):
                    assert page.goto(f"/login?next={pagina}").status == 200
                    expect(page.locator("h1 + .p")).to_contain_text(attesa)
                    assert page.evaluate(LIVELLI) == [1]
    finally:
        db.execute("UPDATE module_switches SET enabled=TRUE WHERE key='menu'")


@pytest.mark.parametrize("ruolo", TITOLI)
def prova_g14_titolo_vero_senza_cambiare_aspetto(nav, db, ruolo):
    page = nav.page
    entra(nav, persona(db, ruolo))
    with Errori() as errori:
        scatta(nav, errori, ruolo, "senza-cantina", "/app/dashboard")
        with errori.voce("titolo"), nav.controllo("/app/dashboard", "titolo della pagina", "un solo titolo principale, stesso aspetto", ruolo):
            titolo = page.get_by_role("heading", level=1)
            expect(titolo).to_have_count(1)
            expect(titolo).to_have_text(TITOLI[ruolo])
            assert page.evaluate(LIVELLI) == [1]
            confronto = titolo.evaluate(CONFRONTO)
            assert confronto["quanti"] > 5 and confronto["diversi"] == 0, confronto
