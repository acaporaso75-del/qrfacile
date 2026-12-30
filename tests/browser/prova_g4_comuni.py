"""Elementi comuni e pagine non ricavabili dal codice: crediti, inviti, stato dei dati del vino e contenuti dei QR Link."""
from __future__ import annotations

import re

import pytest
from ambiente import BASE, SITO_FINTO, crea_account
from aiuti_etichette import testo_pagina
from passi_comuni2 import RUOLI
from playwright.sync_api import expect
from prova_link import accetta, azienda, entra_nel_modulo, modulo_link, pubblica_link, qr  # noqa: F401 - fixture comprese
from prova_link_pagine import nuovo
from prova_ruoli import invito_diretto
from sito import controlla_contenuto
from strumenti import scarica
from strumenti_moduli import accendi, attendi, compila, navigazioni_chieste, siti_finti

pytestmark = pytest.mark.area("g4_comuni")


@pytest.fixture(scope="session", autouse=True)
def vendite_link(dsn):
    """Con le vendite spente il pacchetto Link non viene proposto: vedi prova_g5_link_spento."""
    accendi(dsn, "link_sales_it")


def entra(nav, account):
    nav.entra(account["email"], account["parola"])
    nav.page.wait_for_url(re.compile("/(app|studio|admin)"))


# ------------------------------------------------------------------ crediti

CONDIZIONI = {"condizioni": "/terms", "l’informativa privacy": "/privacy"}


@pytest.mark.parametrize("ruolo", ["cantina", "business"])
def prova_condizioni_del_pacchetto_link(nav, db, ruolo):
    page = nav.page
    entra(nav, crea_account(db, RUOLI[ruolo]))
    for nome, arrivo in CONDIZIONI.items():
        with nav.controllo("/app/billing", nome, f"apre {arrivo}", ruolo, arrivo):
            page.goto("/app/billing")
            page.get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            controlla_contenuto(page, arrivo)
    nome = "apri Link e verifica le condizioni del modulo"
    with nav.controllo("/app/billing", nome, "apre QR Link con le condizioni da accettare", ruolo, "/app/link"):
        page.goto("/app/billing")
        page.get_by_role("link", name=nome, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/link")
        expect(page.locator("#link-accept")).to_be_visible()
        expect(page.get_by_role("button", name="Accetto e continuo")).to_be_visible()
    assert db.execute("SELECT count(*) AS n FROM orders").fetchone()["n"] == 0


def prova_nessun_pacchetto_spento(nav, db):
    """«Non acquistabile online» e' il testo di riserva dei pulsanti spenti: nessuna pagina ne mostra uno."""
    page = nav.page
    with nav.controllo("/pricing", "pacchetti in vendita", "tutti i pulsanti sono accesi", "visitatore"):
        page.goto("/pricing")
        expect(page.locator("[data-paypal-submit]").first).to_be_visible()
        expect(page.locator("[data-paypal-submit]:disabled")).to_have_count(0)
        expect(page.get_by_text("Non acquistabile online")).to_have_count(0)
    for ruolo in ("cantina", "studio", "collaboratore", "admin", "business"):
        page = nav.nuovo_contesto().new_page()
        account = crea_account(db, RUOLI[ruolo])
        nav.entra(account["email"], account["parola"], page)
        page.wait_for_url(re.compile("/(app|studio|admin)"))
        with nav.controllo("/app/billing", "pacchetti in vendita", "tutti i pulsanti sono accesi", ruolo):
            page.goto("/app/billing")
            expect(page.locator("[data-paypal-submit]").first).to_be_visible()
            expect(page.locator("[data-paypal-submit]:disabled")).to_have_count(0)
            expect(page.get_by_text("Non acquistabile online")).to_have_count(0)


# ------------------------------------------------------------------ inviti


def prova_ritorno_dal_nuovo_invito(nav, db, cantina):
    page, email = nav.page, f"grafico-{cantina['codice']}@example.test"
    entra(nav, cantina)
    page.goto("/app/invitations")
    page.get_by_label("Email del destinatario").fill(email)
    page.get_by_role("button", name="Crea invito", exact=True).click()
    expect(page.locator("main .h1")).to_have_text("Invito creato")
    with nav.controllo("/app/invitations", "Centro inviti", "dal nuovo invito si torna all'elenco, con l'invito in attesa"):
        page.locator("main").get_by_role("link", name="Centro inviti", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/invitations")
        expect(page.get_by_role("heading", name="Centro inviti", exact=True)).to_be_visible()
        expect(testo_pagina(page)).to_contain_text(email)
        assert db.execute("SELECT status FROM invites WHERE invitee_email=%s", (email,)).fetchone()["status"] == "pending"


def prova_vecchia_pagina_dell_invito(nav, dsn, cantina, nuovo_studio):
    """La pagina con «Accetta con il mio account Studio» non si apre piu': allo stesso indirizzo risponde quella nuova."""
    _, link = invito_diretto(dsn, cantina, nuovo_studio(), {"can_view": True})
    page = nav.page
    with nav.controllo("/app/invite/studio/accept/…", "pagina dell'invito", "si apre la pagina nuova, senza i pulsanti vecchi", "visitatore"):
        page.goto(link)
        expect(testo_pagina(page)).to_contain_text("Sei stato invitato")
        for vecchio in ("Accetta con il mio account Studio", "Crea un nuovo account Studio", "Invito a collaborare"):
            expect(page.get_by_text(vecchio, exact=True)).to_have_count(0)


# ------------------------------------------------------------------ stato dei dati obbligatori del vino

DETTAGLIO = "Vedi il dettaglio dei controlli →"


@pytest.mark.parametrize("stato", ["bozza", "vino_completo"])
def prova_stato_dei_dati(nav, cantina, request, stato):
    """Il riquadro chiede il report di questo vino e dice le stesse cose."""
    page, numero = nav.page, request.getfixturevalue(stato)
    entra(nav, cantina)
    with nav.controllo("/app/wine/…/compliance", DETTAGLIO, f"{stato}: riquadro uguale al report, poi si apre il report"):
        with page.expect_response(lambda r: r.url == f"{BASE}/api/wines/{numero}/compliance-report") as risposta:
            page.goto(f"/app/wine/{numero}/compliance")
        assert risposta.value.status == 200
        report, riquadro = risposta.value.json(), page.locator("#qrf-score-widget")
        assert report["publishable"] == (stato == "vino_completo")
        if report["publishable"]:
            expect(riquadro).not_to_contain_text("Mancano")
        else:
            mancano = len(report["mandatory_missing"])
            assert mancano >= report["counts"]["ERROR"] > 0
            expect(riquadro).to_contain_text(f"Mancano {mancano} dati obbligatori")
            expect(page.locator(".complianceHero .complianceStatusChip.todo")).to_have_count(mancano)
        riquadro.get_by_role("link", name=DETTAGLIO, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/wine/{numero}/compliance-report")
        expect(testo_pagina(page)).to_contain_text("Report di conformità")


def prova_stato_dei_dati_non_disponibile(nav, cantina, bozza):
    page, richiesta = nav.page, f"{BASE}/api/wines/{bozza}/compliance-report"
    nav.ammetti("net::ERR_FAILED")
    entra(nav, cantina)
    page.route(richiesta, lambda r: r.abort())
    with nav.controllo("/app/wine/…/compliance", DETTAGLIO, "la richiesta si interrompe: il riquadro avvisa e il report si apre lo stesso"):
        page.goto(f"/app/wine/{bozza}/compliance")
        riquadro = page.locator("#qrf-score-widget")
        expect(riquadro).to_contain_text("Controllo non disponibile in questo momento: riprova tra poco.")
        riquadro.get_by_role("link", name=DETTAGLIO, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/wine/{bozza}/compliance-report")
        expect(testo_pagina(page)).to_contain_text("Report di conformità")


# ------------------------------------------------------------------ contenuti dei QR Link


def pubblicato(nav, db, azienda, tipo, etichetta, valori):  # noqa: F811
    """Crea il QR con questo contenuto dalle pagine dell'app e lo apre da un altro telefono."""
    page = nav.page
    entra_nel_modulo(nav, azienda)
    numero = nuovo(page, tipo)
    compila(page, valori)
    page.get_by_role("button", name=f"Usa {etichetta} e salva", exact=True).click()
    expect(page.get_by_text("Contenuto salvato")).to_be_visible()
    pubblica_link(page)
    telefono = nav.nuovo_contesto().new_page()
    indirizzo = f"{BASE}/d/{qr(db, numero)['slug']}"
    telefono.goto(indirizzo)
    return telefono, indirizzo


def prova_evento(nav, db, azienda):  # noqa: F811
    telefono, indirizzo = pubblicato(nav, db, azienda, "event", "Evento", {
        "event_title": "Cantine aperte", "event_start": "2027-05-01T10:00", "event_end": "2027-05-01T18:00",
        "event_place": "Benevento", "event_link": f"{SITO_FINTO}/iscrizioni"})
    expect(telefono.get_by_role("heading", level=1)).to_have_text("Cantine aperte")
    with nav.controllo("/d/…", "Aggiungi al calendario", "file con titolo, orari e luogo dell'evento", "visitatore"):
        nome, dati = scarica(telefono, telefono.get_by_role("link", name="Aggiungi al calendario", exact=True))
        righe = dati.decode().splitlines()
        assert nome == "evento.ics" and righe[0] == "BEGIN:VCALENDAR" and righe[-1] == "END:VCALENDAR"
        assert {"SUMMARY:Cantine aperte", "DTSTART;TZID=Europe/Rome:20270501T100000", "DTEND;TZID=Europe/Rome:20270501T180000",
                "LOCATION:Benevento", f"URL:{SITO_FINTO}/iscrizioni"} <= set(righe)
        expect(telefono).to_have_url(indirizzo)
    with nav.controllo("/d/…", "Maggiori informazioni", f"apre {SITO_FINTO}/iscrizioni", "visitatore"):
        telefono.get_by_role("link", name="Maggiori informazioni", exact=True).click()
        expect(telefono).to_have_url(f"{SITO_FINTO}/iscrizioni")
        expect(telefono.get_by_role("heading", level=1)).to_have_text("Listino /iscrizioni")


def prova_video_della_galleria(nav, db, azienda):  # noqa: F811
    telefono, indirizzo = pubblicato(nav, db, azienda, "gallery", "Galleria foto e video", {
        "gallery_title": "La sala", "gallery_video_1": f"{SITO_FINTO}/sala", "gallery_video_2": f"{SITO_FINTO}/cucina"})
    for numero, arrivo in ((1, "/sala"), (2, "/cucina")):
        with nav.controllo("/d/…", f"Guarda il video {numero}", f"apre {SITO_FINTO}{arrivo}", "visitatore"):
            telefono.goto(indirizzo)
            telefono.get_by_role("link", name=f"Guarda il video {numero}", exact=True).click()
            expect(telefono).to_have_url(f"{SITO_FINTO}{arrivo}")
            expect(telefono.get_by_role("heading", level=1)).to_have_text(f"Listino {arrivo}")


# tipo: pulsante, valore scritto dal cliente, indirizzo che si apre
PULSANTI = {
    "call": ("Chiama", "+39 0824 000000", "tel:+390824000000"),
    "whatsapp": ("WhatsApp", "+39 333 0000000", "https://wa.me/393330000000"),
    "email": ("Email", "bar@example.test", "mailto:bar@example.test"),
    "map": ("Mappa", "Via Roma 1, Benevento", "https://www.google.com/maps/search/?api=1&query=Via+Roma+1%2C+Benevento"),
    "site": ("Sito", f"{SITO_FINTO}/bar", f"{SITO_FINTO}/bar"),
    "instagram": ("Instagram", "https://www.instagram.com/barprova", "https://www.instagram.com/barprova"),
    "facebook": ("Facebook", "https://www.facebook.com/barprova", "https://www.facebook.com/barprova"),
}


def campi(*tipi):
    return {f"minipage_button_{campo}_{n}": valore for n, tipo in enumerate(tipi, 1)
            for campo, valore in (("kind", tipo), ("value", PULSANTI[tipo][1]))}


def prova_pulsanti_della_mini_pagina(nav, db, azienda):  # noqa: F811
    """La pagina accetta sei pulsanti: il settimo tipo prende poi il posto dell'ultimo, con lo stesso QR."""
    page, (*primi, ultimo) = nav.page, PULSANTI
    telefono, indirizzo = pubblicato(nav, db, azienda, "minipage", "Mini-pagina", {
        "minipage_title": "Bar Centrale", "minipage_text": "Aperti tutti i giorni", **campi(*primi)})
    siti_finti(telefono.context, "wa.me", "www.google.com", "www.instagram.com", "www.facebook.com")
    chieste = navigazioni_chieste(telefono)
    for tipo, (nome, _, arrivo) in PULSANTI.items():
        if tipo == ultimo:
            compila(page, campi(*primi[:-1], ultimo))
            page.get_by_role("button", name="Usa Mini-pagina e salva", exact=True).click()
            expect(page.get_by_text("Contenuto salvato")).to_be_visible()
        telefono.goto(indirizzo)
        expect(telefono.locator(".buttons a")).to_have_count(6)
        chieste.clear()
        if not arrivo.startswith("http"):  # il computer della CI non ha un telefono ne' una posta: basta la richiesta
            nav.ammetti(f"richiesta esterna non riuscita: {arrivo}")
        with nav.controllo("/d/…", nome, f"apre {arrivo}", "visitatore"):
            telefono.get_by_role("link", name=nome, exact=True).click()
            assert attendi(telefono, lambda: list(chieste), "il browser non ha chiesto nulla") == [arrivo]
            expect(telefono).to_have_url(arrivo if arrivo.startswith("http") else indirizzo)
    with nav.controllo("/d/…", "Segnala contenuto", "dalla mini-pagina si apre la segnalazione di quel QR", "visitatore"):
        telefono.goto(indirizzo)
        telefono.locator("footer").get_by_role("link", name="Segnala contenuto", exact=True).click()
        expect(telefono).to_have_url(indirizzo.replace("/d/", "/segnala/"))
        expect(telefono.get_by_role("heading", level=1)).to_have_text("Segnala un contenuto")
        expect(telefono.get_by_text(indirizzo.rsplit("/", 1)[1])).to_be_visible()
