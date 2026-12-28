"""Menù, Quiz, Eventi e Magazzino per gli altri ruoli: collegamenti, modifiche dopo la pubblicazione, errori."""
from __future__ import annotations

import re

import pytest
from ambiente import BASE
from biglietti_comuni import doppio_invio
from moduli2_comuni import (
    al_centro_moduli,
    al_login,
    entrato,
    negata,
    scade_la_sessione,
)
from playwright.sync_api import expect
from prova_moduli_comuni import (  # noqa: F401 - accende i moduli
    MODULI,
    moduli_accesi,
    pubblica,
)
from strumenti_moduli import compila, larghezza_in_piu, riga, righe

pytestmark = pytest.mark.area("moduli2_editor")
MODIFICABILI = ["menu", "events", "warehouse"]  # il quiz pubblicato e' di sola lettura
INVITI = "Inviti, conferme e preferenze"


def premi(page, nome):
    page.get_by_role("button", name=nome, exact=True).click()


def bozza(page, modulo, titolo):
    """Bozza nuova; il programma ha anche gli inviti accesi."""
    m = MODULI[modulo]
    page.goto(f"/app/{modulo}/new")
    compila(page, {m["titolo"]: titolo, **m["campi"]})
    if modulo == "events":
        page.locator("#allow-invites").check()
    premi(page, "Salva la bozza")
    expect(page.get_by_text("Bozza salvata.")).to_be_visible()
    return int(re.search(r"/(\d+)\?salvata=1$", page.url).group(1))


def contenuto_attivo(page, modulo, titolo):
    numero = bozza(page, modulo, titolo)
    pubblica(page, modulo, numero)
    page.goto(f"/app/{modulo}/{numero}")
    return numero


@pytest.mark.parametrize("modulo", list(MODULI))
@pytest.mark.parametrize("ruolo", ["studio", "collaboratore", "business", "admin"])
def prova_m2_scheda_completa(nav, db, ruolo, modulo):
    page, m, radice = nav.page, MODULI[modulo], f"/app/{modulo}"
    account = entrato(nav, db, ruolo)
    nav.ammetti("status of 422")
    page.goto(f"{radice}/new")
    with nav.controllo(f"{radice}/new", "Salva la bozza", "campi vuoti: avviso chiaro e niente di salvato", ruolo):
        page.get_by_role("button", name="Salva la bozza", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text(m["senza_titolo"])
        assert righe(db, account, modulo) == []
    with nav.controllo(f"{radice}/new", m["indietro"], "si torna all'elenco, ancora vuoto", ruolo):
        page.get_by_role("link", name=m["indietro"], exact=True).click()
        expect(page).to_have_url(f"{BASE}{radice}")
        expect(page.get_by_text(m["vuoto"])).to_be_visible()
    numero = bozza(page, modulo, "Prima versione")
    with nav.controllo(f"{radice}/…", m["indietro"], "elenco con la propria bozza", ruolo):
        page.get_by_role("link", name=m["indietro"], exact=True).click()
        expect(page).to_have_url(f"{BASE}{radice}")
        expect(page.get_by_role("listitem").filter(has_text="Prima versione")).to_contain_text("Bozza")
        assert larghezza_in_piu(nav, page) == 0
    with nav.controllo(radice, "Prima versione", "dal titolo si riapre la stessa bozza", ruolo):
        page.get_by_role("link", name="Prima versione", exact=True).click()
        expect(page).to_have_url(f"{BASE}{radice}/{numero}")
        expect(page.locator(f'[name="{m["titolo"]}"]')).to_have_value("Prima versione")
    with nav.controllo(f"{radice}/…", "← Centro moduli", "si apre il Centro moduli", ruolo):
        page.get_by_role("link", name="← Centro moduli", exact=True).click()
        al_centro_moduli(page)
        expect(page.get_by_role("button", name=re.compile("Attivo")).first).to_be_visible()
    pubblica(page, modulo, numero)
    page.goto(f"{radice}/{numero}")
    expect(page.get_by_role("heading", name=m["pubblicato"], exact=True)).to_be_visible()
    expect(page.get_by_role("link", name=INVITI, exact=True)).to_have_count(1 if modulo == "events" else 0)
    if modulo == "events":
        with nav.controllo(f"{radice}/…", INVITI, "pagina degli inviti del proprio programma, ancora a zero", ruolo):
            page.get_by_role("link", name=INVITI, exact=True).click()
            expect(page).to_have_url(f"{BASE}{radice}/{numero}/invites")
            expect(page.get_by_text("Inviti emessi 0 · Conferme 0")).to_be_visible()
        page.goto(f"{radice}/{numero}")
    if modulo == "quiz":
        with nav.controllo(f"{radice}/…", "quiz pubblicato", "sola lettura: nessun pulsante di salvataggio", ruolo):
            expect(page.get_by_text("Il quiz pubblicato è di sola lettura.")).to_be_visible()
            expect(page.get_by_role("button", name=re.compile("Salva"))).to_have_count(0)
        return
    with nav.controllo(f"{radice}/…", "Salva le modifiche", "titolo vuoto: avviso e contenuto pubblicato invariato", ruolo):
        page.locator(f'[name="{m["titolo"]}"]').fill("")
        page.get_by_role("button", name="Salva le modifiche", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text(m["senza_titolo"])
        assert riga(db, numero)["title"] == "Prima versione"
    with nav.controllo(f"{radice}/…", "Salva le modifiche", "lo stesso QR mostra il testo nuovo", ruolo):
        page.locator(f'[name="{m["titolo"]}"]').fill("Seconda versione")
        page.get_by_role("button", name="Salva le modifiche", exact=True).click()
        expect(page.get_by_text(m["aggiornato"])).to_be_visible()
        assert (riga(db, numero)["title"], riga(db, numero)["status"]) == ("Seconda versione", "attiva")
        # La scheda del Magazzino si legge solo dal proprio account, le altre pagine senza accesso.
        lettore = page if modulo == "warehouse" else nav.nuovo_contesto().new_page()
        lettore.goto(f"{m['prefisso']}{riga(db, numero)['slug']}")
        expect(lettore.get_by_role("heading", level=1)).to_have_text("Seconda versione")


@pytest.mark.parametrize("modulo", MODIFICABILI)
def prova_m2_doppio_clic_indietro_e_sessione(nav, db, modulo):
    page, m, radice = nav.page, MODULI[modulo], f"/app/{modulo}"
    azienda = entrato(nav, db, "business")
    numero = contenuto_attivo(page, modulo, "Prima versione")
    with nav.controllo(f"{radice}/…", "Salva le modifiche", "doppio clic con la rete lenta: salvato, nessuna pagina d'errore", "business"):
        page.locator(f'[name="{m["titolo"]}"]').fill("Seconda versione")
        doppio_invio(page, page.get_by_role("button", name="Salva le modifiche", exact=True), f"{radice}/{numero}")
        expect(page.get_by_text(m["aggiornato"])).to_be_visible()
        assert [(r["id"], r["title"], r["status"]) for r in righe(db, azienda, modulo)] == [(numero, "Seconda versione", "attiva")]
    with nav.controllo(f"{radice}/…", m["indietro"], "elenco aggiornato; il tasto Indietro riapre la scheda con il testo nuovo", "business"):
        page.get_by_role("link", name=m["indietro"], exact=True).click()
        expect(page.get_by_role("link", name="Seconda versione", exact=True)).to_be_visible()
        page.go_back()
        expect(page).to_have_url(re.compile(rf"{radice}/{numero}(\?salvata=1)?$"))
        expect(page.locator(f'[name="{m["titolo"]}"]')).to_have_value("Seconda versione")
    scade_la_sessione(db, azienda)
    with nav.controllo(f"{radice}/…", "Salva le modifiche", "sessione scaduta: si torna al login e il contenuto resta com'era", "business"):
        page.locator(f'[name="{m["titolo"]}"]').fill("Non deve arrivare")
        page.get_by_role("button", name="Salva le modifiche", exact=True).click()
        al_login(page)
        assert riga(db, numero)["title"] == "Seconda versione"


def prova_m2_inviti_di_un_altro(nav, db):
    page = nav.page
    entrato(nav, db, "business")
    numero = contenuto_attivo(page, "events", "Serata riservata")
    altra = nav.nuovo_contesto().new_page()
    with nav.controllo("/app/events/…/invites", "indirizzo degli inviti senza accesso", "si chiede di entrare", "visitatore"):
        altra.goto(f"/app/events/{numero}/invites")
        al_login(altra)
    entrato(nav, db, "cantina", altra)
    with nav.controllo("/app/events/…/invites", "indirizzo degli inviti altrui", "un altro account non li apre", "cantina"):
        nav.ammetti("status of 404")
        altra.goto(f"/app/events/{numero}/invites")
        negata(altra, "Pagina non trovata")
        expect(altra.get_by_text("Genera codici")).to_have_count(0)


@pytest.mark.parametrize("modulo", ["menu", "quiz", "events"])
def prova_m2_segnala_un_qr_spento(nav, db, cantina, modulo):
    page, prefisso = nav.page, MODULI[modulo]["prefisso"]
    nav.entra(cantina["email"], cantina["parola"])
    expect(page).to_have_url(re.compile("/app/"))
    slug = riga(db, bozza(page, modulo, "Ancora in bozza"))["slug"]
    telefono = nav.nuovo_contesto().new_page()
    nav.ammetti("status of 404")
    telefono.goto(f"{prefisso}{slug}")
    with nav.controllo(f"{prefisso}…", "Segnala contenuto", "si apre la segnalazione di quel QR", "visitatore"):
        telefono.get_by_role("link", name="Segnala contenuto", exact=True).click()
        expect(telefono).to_have_url(f"{BASE}/segnala/{slug}")
        expect(telefono.get_by_role("heading", level=1)).to_have_text("Segnala un contenuto")
        expect(telefono.locator("code")).to_have_text(slug)
        assert larghezza_in_piu(nav, telefono) == 0
