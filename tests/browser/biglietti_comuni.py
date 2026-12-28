"""Dati e passi comuni alle prove di biglietti e SmartCard: persone, immagini e siti tutti inventati."""
from __future__ import annotations

import io
import json
import re
import secrets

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
    """Due clic e due invii veri: la risposta al primo resta ferma nel browser finche' l'app non riceve il secondo.

    Con la sola rete lenta il secondo clic poteva annullare il primo invio prima che partisse, o arrivare a pagina
    gia' cambiata. Qui il secondo clic parte solo dopo che l'app ha risposto al primo, e la pagina non puo' ancora cambiare.
    Il registro dell'app conferma che i due invii sono arrivati: senza questo controllo la prova non dice nulla.
    """
    def arrivati():
        return (USCITA / "app.log").read_text(encoding="utf-8", errors="replace").count(f'"POST {percorso} ')

    def attendi(quanti):
        for _ in range(100):
            if len(ferme) >= quanti and arrivati() - prima >= quanti:
                break
            page.wait_for_timeout(50)
        assert (len(ferme), arrivati() - prima) == (quanti, quanti), f"invio {quanti} del doppio clic non arrivato all'app"

    prima, ferme = arrivati(), []
    rete = page.context.new_cdp_session(page)
    rete.on("Fetch.requestPaused", lambda e: ferme.append(e["requestId"]) if e["request"]["method"] == "POST"
            else rete.send("Fetch.continueRequest", {"requestId": e["requestId"]}))
    rete.send("Fetch.enable", {"patterns": [{"urlPattern": BASE + percorso, "requestStage": "Response"}]})
    try:
        # Il mouse e non Locator.click: quello aspetterebbe la pagina nuova, che qui e' trattenuta apposta.
        pulsante.hover()
        for numero in (1, 2):
            page.mouse.down(click_count=numero)
            page.mouse.up(click_count=numero)
            attendi(numero)
    finally:
        rete.send("Fetch.disable")  # lascia passare le risposte trattenute
    rete.detach()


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
