"""Aiuti delle prove del collaboratore: account, permessi, seconda cantina, uscita e richieste da rifiutare."""
from __future__ import annotations

import re
import time

import pytest
from aiuti_etichette import crea_etichetta
from ambiente import crea_account
from playwright.sync_api import expect

RUOLO = "collaboratore"
VINO_ALTRUI = "Greco Riservato"
NEGATO = "Accesso non consentito"


def nuovo_collaboratore(db) -> dict:
    return crea_account(db, "collaborator")


@pytest.fixture
def collaboratore(db):
    """Account da collaboratore gia' verificato, senza alcuna cantina."""
    return nuovo_collaboratore(db)


def collega_persona(db, cantina: dict, persona: dict, *, modifica: bool = True, crea: bool = False) -> None:
    db.execute("""INSERT INTO studio_clients (studio_user_id, winery_id, can_view, can_edit, can_create, created_at)
                  VALUES (%s,%s,TRUE,%s,%s,1)""", (persona["id"], cantina["cantina_id"], modifica, crea))


def affida(db, etichetta: int, persona: dict, *, modifica: bool = True, export: bool = True) -> None:
    db.execute("""INSERT INTO label_collaborators (wine_label_id, collaborator_user_id, role, can_view, can_edit, can_media, can_export)
                  VALUES (%s,%s,'studio',TRUE,%s,%s,%s)""", (etichetta, persona["id"], modifica, modifica, export))


@pytest.fixture
def incarico(db, cantina, prepara, collaboratore):
    """Vino della cantina nello stato scelto, affidato al collaboratore con i permessi scelti."""
    def fai(stato: str = "bozza", *, modifica: bool = True, export: bool = True, crea: bool = False) -> dict:
        dati = prepara(stato)
        collega_persona(db, cantina, collaboratore, modifica=modifica, crea=crea)
        affida(db, dati["l"], collaboratore, modifica=modifica, export=export)
        return dati
    return fai


def crea_lotto(db, cantina: dict, nome: str, lotto: str) -> int:
    """Un altro lotto in bozza della cantina, con il suo QR."""
    adesso = int(time.time())
    slug = f"LOTTO{cantina['id']:05d}{lotto}"
    qr = db.execute(
        """INSERT INTO qr_items (owner_user_id, winery_id, qr_type, status, slug, title, has_back, public_path, created_at, updated_at)
           VALUES (%s,%s,'cantina','bozza',%s,%s,1,%s,%s,%s) RETURNING id""",
        (cantina["id"], cantina["cantina_id"], slug, nome, f"/e/{slug}", adesso, adesso)).fetchone()["id"]
    return db.execute(
        """INSERT INTO qr_wines (qr_item_id, winery_id, wine_name, vintage, lot, alcohol, volume_ml, expires_at, created_at, updated_at)
           VALUES (%s,%s,%s,'2024',%s,'12',750,%s,%s,%s) RETURNING id""",
        (qr, cantina["cantina_id"], nome, lotto, adesso + 10 * 365 * 86400, adesso, adesso)).fetchone()["id"]


@pytest.fixture
def altra_cantina(db):
    """Cantina di un altro titolare, con un vino e un'etichetta che il collaboratore non deve mai vedere."""
    account = crea_account(db, "winery")
    nome = f"Cantina Vicina {account['codice']}"
    numero = db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,1) RETURNING id",
                        (account["id"], nome)).fetchone()["id"]
    altra = {**account, "cantina_id": numero, "nome": nome}
    wine_id = crea_lotto(db, altra, VINO_ALTRUI, "X9")
    etichetta = crea_etichetta(db, altra, wine_id)
    slug = db.execute("SELECT i.slug FROM qr_items i JOIN qr_wines q ON q.qr_item_id=i.id WHERE q.id=%s", (wine_id,)).fetchone()["slug"]
    return {**altra, "w": wine_id, "l": etichetta, "slug": slug}


def sessioni(db, persona: dict) -> int:
    return db.execute("SELECT count(*) AS n FROM sessions WHERE user_id=%s", (persona["id"],)).fetchone()["n"]


def scade(db, persona: dict) -> None:
    db.execute("DELETE FROM sessions WHERE user_id=%s", (persona["id"],))


def comando_logout(page, zona: str = "main"):
    """«Logout» o «Esci» nella zona scelta, sia che la pagina usi un link sia che usi un modulo."""
    dove = page.locator(zona)
    nome = re.compile("^(Logout|Esci)$")
    return dove.get_by_role("link", name=nome).or_(dove.get_by_role("button", name=nome)).first


def aperta(risposta) -> None:
    assert risposta.status == 200, f"risposta {risposta.status} per {risposta.url}"


def negata(page, indirizzo: str) -> None:
    """La pagina si rifiuta di aprirsi, lo spiega e non mostra dati dell'altra cantina."""
    risposta = page.goto(indirizzo)
    assert risposta.status == 403, f"{indirizzo}: risposta {risposta.status}"
    expect(page.locator("body")).not_to_contain_text(VINO_ALTRUI)
    expect(page.locator("body")).not_to_contain_text("Cantina Vicina")


def richiesta(page, indirizzo: str, campi: dict | None = None, *, foto: str = "") -> tuple[int, str]:
    """Invio dalla pagina aperta, come farebbe un modulo dell'app. ``foto`` e' il nome del campo del file."""
    stato, testo = page.evaluate(
        """async ([indirizzo, campi, foto]) => {
             const corpo = new FormData();
             for (const [nome, valore] of Object.entries(campi)) corpo.append(nome, valore);
             if (foto) corpo.append(foto, new Blob(['x'], {type: 'image/png'}), 'foto.png');
             const risposta = await fetch(indirizzo, {method: 'POST', body: foto ? corpo : new URLSearchParams(campi)});
             return [risposta.status, await risposta.text()];
           }""", [indirizzo, campi or {}, foto])
    return stato, testo


def rifiutata(page, indirizzo: str, campi: dict | None = None, *, foto: str = "") -> None:
    """Rifiutata perche' manca il permesso, non per una pagina scaduta."""
    stato, testo = richiesta(page, indirizzo, campi, foto=foto)
    assert stato == 403, f"{indirizzo}: risposta {stato}"
    assert NEGATO in testo and not re.search("Pagina scaduta|sessione scaduta", testo), f"{indirizzo}: rifiuto per un altro motivo"
