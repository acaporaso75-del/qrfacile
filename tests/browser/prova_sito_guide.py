"""Area sito, quarta parte: le guide pubbliche in sei lingue."""
from __future__ import annotations

from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from ambiente import BASE
from playwright.sync_api import expect
from sito import ARRIVI, collegamenti, controlla_contenuto, nomi, posta_ammessa, premi

pytestmark = pytest.mark.area("sito_guide")

# lingua: nome, "tutte le guide", esempio, contatto, prezzi Wine
TESTI = {
    "it": ("Italiano", "Tutte le guide", "Esempio in italiano →", "Contatta Enolab ↗", "Prezzi Wine"),
    "en": ("English", "All guides", "Example in Italian →", "Contact Enolab ↗", "Wine pricing"),
    "fr": ("Français", "Tous les guides", "Exemple en italien →", "Contacter Enolab ↗", "Tarifs Wine"),
    "de": ("Deutsch", "Alle Anleitungen", "Beispiel auf Italienisch →", "Enolab kontaktieren ↗", "Wine-Preise"),
    "es": ("Español", "Todas las guías", "Ejemplo en italiano →", "Contactar con Enolab ↗", "Precios de Wine"),
    "pt": ("Português", "Todos os guias", "Exemplo em italiano →", "Falar com a Enolab ↗", "Preços do Wine"),
}
LINGUE = list(TESTI)
# modulo: per ogni lingua, nell'ordine di LINGUE, indirizzo e titolo
GUIDE = {
    "wine": (("etichette-vino", "Etichette digitali per il vino"), ("wine-labels", "Digital wine labels with QR codes"),
             ("etiquettes-vin", "Étiquettes numériques pour le vin"), ("weinetiketten", "Digitale Weinetiketten mit QR-Code"),
             ("etiquetas-vino", "Etiquetas digitales para vino con QR"), ("rotulos-vinho", "Rótulos digitais de vinho com código QR")),
    "link": (("catalogo", "QR dinamico per cataloghi"), ("catalogue", "Dynamic QR codes for catalogues"),
             ("catalogue", "Code QR dynamique pour catalogue"), ("katalog", "Dynamische QR-Codes für Kataloge"),
             ("catalogo", "QR dinámico para catálogos"), ("catalogo", "Código QR dinâmico para catálogos")),
    "marketing": (("coupon", "Coupon e promozioni con QR"), ("coupons", "QR coupons and promotions"),
                  ("promotions", "Bons de réduction et promotions par QR"), ("gutscheine", "QR-Gutscheine und Aktionen"),
                  ("cupones", "Cupones y promociones con QR"), ("promocoes", "Promoções e cupões com código QR")),
    "vcard": (("biglietti", "SmartCard, biglietto da visita digitale"), ("business-cards", "SmartCard digital business cards"),
              ("cartes-de-visite", "Carte de visite numérique SmartCard"), ("visitenkarten", "Digitale Visitenkarte mit SmartCard"),
              ("tarjetas", "Tarjeta de presentación digital SmartCard"), ("cartoes", "Cartão de visita digital SmartCard")),
    "menu": (("menu", "Menù digitale con QR per ristoranti"), ("menu", "Digital QR menus for restaurants"),
             ("menu", "Menu numérique par QR pour restaurants"), ("speisekarte", "Digitale Speisekarte per QR-Code"),
             ("menu", "Menú digital con QR para restaurantes"), ("menu", "Menu digital com QR para restaurantes")),
    "events": (("eventi", "Programma eventi tramite QR"), ("events", "Event schedules via QR code"),
               ("evenements", "Programme d’événement par QR"), ("veranstaltungen", "Veranstaltungsprogramm per QR-Code"),
               ("eventos", "Programa de eventos mediante QR"), ("eventos", "Programa de eventos por código QR")),
    "warehouse": (("magazzino", "QR per scaffali e magazzino"), ("warehouse", "QR codes for warehouse shelves"),
                  ("entrepot", "Codes QR pour rayonnages en entrepôt"), ("lager", "QR-Codes für Lagerregale"),
                  ("almacen", "Códigos QR para estanterías de almacén"), ("armazem", "Códigos QR para prateleiras de armazém")),
    "quiz": (("quiz", "Quiz interattivi con QR"), ("quiz", "Interactive QR quizzes"), ("quiz", "Quiz interactif par QR"),
             ("quiz", "Interaktives Quiz per QR-Code"), ("quiz", "Cuestionarios interactivos con QR"), ("quiz", "Questionários interativos com QR")),
}


def guida(lingua, modulo):
    return f"/guides/{lingua}/{GUIDE[modulo][LINGUE.index(lingua)][0]}"


ARRIVI_QUI = {**ARRIVI, **{guida(l, m): (f"{GUIDE[m][i][1]} | QRFacile", GUIDE[m][i][1]) for m in GUIDE for i, l in enumerate(LINGUE)}}


def comuni(lingua, modulo=None):
    lingue = {TESTI[l][0]: guida(l, modulo) if modulo else f"/guides/{l}" for l in LINGUE}
    return {"QRFacile": "/", **lingue, TESTI[lingua][1]: f"/guides/{lingua}", TESTI[lingua][3]: "mailto",
            "Privacy (IT)": "/privacy", "Termini (IT)": "/terms", "Supporto (IT)": "/support"}


def e_un_contatto(collegamento, lingua, modulo):
    """Il collegamento di posta e' ben formato: indirizzo di Enolab e oggetto con modulo e lingua."""
    parti = urlsplit(collegamento.get_attribute("href"))
    assert (parti.scheme, unquote(parti.path)) == ("mailto", "info@enolab.it")
    assert parse_qs(parti.query)["subject"] == [f"QRFacile {modulo or 'B2B'} {lingua}"]


@pytest.mark.parametrize("lingua", LINGUE)
def prova_indice(nav, lingua):
    page, pagina, attese = nav.page, f"/guides/{lingua}", comuni(lingua)
    posta_ammessa(nav)
    page.goto(pagina)
    trovati = nomi(page)
    schede = {n: guida(lingua, m) for m in GUIDE for n in trovati if n.startswith(GUIDE[m][LINGUE.index(lingua)][1] + " ")}
    assert len(schede) == len(GUIDE), "manca la scheda di un modulo"
    attese |= schede
    assert set(trovati) == set(attese), f"collegamenti diversi: {set(trovati) ^ set(attese)}"
    for indice, nome in enumerate(trovati):
        arrivo = attese[nome]
        with nav.controllo(pagina, nome, f"apre {arrivo}", "visitatore"):
            page.goto(pagina)
            collegamento = collegamenti(page).nth(indice)
            premi(page, collegamento)
            if arrivo == "mailto":
                e_un_contatto(collegamento, lingua, None)
                arrivo = pagina
            expect(page).to_have_url(BASE + arrivo)
            controlla_contenuto(page, arrivo, ARRIVI_QUI)
            if arrivo.startswith("/guides/"):
                expect(page.locator("html")).to_have_attribute("lang", arrivo.split("/")[2])


@pytest.mark.parametrize("modulo", GUIDE)
@pytest.mark.parametrize("lingua", LINGUE)
def prova_guida(nav, lingua, modulo):
    """Contenuto di ogni guida: esempio, elenco, contatto, prezzi e la stessa guida nella lingua successiva.

    Testata e piede sono gli stessi per tutte: si premono per intero nell'indice di ogni lingua e nella guida Wine.
    """
    page, pagina, attese = nav.page, guida(lingua, modulo), comuni(lingua, modulo)
    attese[TESTI[lingua][2]] = f"/static/scopri/{modulo}.html"
    if modulo == "wine":
        attese[TESTI[lingua][4]] = "/pricing"
    posta_ammessa(nav)
    page.goto(pagina)
    controlla_contenuto(page, pagina, ARRIVI_QUI)
    trovati = nomi(page)
    assert set(trovati) == set(attese), f"collegamenti diversi: {set(trovati) ^ set(attese)}"
    successiva = TESTI[LINGUE[(LINGUE.index(lingua) + 1) % len(LINGUE)]][0]
    da_premere = {successiva, *TESTI[lingua][1:]}
    for indice, nome in enumerate(trovati):
        if modulo != "wine" and nome not in da_premere:
            continue
        arrivo = attese[nome]
        with nav.controllo(pagina, nome, f"apre {arrivo}", "visitatore"):
            page.goto(pagina)
            collegamento = collegamenti(page).nth(indice)
            premi(page, collegamento)
            if arrivo == "mailto":
                e_un_contatto(collegamento, lingua, modulo)
                arrivo = pagina
            expect(page).to_have_url(BASE + arrivo)
            controlla_contenuto(page, arrivo, ARRIVI_QUI)
