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
from ambiente import BASE, Navigazione
from passi_comuni2 import persona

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
    nav.__class__ = NavDiRuolo
    nav.prepara(db, chi, account)
    return nav


def solo(prova, **scelti):
    """La stessa prova, limitata ad alcuni dei suoi casi: gli altri sono gia' coperti da un altro file."""
    copia = FunctionType(prova.__code__, prova.__globals__, prova.__name__, prova.__defaults__, prova.__closure__)
    copia.__doc__, copia.__module__ = prova.__doc__, prova.__module__
    copia.pytestmark = []
    for segno in prova.pytestmark:
        nome, valori = segno.args
        volute = scelti.pop(nome, tuple(valori))
        assert set(volute) <= set(valori), f"casi inesistenti: {set(volute) - set(valori)}"
        copia.pytestmark.append(pytest.mark.parametrize(nome, list(volute), **segno.kwargs).mark)
    assert not scelti, f"parametri inesistenti: {set(scelti)}"
    return copia
