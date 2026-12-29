"""Percorsi scritti senza comandi riservati a Chromium: valgono allo stesso modo con Firefox e WebKit.

Affiancano, senza sostituirle, le prove che usano il doppio clic con rete lenta (comandi di Chromium), il riquadro
dell'anteprima caricato solo quando si avvicina allo schermo e i contatti che aprono telefono e posta.
"""
from __future__ import annotations

import html
import http.client
import json
import re

import pytest
from aiuti_collaboratore import collaboratore  # noqa: F401 - fixture
from aiuti_etichette import entra, prepara  # noqa: F401 - prepara e' una fixture
from ambiente import BASE, PORTA, USCITA
from biglietti_comuni import ELENCO, SCHEDA, accedi, biglietti, biglietto, crea_biglietto, immagine, siti_finti
from playwright.sync_api import expect
from prova_biglietti import BOZZA, NUOVO, PUBBLICA, riempi, salvato
from prova_biglietti_pubblici import CONTATTI
from prova_collaboratore import diritti, invita, stato_invito
from prova_etichette import tabella_storico  # noqa: F401 - fixture automatica
from prova_g6_voci_salto import DATI_VINO, SALTO, solo_sezione

pytestmark = pytest.mark.area("g8_motori")


def due_invii(page, pulsante, percorso):
    """Doppio clic con due invii arrivati davvero all'app prima che la pagina riceva una risposta.

    La richiesta del browser passa all'app cosi' com'e', fuori dal browser: i cookie della prima risposta non devono
    arrivargli prima del secondo clic. Alla fine riceve la seconda risposta. Un rimando diventa una pagina che porta
    allo stesso indirizzo, perche' WebKit non accetta rimandi da una rotta di Playwright.
    """
    arrivate = []

    def trattieni(rotta):
        richiesta = rotta.request
        collegamento = http.client.HTTPConnection("127.0.0.1", PORTA, timeout=20)
        intestazioni = {k: v for k, v in richiesta.all_headers().items() if not k.startswith(":") and k.lower() != "content-length"}
        collegamento.request("POST", percorso, body=richiesta.post_data_buffer, headers=intestazioni)
        risposta = collegamento.getresponse()
        arrivate.append((rotta, risposta, risposta.read()))
        collegamento.close()

    page.route(BASE + percorso, lambda r: trattieni(r) if r.request.method == "POST" else r.continue_())
    riquadro = pulsante.bounding_box()
    if riquadro["y"] + riquadro["height"] > page.viewport_size["height"] or riquadro["y"] < 0:
        pulsante.scroll_into_view_if_needed()
        riquadro = pulsante.bounding_box()
    punto = riquadro["x"] + riquadro["width"] / 2, riquadro["y"] + riquadro["height"] / 2
    for numero in (1, 2):
        page.mouse.click(*punto)
        for _ in range(100):
            if len(arrivate) == numero:
                break
            page.wait_for_timeout(100)
        assert len(arrivate) == numero, f"invio {numero} del doppio clic non arrivato all'app"
    stati = [risposta.status for _, risposta, _ in arrivate]
    assert all(stato in (200, 303) for stato in stati), stati
    rotta, risposta, corpo = arrivate[-1]
    cookie = "\n".join(risposta.headers.get_all("set-cookie") or [])
    if risposta.status == 303:
        verso = html.escape(risposta.headers["location"], quote=True)
        corpo = f'<!doctype html><meta http-equiv="refresh" content="0;url={verso}">'.encode()
    rotta.fulfill(status=200, body=corpo, headers={"content-type": "text/html; charset=utf-8"} | ({"set-cookie": cookie} if cookie else {}))


def prova_g8_doppio_clic_su_un_biglietto_nuovo(nav, db, cantina):
    page = nav.page
    accedi(nav, cantina)
    page.goto(NUOVO)
    with nav.controllo(NUOVO, BOZZA, "due invii arrivati: un solo biglietto"):
        riempi(page, first_name="Ada", last_name="Prova")
        due_invii(page, page.get_by_role("button", name=BOZZA, exact=True), NUOVO)
        salvato(page)
        assert len(biglietti(db, cantina)) == 1


@pytest.mark.parametrize("pulsante", [BOZZA, PUBBLICA])
def prova_g8_doppio_clic_su_un_biglietto_salvato(nav, db, cantina, pulsante):
    page, slug = nav.page, crea_biglietto(db, cantina)
    accedi(nav, cantina)
    page.goto(f"{ELENCO}/{slug}")
    with nav.controllo(SCHEDA, pulsante, "due invii arrivati: salvato, si resta sulla scheda"):
        riempi(page, first_name="Bea")
        due_invii(page, page.get_by_role("button", name=pulsante, exact=True), f"{ELENCO}/{slug}")
        expect(page).to_have_url(f"{BASE}{ELENCO}/{slug}")
        expect(page.get_by_label("Nome", exact=True)).to_have_value("Bea")
        assert biglietto(db, slug)["published" if pulsante == PUBBLICA else "draft"]["first_name"] == "Bea"


def prova_g8_doppio_clic_su_accetta_invito(nav, db, cantina, collaboratore):  # noqa: F811
    link = invita(nav, cantina, collaboratore["email"], "graphic")
    interno = nav.altro_accesso(collaboratore)
    interno.goto(link)
    with nav.controllo("/app/invite/…/accept/…", "Accetta invito", "due invii arrivati: collegato una volta sola", "collaboratore",
                       destinazione="/app/invite/decide"):
        due_invii(interno, interno.get_by_role("button", name="Accetta invito", exact=True), "/app/invite/decide")
        expect(interno.get_by_text("Invito accettato correttamente")).to_be_visible()
        assert stato_invito(db, collaboratore["email"]) == "accepted"
        assert diritti(db, cantina, collaboratore) == (True, True, False)


def prova_g8_anteprima_arrivando_al_riquadro(nav, db, cantina):
    """Il riquadro si carica quando ci si arriva scorrendo, come fa una persona."""
    page = nav.page
    slug = crea_biglietto(db, cantina, photo=immagine("#d9c3ae", formato="JPEG"))
    accedi(nav, cantina)
    page.goto(f"{ELENCO}/{slug}")
    with nav.controllo(SCHEDA, "Anteprima smartphone della bozza", "scorrendo fino al riquadro si vedono nome e fotografia"):
        page.locator("iframe.device").scroll_into_view_if_needed()
        dentro = page.frame_locator("iframe.device")
        expect(dentro.get_by_role("heading", level=1)).to_have_text("Ada Prova")
        foto = dentro.locator("img.portrait")
        foto.scroll_into_view_if_needed()
        expect(foto).to_be_visible()
        assert foto.evaluate("e => e.complete && e.naturalWidth > 0")


@pytest.mark.parametrize("lingua", ["it", "en"])
def prova_g8_contatti_del_biglietto_pubblico(nav, db, cantina, lingua):
    """Telefono e posta: si controlla l'indirizzo premuto, perche' non ogni motore segnala la richiesta non riuscita."""
    page, slug = nav.page, crea_biglietto(db, cantina)
    siti_finti(page)
    partenza = f"{BASE}/c/{slug}?lang={lingua}"
    page.goto(partenza)
    for italiano, inglese, destinazione in CONTATTI:
        nome = italiano if lingua == "it" else inglese
        with nav.controllo("/c/…", nome, f"{lingua}: apre {destinazione}", "visitatore"):
            elemento = page.get_by_role("link", name=nome, exact=True)
            expect(elemento).to_have_attribute("href", destinazione)
            prima = len(nav.clic)
            if destinazione.startswith("https:"):
                elemento.click()
                expect(page).to_have_url(destinazione)
                page.go_back()
            else:
                nav.ammetti(f"richiesta esterna non riuscita: {destinazione}")
                elemento.click()
            expect(page).to_have_url(partenza)
            assert [c["schema"] for c in nav.clic[prima:]] == [destinazione.split(":")[0]]


def prova_g8_salto_dopo_una_sezione_scelta_da_tastiera(nav, cantina, prepara):  # noqa: F811
    """Come la prova gemella di g6_voci_salto, ma la sezione si sceglie con le frecce: il fuoco parte dal suo pulsante."""
    page, w = nav.page, prepara("foto")["w"]
    entra(nav, cantina)
    page.goto(f"/app/wine/{w}/compliance")
    page.locator("#tab-ingredients").focus()
    for _ in range(2):
        page.keyboard.press("ArrowRight")
    expect(page.locator("#tab-recycling")).to_be_focused()
    solo_sezione(page, "recycling")
    with nav.controllo(DATI_VINO, SALTO, "da sola tastiera: il fuoco va sul contenuto e la sezione resta aperta", "cantina", "#main-content"):
        passi = []
        for _ in range(60):
            page.keyboard.press("Shift+Tab")
            passi.append(page.evaluate("(e => e.id || e.className || e.localName)(document.activeElement)"))
            if passi[-1] == "skipLink":
                break
        assert passi[-1] == "skipLink", f"fuoco: {passi}"
        page.keyboard.press("Enter")
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/compliance#main-content$"))
        expect(page.locator("main#main-content.content")).to_be_focused()
        solo_sezione(page, "recycling")


@pytest.mark.parametrize("caso", ["vuoto", "con-span", "con-span-e-scorrimento"])
def prova_g8_esperimento_fuoco(nav, caso):
    """Provvisoria: pagina senza codice dell'app, per capire se dopo un clic Maiusc+Tab resta fermo per colpa del motore."""
    dentro = "Due" if caso == "vuoto" else "<span>Due</span>"
    scorri = "this.scrollIntoView({behavior:'smooth',block:'start'})" if "scorrimento" in caso else ""
    page = nav.page
    page.goto("/login")
    page.set_content(f"""<a id=uno href=#x>Uno</a><button type=button id=due onclick="{scorri}">{dentro}</button>
                         <a id=tre href=#y>Tre</a><div style="height:3000px"></div>""")
    esito = {}
    for tasto in ("Shift+Tab", "Tab"):
        page.locator("#due").click()
        passi = [page.evaluate("document.activeElement.id")]
        for _ in range(3):
            page.keyboard.press(tasto)
            passi.append(page.evaluate("document.activeElement.id"))
        esito[tasto] = passi
    (USCITA / f"fuoco-{caso}-{nav.vista}.json").write_text(json.dumps(esito), encoding="utf-8")
