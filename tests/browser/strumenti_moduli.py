"""Funzioni comuni alle prove dei moduli: interruttori, immagini, siti esterni finti, larghezza della pagina."""
from __future__ import annotations

import io
import re
from contextlib import contextmanager
from html import escape

import psycopg
from ambiente import BASE, VISTE
from PIL import Image, ImageDraw
from playwright.sync_api import expect


def accendi(dsn, *moduli):
    """I moduli nascono spenti: qui si accendono come farebbe l'amministratore."""
    with psycopg.connect(dsn, autocommit=True) as db:
        for modulo in moduli:
            assert db.execute("UPDATE module_switches SET enabled=TRUE WHERE key=%s", (modulo,)).rowcount == 1


def riga(db, numero):
    return db.execute("SELECT * FROM qr_items WHERE id=%s", (numero,)).fetchone()


def righe(db, account, modulo):
    return db.execute(
        "SELECT * FROM qr_items WHERE owner_user_id=%s AND module=%s ORDER BY id", (account["id"], modulo)
    ).fetchall()


def compila(page, valori):
    """Riempie i campi per nome, come sono nel modulo; apre i riquadri che li nascondono."""
    for nome, valore in valori.items():
        campo = page.locator(f'[name="{nome}"]')
        # .all() non attende: se la pagina si sta ancora caricando e il campo non c'e', non troverebbe riquadri.
        campo.wait_for(state="attached")
        # Tutti i riquadri, dal piu' esterno: l'elenco non cambia mentre si aprono.
        for riquadro in campo.locator("xpath=ancestor::details").all():
            if riquadro.get_attribute("open") is None:
                riquadro.locator("xpath=./summary").click()
                expect(riquadro).to_have_attribute("open", "")
        if campo.evaluate("e => e.tagName") == "SELECT":
            campo.select_option(valore)
        else:
            campo.fill(valore)


def larghezza_in_piu(nav, page):
    """Pixel che escono dallo schermo in orizzontale: deve essere 0."""
    return max(0, page.evaluate("document.documentElement.scrollWidth") - VISTE[nav.vista]["viewport"]["width"])


def immagine(formato="PNG", misura=(600, 600), colore="#7a9e8f", scritta=""):
    figura = Image.new("RGB", misura, colore)
    if scritta:
        ImageDraw.Draw(figura).text((20, 20), scritta, fill="black")
    dati = io.BytesIO()
    figura.save(dati, formato)
    return dati.getvalue()


def siti_finti(contesto, *domini):
    """Risponde al posto dei siti esterni: nessuna richiesta esce dalla CI."""
    def risponde(route):
        route.fulfill(content_type="text/html; charset=utf-8", body=(
            "<!doctype html><html lang=it><title>Sito finto</title><link rel=icon href='data:,'>"
            f"<h1>{escape(route.request.url)}</h1></html>"))

    contesto.route(re.compile("^https://(" + "|".join(map(re.escape, domini)) + ")/"), risponde)


def indirizzo_pubblico(contesto, pubblico):
    """L'indirizzo pubblico https stampato nei QR porta all'app avviata in locale."""
    def inoltra(route):
        route.fulfill(response=route.fetch(url=route.request.url.replace(pubblico, BASE, 1)))

    contesto.route(re.compile("^" + re.escape(pubblico) + "/"), inoltra)


def navigazioni_chieste(page):
    """Indirizzi chiesti al browser dai clic, anche tel: e mailto: che non aprono una pagina."""
    chieste = []
    sessione = page.context.new_cdp_session(page)
    sessione.send("Page.enable")
    sessione.on("Page.frameRequestedNavigation", lambda evento: chieste.append(evento["url"]))
    return chieste


@contextmanager
def rete_lenta(page, millisecondi=700):
    """Le risposte arrivano in ritardo, come con un telefono che prende poco: il server riceve comunque subito."""
    sessione = page.context.new_cdp_session(page)
    sessione.send("Network.enable")

    def ritardo(latenza):
        sessione.send("Network.emulateNetworkConditions",
                      {"offline": False, "latency": latenza, "downloadThroughput": -1, "uploadThroughput": -1})

    ritardo(millisecondi)
    try:
        yield
    finally:
        ritardo(0)


def attendi(page, condizione, per="condizione non raggiunta"):
    for _ in range(50):
        valore = condizione()
        if valore:
            return valore
        page.wait_for_timeout(100)
    raise AssertionError(per)
