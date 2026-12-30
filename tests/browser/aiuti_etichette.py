"""Aiuti delle aree vino, etichette, inviti, tipografia e stampa GS1: stati di partenza, clic e file."""
from __future__ import annotations

import re
import time
from contextlib import contextmanager

import pytest
from ambiente import VINO, crea_account
from PIL import Image
from playwright.sync_api import Error as ErrorePlaywright
from playwright.sync_api import expect
from strumenti import menu_dal_telefono, pulsante_uscita, vino

# Un testo proprio di ogni pagina di arrivo: l'indirizzo da solo non dimostra che sia quella giusta.
MENU, CREDITI, RICERCA = "Centro Moduli", "Nuovi crediti QR vino senza scadenza", "Ricerca etichette"
PRIMO_VINO, CRUSCOTTO = "Il tuo primo vino", "Etichette e lotti"
NUOVO_VINO, NUOVO_LOTTO = "I lotti verranno creati dopo", "Creandolo ottieni subito il QR definitivo"
NUOVA_ETICHETTA, NUOVO_LINK = "Lotto di riferimento", "Crea un QR per un link"
SCHEDA, FOTO, DATI = "Scheda lotto vino", "Carica le immagini dell’etichetta", "Compila ingredienti, allergeni"
CONTROLLO, FINE, EXPORT = "Controllo finale dell’etichetta", "Etichetta pubblicata correttamente", "QR pronto per stampa"
AREA_STUDIO = "Le cantine con cui lavori, le etichette che ti hanno assegnato e i tuoi inviti"
PIANO, STORICO_VERIFICHE, REPORT = "Piano operativo ordinato", "Storico verifiche di conformità", "Report di conformità"
ANTEPRIMA, STUDI = "QR definitivo", "Invita uno studio"
# Controllo finale di una bozza vuota: i valori nutrizionali sono una riga sola, che dice quali campi mancano.
RIGA_NUTRIZIONE = (
    "Valori nutrizionali — Da completare: energia kJ, energia kcal, grassi, acidi grassi saturi, carboidrati, zuccheri, proteine, sale.")
ETICHETTA, ASSEGNA, STORICO = "Chi lavora su questa etichetta?", "Studio o collaboratore assegnato", "Storico etichetta"


class Errori:
    """Una voce sbagliata non nasconde le altre: la prova fallisce alla fine, con l'elenco completo."""

    def __init__(self) -> None:
        self.trovati: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, tipo, _errore, _traccia):
        if tipo is None:
            assert not self.trovati, f"{len(self.trovati)} voci fallite\n" + "\n---\n".join(self.trovati)
        return False

    @contextmanager
    def voce(self, nome: str):
        try:
            yield
        except (AssertionError, ErrorePlaywright) as errore:
            self.trovati.append(f"{nome}: {str(errore).strip()[:700]}")


def entra(nav, account: dict) -> None:
    nav.page.set_default_timeout(8_000)
    nav.entra(account["email"], account["parola"])
    expect(nav.page).not_to_have_url(re.compile("/login"))


def collegamento_a(page, elemento: str, href: str, dove: str = "main"):
    """Il link con questo testo e questa destinazione, aprendo il riquadro chiuso che lo contiene.

    L'uscita non e' un link: per "/logout" vale il pulsante del suo modulo."""
    if href == "/logout":
        return pulsante_uscita(page, elemento, dove)
    link = page.locator(f'{dove} a[href="{href}"]').and_(
        page.get_by_role("link", name=elemento, exact=True, include_hidden=True)).first
    expect(link, f"manca il link «{elemento}» verso {href}").to_be_attached()
    if link.evaluate("e => !!e.closest('details:not([open])')"):
        link.locator("xpath=ancestor::details[not(@open)][1]/summary").click()
    if elemento == "Menu" and href == "/app/start" and not link.is_visible():
        dal_menu = menu_dal_telefono(page)
        assert dal_menu, "«Menu» e' nascosto e non c'e' il salto al menu"
        expect(dal_menu).to_have_attribute("href", href)
        return dal_menu
    return link


def segui(page, link):
    """Preme il link e restituisce la scheda in cui si apre la destinazione."""
    if link.get_attribute("target") == "_blank":
        with page.context.expect_page() as attesa:
            link.click()
        attesa.value.wait_for_load_state()
        return attesa.value
    link.click()
    return page


def arrivo(href: str, atteso: str = "") -> re.Pattern:
    """Indirizzo di arrivo: quello del link, oppure quello indicato quando c'e' un reindirizzamento."""
    percorso = atteso or href
    return re.compile(re.escape(percorso) + ("$" if "#" in percorso or "?" in percorso else r"(\?.*)?$"))


def testo_pagina(scheda):
    return scheda.locator("body")


def foto(cartella, db, wine_id: int, lato: str = "front", colore: str = "#7a1230") -> None:
    """Foto gia' caricata: file veri nella cartella dell'app e riga nel database."""
    relativa = f"wine_assets/{wine_id}/{lato}"
    (cartella / relativa).mkdir(parents=True, exist_ok=True)
    for nome, formato in (("original.png", "PNG"), ("optimized.jpg", "JPEG"), ("thumb.webp", "WEBP")):
        Image.new("RGB", (300, 400), colore).save(cartella / relativa / nome, formato)
    db.execute(
        """INSERT INTO wine_assets (wine_id, kind, img_original, img_optimized, img_thumb, updated_at)
           VALUES (%s,%s,%s,%s,%s,%s)""",
        (wine_id, lato, *(f"{relativa}/{n}" for n in ("original.png", "optimized.jpg", "thumb.webp")), int(time.time())))


def crea_etichetta(db, cantina: dict, wine_id: int, tipo: str = "front") -> int:
    return db.execute(
        """INSERT INTO wine_labels (wine_id, winery_id, qr_item_id, label_type, created_at, updated_at)
           VALUES (%s,%s,%s,%s,1,1) RETURNING id""",
        (wine_id, cantina["cantina_id"], vino(db, wine_id)["qr_item_id"], tipo)).fetchone()["id"]


def crea_vino(db, cantina: dict, nome: str = VINO) -> int:
    return db.execute("INSERT INTO wines_master (winery_id, name, created_at, updated_at) VALUES (%s,%s,1,1) RETURNING id",
                      (cantina["cantina_id"], nome)).fetchone()["id"]


def collega(db, cantina: dict, studio: dict, *, modifica: bool = True) -> None:
    db.execute("""INSERT INTO studio_clients (studio_user_id, winery_id, can_view, can_edit, can_create, created_at)
                  VALUES (%s,%s,TRUE,%s,FALSE,1)""", (studio["id"], cantina["cantina_id"], modifica))


def assegna(db, etichetta: int, studio: dict, *, export: bool = False) -> None:
    db.execute("""INSERT INTO label_collaborators (wine_label_id, collaborator_user_id, role, can_view, can_edit, can_media, can_export)
                  VALUES (%s,%s,'studio',TRUE,TRUE,TRUE,%s)""", (etichetta, studio["id"], export))


def assegnato(db, etichetta: int):
    """(studio, permesso di modifica, permesso di export) dell'assegnazione attiva, oppure None."""
    riga = db.execute("SELECT collaborator_user_id, can_edit, can_export FROM label_collaborators WHERE wine_label_id=%s AND active",
                      (etichetta,)).fetchone()
    return riga and tuple(riga.values())


@pytest.fixture
def prepara(request, db, app, cantina):
    """Porta la cantina in uno stato di partenza e restituisce i numeri da mettere negli indirizzi."""
    def fai(stato: str) -> dict:
        if stato == "vuoto":
            return {}
        wine_id = request.getfixturevalue("bozza" if stato == "bozza" else "vino_completo")
        crea_vino(db, cantina)
        etichetta = crea_etichetta(db, cantina, wine_id)
        if stato in ("foto", "pubblicato"):
            foto(app, db, wine_id)
        if stato == "pubblicato":
            db.execute("UPDATE qr_items SET status='attiva' WHERE id=%s", (vino(db, wine_id)["qr_item_id"],))
            db.execute("UPDATE wine_labels SET public_enabled=TRUE, published_at=1 WHERE id=%s", (etichetta,))
        return {"w": wine_id, "l": etichetta, "slug": vino(db, wine_id)["slug"]}
    return fai


@pytest.fixture
def amministratore(db):
    return crea_account(db, "admin")
