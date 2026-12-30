"""Il sito pubblico guardato da chi e' gia' entrato: le prove del visitatore, ripetute con la sessione di ogni ruolo.

Un file prova_g5_ruoli_sito_*.py importa le prove gia' scritte per il visitatore e la fixture ``nav`` di qui.
La prova resta la stessa; cambiano due cose:
- ogni finestra del browser nasce con la sessione aperta di una persona del ruolo provato;
- dove la prova scrive "visitatore", cioe' chi guarda la pagina, il registro scrive quel ruolo, ma soltanto se il clic
  parte da una finestra in cui la sua sessione e' davvero aperta. Altrimenti il controllo fallisce.
Le finestre in cui la prova fa entrare un'altra persona (chi pubblica il QR, l'amministratore) restano di quella persona.
"""
from __future__ import annotations

from contextlib import contextmanager
from types import FunctionType

import pytest
from aiuti_etichette import testo_pagina
from ambiente import BASE, Navigazione
from area_g7_testata import avviso_account
from area_g8_allinea import ATTIVA, arrivo_wine, dove_si_aprono_i_vini
from passi_comuni2 import persona
from playwright.sync_api import expect
from prova_cantina_moduli import MODULI

RUOLI = ("cantina", "studio", "collaboratore", "business", "admin")
CHI_GUARDA = "visitatore"


class NavDiRuolo(Navigazione):
    def prepara(self, db, chi, account):
        self.db, self.chi, self.account, self.finestra_del_clic = db, chi, account, None
        self.apri_sessione(self.contesto)

    def apri_sessione(self, contesto):
        """Accesso vero con email e password, senza disegnare la pagina: e' ripetuto in ogni prova."""
        risposta = contesto.request.post(f"{BASE}/login", headers={"Origin": BASE}, max_redirects=0,
                                         form={"email": self.account["email"], "password": self.account["parola"]})
        assert risposta.status == 303, f"accesso non riuscito: {risposta.status}"
        assert self.collegato(contesto), "la sessione non e' di chi e' entrato"

    def collegato(self, contesto=None):
        """In questa finestra e' aperta la sessione della persona del ruolo provato, secondo browser e database."""
        gettone = next((c["value"] for c in (contesto or self.contesto).cookies(BASE) if c["name"] == "session_token"), "")
        riga = self.db.execute("SELECT user_id FROM sessions WHERE token=%s", (gettone,)).fetchone()
        return bool(riga) and riga["user_id"] == self.account["id"]

    def nuovo_contesto(self):
        contesto = super().nuovo_contesto()
        self.apri_sessione(contesto)
        return contesto

    def _console(self, page, messaggio):
        prima = len(self.clic)
        super()._console(page, messaggio)
        if len(self.clic) > prima:
            self.finestra_del_clic = page.context

    @contextmanager
    def controllo(self, pagina, elemento, atteso, ruolo="cantina", destinazione=""):
        if ruolo != CHI_GUARDA:
            with super().controllo(pagina, elemento, atteso, ruolo, destinazione) as riga:
                yield riga
            return
        inizio, collegate = len(self.clic), [c for c in self.contesti if self.collegato(c)]
        with super().controllo(pagina, elemento, atteso, self.chi, destinazione) as riga:
            yield riga
            if len(self.clic) > inizio:
                assert self.finestra_del_clic in collegate, f"premuto senza la sessione aperta: {self.chi}"


@pytest.fixture(params=RUOLI)
def chi(request):
    return request.param


@pytest.fixture
def nav(nav, db, chi):
    """La navigazione di ambiente.py, con i suoi controlli finali, gia' entrata come una persona di questo ruolo."""
    account = persona(db, chi)
    if chi == "cantina":
        db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,1)",
                   (account["id"], f"Cantina Collegata {account['codice']}"))
    PROPRIA["ruolo"] = chi
    PROPRIA["area"] = "/app/dashboard" if chi == "cantina" else "/app/start"
    nav.__class__ = NavDiRuolo
    nav.prepara(db, chi, account)
    return nav


def copia(prova, **sostituti):
    """La stessa prova con altri valori al posto di alcuni nomi del suo file, per esempio le pagine di arrivo attese."""
    assert set(sostituti) <= set(prova.__globals__), f"nomi inesistenti: {set(sostituti) - set(prova.__globals__)}"
    altra = FunctionType(prova.__code__, {**prova.__globals__, **sostituti}, prova.__name__, prova.__defaults__, prova.__closure__)
    altra.__doc__, altra.__module__ = prova.__doc__, prova.__module__
    altra.pytestmark = list(getattr(prova, "pytestmark", ()))
    return altra


def solo(prova, **scelti):
    """La stessa prova, limitata ad alcuni dei suoi casi: gli altri sono gia' coperti da un altro file."""
    altra, segni = copia(prova), []
    for segno in altra.pytestmark:
        nome, valori = segno.args
        volute = scelti.pop(nome, tuple(valori))
        assert set(volute) <= set(valori), f"casi inesistenti: {set(volute) - set(valori)}"
        segni.append(pytest.mark.parametrize(nome, list(volute), **segno.kwargs).mark)
    assert not scelti, f"parametri inesistenti: {set(scelti)}"
    altra.pytestmark = segni
    return altra


# --- collegamenti che al visitatore chiedono di entrare -----------------------------------------
# Sono scritti verso l'area riservata: chi e' gia' entrato arriva subito li', senza rifare l'accesso.
ACCESSO = "/login?next="
AREE = {indirizzo: testo for indirizzo, testo, _ in MODULI.values()} | {
    "/app/start": "Centro Moduli", "/app/wine-formats": "Salva il GTIN per vino e capacità"}
SMARTCARD = "Prova gratis per 90 giorni →"  # porta a un punto preciso della pagina dei biglietti


# --- collegamenti alla pagina di accesso --------------------------------------------------------
# Nelle pagine del sito che riconoscono chi e' entrato il pulsante si chiama «La tua area» e porta li'. Gli altri
# collegamenti a /login aprono l'avviso che dice quale account e' collegato.
PROPRIA = {"area": "", "ruolo": ""}  # area del ruolo provato in questo momento, scritta dalla fixture nav
VETRINE = ("/", "/wine", "/link", "/menu", "/quiz", "/warehouse", "/events", "/guide", "/register-interest",
           "/legal", "/privacy", "/cookies", "/terms", "/trust", "/support")


class Arrivi(dict):
    """Le pagine di arrivo attese: «La tua area» apre l'area del ruolo che sta premendo."""

    def __getitem__(self, nome):
        arrivo = super().__getitem__(nome)
        return PROPRIA["area"] if nome == "La tua area" else dove_si_aprono_i_vini(PROPRIA["ruolo"]) if arrivo == ATTIVA else arrivo


def arrivi_da_collegato(voci, pagina=""):
    diretti = Arrivi({"La tua area" if pagina in VETRINE and nome == "Accedi" else nome: arrivo.removeprefix(ACCESSO)
                      for nome, arrivo in voci.items()})
    if SMARTCARD in voci:
        diretti[SMARTCARD] = f"{diretti[SMARTCARD]}#smartcard"
    return diretti


def controllo_da_collegato(controlla):
    """Il controllo del visitatore, piu' le pagine dell'area riservata: il testo proprio di quella pagina, non un rifiuto."""
    def controlla_arrivo(page, *resto):
        percorso = resto[-1].partition("#")[0] if isinstance(resto[-1], str) else resto[0].partition("#")[0]
        if percorso in (ATTIVA, "/app/dashboard"):
            arrivo_wine(page, PROPRIA["ruolo"])
            if PROPRIA["ruolo"] == "cantina":
                expect(testo_pagina(page)).to_contain_text(AREE[percorso], use_inner_text=True, ignore_case=True)
        elif percorso.startswith("/app/"):
            expect(testo_pagina(page)).to_contain_text(AREE[percorso], use_inner_text=True, ignore_case=True)
        elif percorso == "/login":
            avviso_account(page)
        else:
            controlla(page, *resto)
    return controlla_arrivo
