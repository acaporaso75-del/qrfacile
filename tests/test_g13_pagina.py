"""Pagina dei visitatori già attiva: se manca un dato, l'avviso e lo stato dicono la stessa cosa. La pagina resta sempre visibile."""
import re
from contextlib import nullcontext

import pytest
from fastapi import Request
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g9_verifica_dati import BUONO, CAMPI, scrivi

from qrfacile_app import public

pytestmark = pytest.mark.integration
LINGUE = ("it", "en")


def attiva(mondo, vino, caso, senza=None):  # noqa: F811
    scrivi(mondo, vino, caso)
    if senza:
        mondo.db.execute(f"ALTER TABLE wine_nutrition ALTER {senza} DROP NOT NULL")
        mondo.db.execute(f"UPDATE wine_nutrition SET {senza}=NULL WHERE wine_id=%s", (vino["id"],))
    mondo.db.execute("UPDATE qr_items SET status='attiva' WHERE id=%s", (vino["qr"],))


def letto(mondo, vino, lingua):  # noqa: F811
    """Stato della pagina, parole dello stato, presenza dell'avviso."""
    risposta = mondo.client.get(f"/e/{vino['slug']}?lang={lingua}")
    assert risposta.status_code == 200 and "Etichetta non ancora pubblicata" not in risposta.text
    classe, parole = re.search(r'class="statusBadge (\w+)">\s*([^<]+?)\s*<', risposta.text).groups()
    titolo, testo = (public.LOCALES[lingua][voce] in risposta.text for voce in ("being_updated_title", "being_updated_text"))
    assert titolo is testo
    return classe, parole, titolo


COMPLETA = {"it": ("active", "Pagina attiva", False), "en": ("active", "Active page", False)}
DA_COMPLETARE = {"it": ("warning", "In completamento", True), "en": ("warning", "In completion", True)}


@pytest.mark.parametrize("campo", CAMPI.split(","))
def test_un_valore_che_manca_porta_l_avviso_e_lo_stato(mondo, campo):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    attiva(mondo, vino, BUONO)
    assert {lingua: letto(mondo, vino, lingua) for lingua in LINGUE} == COMPLETA
    attiva(mondo, vino, BUONO, senza=campo)
    assert {lingua: letto(mondo, vino, lingua) for lingua in LINGUE} == DA_COMPLETARE
    assert mondo.uno("SELECT status FROM qr_items WHERE id=%s", (vino["qr"],)) == "attiva"


@pytest.mark.parametrize("ingredienti", ["nessuno", "senza nome", "soli spazi"])
def test_ingredienti_che_nessuno_puo_leggere(mondo, ingredienti):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    attiva(mondo, vino, (ingredienti, *BUONO[1:]))
    assert {lingua: letto(mondo, vino, lingua) for lingua in LINGUE} == DA_COMPLETARE


@pytest.mark.parametrize("ingredienti", ["nome tra vuoti", "testo libero", "due"])
def test_ingredienti_che_si_leggono(mondo, ingredienti):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    attiva(mondo, vino, (ingredienti, *BUONO[1:]))
    assert {lingua: letto(mondo, vino, lingua) for lingua in LINGUE} == COMPLETA


def test_la_copia_approvata_dall_amministratore_segue_le_regole_di_prima(mondo):  # noqa: F811
    """L'avviso riguarda solo chi scansiona: che cosa si può approvare, e la copia approvata, non cambiano."""
    vino = mondo.vino(mondo.mia)
    attiva(mondo, vino, BUONO, senza="salt")
    richiesta = Request({"type": "http", "path": f"/e/{vino['slug']}", "headers": [], "query_string": b"lang=it"})
    _, pagina = public._render_label_page(richiesta, vino["slug"], preview=False, capture=nullcontext(mondo.db))
    assert "Pagina attiva" in pagina and "Informazioni in aggiornamento" not in pagina
