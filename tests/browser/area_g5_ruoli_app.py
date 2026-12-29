"""Prove g5_ruoli_app: le prove gia' scritte per cantina e collaboratore, rifatte da chi entra con un altro ruolo.

Un file prova_g5_ruoli_app_* importa le prove originali e, da qui, le fixture che cambiano solo chi entra:
i dati della cantina restano quelli, il registro scrive il ruolo vero. ``chi`` e' il ruolo scelto nel file.
"""
from __future__ import annotations

import re
import types

import pytest
from aiuti_collaboratore import affida, collega_persona, crea_lotto
from aiuti_etichette import crea_etichetta
from ambiente import VINO
from passi_comuni2 import RUOLI
from passi_comuni2 import persona as nuova_persona
from playwright.sync_api import expect

# Pagine che per chi segue piu' cantine partono dalla scelta: qui si aprono con la cantina gia' scelta.
DA_SCEGLIERE = ("/app/new-wine", "/app/new-wine-master", "/app/wine-formats")
DI_CHI_ENTRA = re.compile(r"\b(?:FROM|UPDATE) (?:sessions|audit_log)\b")


def ruoli(*nomi):
    """Fixture ``chi``: la prova si ripete per ognuno di questi ruoli."""
    @pytest.fixture(params=nomi)
    def chi(request):
        return request.param
    return chi


def solo(prova, nomi: str, casi: list, ids: list | None = None):
    """La stessa prova, con lo stesso nome, soltanto nei casi indicati."""
    copia = types.FunctionType(prova.__code__, prova.__globals__, prova.__name__, prova.__defaults__, prova.__closure__)
    return pytest.mark.parametrize(nomi, casi, ids=ids)(copia)


class Dati:
    """Il database della prova. Sessioni e registro sono di chi e' entrato, non del titolare della cantina."""

    def __init__(self, vero):
        self.vero, self.al_posto_di, self.cantina_scelta = vero, {}, 0

    def execute(self, comando, valori=None, **altro):
        if valori and self.al_posto_di and DI_CHI_ENTRA.search(comando):
            campi = re.findall(r"(?:(\w+)\s*=\s*)?%s", comando)
            assert len(campi) == len(valori)
            valori = tuple(self.al_posto_di.get(v, v) if campo == "user_id" else v for campo, v in zip(campi, valori))
        return self.vero.execute(comando, valori, **altro)


@pytest.fixture
def db(db):
    return Dati(db)


@pytest.fixture
def nav(nav, db, chi):
    """Scrive nel registro il ruolo di chi e' davvero entrato, letto dal database."""
    page, entra, controllo, vai = nav.page, nav.entra, nav.controllo, nav.page.goto
    dentro = [chi]

    def entra_e_segna(email, parola, altra=None):
        entra(email, parola, altra)
        if altra is not None and altra is not page:
            return
        expect(page).not_to_have_url(re.compile("/login"))
        ruolo = db.execute("SELECT role FROM users WHERE email=%s", (email,)).fetchone()["role"]
        dentro[0] = chi if ruolo == RUOLI[chi] else ""
        if ruolo == "admin":
            vai("/app/dashboard")  # l'amministratore arriva alla sua console, gli altri direttamente al lavoro

    def controllo_di_chi_entra(pagina, elemento, atteso, ruolo="cantina", destinazione=""):
        return controllo(pagina, elemento, atteso, ruolo if ruolo == "visitatore" else dentro[0] or ruolo, destinazione)

    def vai_con_la_cantina(indirizzo, **altro):
        scelta = getattr(db, "cantina_scelta", 0)
        return vai(f"{indirizzo}?winery_id={scelta}" if scelta and indirizzo in DA_SCEGLIERE else indirizzo, **altro)

    nav.entra, nav.controllo, page.goto = entra_e_segna, controllo_di_chi_entra, vai_con_la_cantina
    return nav


@pytest.fixture
def persona(db, chi):
    return nuova_persona(db, chi)


@pytest.fixture
def cantina(cantina, db, persona):
    """La stessa cantina, ma entra chi ci lavora: l'amministratore l'ha scelta, gli altri vi sono collegati."""
    db.al_posto_di[cantina["id"]], db.cantina_scelta = persona["id"], cantina["cantina_id"]
    if persona["ruolo"] == "admin":
        db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], persona["id"]))
    else:
        collega_persona(db, cantina, persona, crea=True)
    return {**cantina, "email": persona["email"], "parola": persona["parola"], "titolare": cantina["email"]}


@pytest.fixture
def prepara(prepara_di_base, db, cantina, persona):
    """Come per la cantina; a studio e collaboratore l'etichetta viene anche affidata."""
    def fai(stato: str) -> dict:
        dati = prepara_di_base(stato)
        if dati and persona["ruolo"] != "admin":
            affida(db, dati["l"], persona)
        return dati
    return fai


@pytest.fixture
def collaboratore(persona):
    """Chi entra nelle prove scritte per il collaboratore."""
    return persona


@pytest.fixture
def incarico(prepara, cantina):
    """Vino su cui chi entra puo' gia' lavorare, per le prove che chiedono un incarico con tutti i permessi."""
    def fai(stato: str = "bozza", **_permessi) -> dict:
        return prepara(stato)
    return fai


@pytest.fixture
def cantina_dei_moduli(cantina, db, persona):
    """Per moduli e piani, che sono di chi li crea: la persona stessa, che lavora gia' su un vino della cantina."""
    if persona["ruolo"] == "admin":
        db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], persona["id"]))
    else:
        collega_persona(db, cantina, persona, crea=True)
        affida(db, crea_etichetta(db, cantina, crea_lotto(db, cantina, VINO, "M1")), persona)
    return {**persona, "cantina_id": cantina["cantina_id"], "nome": cantina["nome"]}
