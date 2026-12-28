"""Dati e passi comuni alle prove di biglietti e SmartCard: persone, immagini e siti tutti inventati."""
from __future__ import annotations

import io
import json
import re
import secrets
import time

from ambiente import BASE, USCITA
from PIL import Image, ImageDraw
from playwright.sync_api import expect

DOMINIO = "https://biglietti.example.test"
SITI = "https://siti.example.test"
ELENCO = "/app/business-cards"
SCHEDA = "/app/business-cards/…"
PERSONA = {
    "first_name": "Ada", "last_name": "Prova", "job_title": "Enologa", "job_title_en": "Winemaker",
    "company": "Cantina Finta", "mobile": "+393330000001", "whatsapp": "+393330000002", "office_phone": "+390820000003",
    "direct_email": "ada@example.test", "office_email": "ufficio@example.test",
    "website": f"{SITI}/sito", "shop": f"{SITI}/shop", "maps": f"{SITI}/mappa",
    "linkedin": f"{SITI}/linkedin", "social": f"{SITI}/social",
    "division1": "Vigneti", "division1_url": f"{SITI}/vigneti", "division2": "Accoglienza", "division2_url": f"{SITI}/accoglienza",
    "address": "Via Inventata 1", "postal_code": "00000", "city": "Borgo", "country": "Italia",
    "description": "Vini di prova", "description_en": "Test wines", "accent": "#126052",
}


def immagine(colore, misura=(780, 520), formato="PNG"):
    """Immagine chiara e quasi uniforme, con un segno: basta a riconoscerla e non disturba il QR."""
    figura = Image.new("RGB", misura, colore)
    ImageDraw.Draw(figura).ellipse((misura[0] // 2 - 60, 40, misura[0] // 2 + 60, 160), fill="#7a5a48")
    uscita = io.BytesIO()
    figura.save(uscita, formato)
    return uscita.getvalue()


def dati(**cambi):
    from qrfacile_app.business_card import clean_profile, image_data

    immagini = {k: image_data(cambi.pop(k)) for k in ("logo", "photo") if k in cambi}
    return clean_profile({**PERSONA, **cambi}) | immagini


def crea_biglietto(db, account, *, pubblicato=True, **cambi):
    """Biglietto gia' salvato, per le prove che non partono dalla creazione."""
    slug, contenuto = secrets.token_hex(12), json.dumps(dati(**cambi))
    db.execute(
        """INSERT INTO business_cards (slug, owner_user_id, draft, published, published_at)
           VALUES (%s,%s,%s::jsonb,%s::jsonb,CASE WHEN %s THEN now() END)""",
        (slug, account["id"], contenuto, contenuto if pubblicato else None, pubblicato))
    return slug


def biglietto(db, slug):
    return db.execute("SELECT * FROM business_cards WHERE slug=%s", (slug,)).fetchone()


def biglietti(db, account):
    return db.execute("SELECT * FROM business_cards WHERE owner_user_id=%s ORDER BY updated_at", (account["id"],)).fetchall()


def accedi(nav, account):
    nav.entra(account["email"], account["parola"])
    expect(nav.page).to_have_url(re.compile("/(app|studio)"))


def doppio_invio(page, pulsante, percorso):
    """Doppio clic con due invii veri: il secondo clic parte solo quando il primo invio e' arrivato all'app.

    Le risposte sono in ritardo, quindi la pagina non e' ancora cambiata. Con due clic a distanza fissa, invece,
    il secondo poteva annullare il primo prima che arrivasse. Il registro dell'app conferma i due arrivi.
    """
    def arrivati():
        return (USCITA / "app.log").read_text(encoding="utf-8", errors="replace").count(f'"POST {percorso} ')

    def ritardo(millisecondi):
        rete.send("Network.emulateNetworkConditions", {"offline": False, "downloadThroughput": -1, "uploadThroughput": -1, "latency": millisecondi})

    prima = arrivati()
    rete = page.context.new_cdp_session(page)
    rete.send("Network.enable")
    ritardo(5000)
    try:
        pulsante.hover()
        riquadro = pulsante.bounding_box()
        punto = {"x": riquadro["x"] + riquadro["width"] / 2, "y": riquadro["y"] + riquadro["height"] / 2}
        for numero in (1, 2):
            # Fra i due clic non si usano i comandi di Playwright: Locator.click aspetta la pagina nuova e la
            # traccia fotografa la pagina a ogni comando, fermandosi per secondi se c'e' un riquadro incorporato.
            for tipo in ("mousePressed", "mouseReleased"):
                rete.send("Input.dispatchMouseEvent", {"type": tipo, **punto, "button": "left", "clickCount": numero})
            scadenza = time.monotonic() + 10
            while arrivati() - prima < numero and time.monotonic() < scadenza:
                time.sleep(0.02)
            assert arrivati() - prima == numero, f"invio {numero} del doppio clic non arrivato all'app"
    finally:
        ritardo(0)  # le risposte in attesa passano subito


def siti_finti(page):
    """I siti esterni rispondono in locale; il dominio dei biglietti mostra la pagina vera dell'app."""
    def rispondi(route):
        url = route.request.url
        if url.startswith(DOMINIO + "/"):
            route.fulfill(response=page.request.get(BASE + url.removeprefix(DOMINIO)))
        else:
            route.fulfill(content_type="text/html; charset=utf-8",
                          body=f"<!doctype html><title>Sito finto</title><link rel=icon href='data:,'><h1>{url}</h1>")
    page.route(re.compile(r"^https://(wa\.me|(biglietti|siti)\.example\.test)/"), rispondi)


def stato_pubblico(page, slug):
    """Codice HTTP della pagina pubblica, letto da chi non ha fatto accesso."""
    return page.request.get(f"{BASE}/c/{slug}").status
