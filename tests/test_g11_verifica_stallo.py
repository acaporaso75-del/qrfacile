"""Controllo indipendente: inviti dello stesso mittente in fila, uguali a prima quando le richieste arrivano una per volta."""
import json
import random
import re
import subprocess
import threading
import time
import types
from collections import Counter, defaultdict
from types import SimpleNamespace

import psycopg
import pytest
from fastapi import HTTPException
from psycopg.rows import dict_row
from test_g4_accesso_vino_nuovo import RADICE, mondo  # noqa: F401 - fixture condivisa
from test_g7_permessi_creazione import (  # noqa: F401 - altra e' una fixture condivisa
    Richiesta,
    altra,
)
from test_g9_affidamento import Lotto
from test_g10_stallo import ferme
from test_g11_stallo import Sosta, cambia, crea, esito, in_attesa

from qrfacile_app import auth_core, invitations_ui, premium_ui, studio_area
from qrfacile_app.csrf_core import csrf_token_for_request
from qrfacile_app.services import collaboration_management as servizio
from qrfacile_app.services import invitation_management, invitations

pytestmark = pytest.mark.integration
BASE = "edf7c18"
PERMESSI = {"can_view": True, "can_edit": True}


# ================================================================ 1. prima e dopo, una richiesta per volta


def di_prima():
    """Il modulo intero com'era alla base."""
    letto = subprocess.run(["git", "show", f"{BASE}:qrfacile_app/services/invitations.py"], cwd=RADICE, capture_output=True, check=True)
    modulo = types.ModuleType("inviti_di_prima")
    exec(compile(letto.stdout.decode("utf-8"), "inviti_di_prima.py", "exec"), modulo.__dict__)  # noqa: S102 - codice nostro
    assert not hasattr(modulo, "_lock_sender")
    return modulo


class Lato:
    """Una cantina con due studi e tre etichette, usata con uno dei due moduli. Persone e righe si indicano per posizione."""

    def __init__(self, mondo, modulo):  # noqa: F811
        self.mondo, self.modulo = mondo, modulo
        self.cantina = mondo.cantina("Cantina di confronto")
        self.gente = [self.cantina["titolare"], mondo.persona("studio"), mondo.persona("studio"), mondo.persona("admin")]
        self.vini = [mondo.vino(self.cantina) for _ in range(2)]
        self.etichette = [mondo.etichetta(self.vini[n]) for n in (0, 0, 1)]
        mondo.db.execute("UPDATE users SET email_verified=1")

    def righe(self, query, *valori):
        return self.mondo.db.execute(query, valori).fetchall()

    def inviti(self):
        return [r["id"] for r in self.righe("SELECT id FROM invites WHERE inviter_user_id=ANY(%s) ORDER BY id", [p["id"] for p in self.gente])]

    def quale(self, scelta):
        """L'invito in questa posizione fra quelli nello stato indicato; se non ce ne sono, fra tutti."""
        k, stato = scelta
        numeri = self.inviti()
        adatti = [r["id"] for r in self.righe("SELECT id FROM invites WHERE id=ANY(%s) AND status=%s ORDER BY id", numeri, stato)] or numeri
        return adatti[k % len(adatti)] if adatti else 0

    def crea(self, tipo, chi, a_chi, n, modifica, maiuscolo=False):
        email = self.gente[a_chi]["email"]
        self.modulo.create_invitation(
            invite_type=tipo, inviter=self.gente[chi], recipient_email=f" {email.upper()} " if maiuscolo else email,
            winery_id=None if tipo == "winery" else self.cantina["id"],
            label_id=(self.etichette[n] if n < 3 else 10**9) if tipo == "label" else None,
            wine_id=(self.vini[n % 2]["id"] if n < 3 else 10**9) if tipo == "wine" else None,
            permissions={"can_view": True, "can_edit": modifica, "can_create": modifica})

    def crea_uguale(self, k):
        """Un altro invito identico a uno che c'è già: stessa persona, stesso scopo."""
        righe = self.righe("SELECT * FROM invites WHERE id=%s", self.quale(k))
        if righe:
            riga = righe[0]
            self.modulo.create_invitation(
                invite_type=riga["invite_type"], inviter=next(p for p in self.gente if p["id"] == riga["inviter_user_id"]),
                recipient_email=riga["invitee_email"], winery_id=riga["winery_id"], label_id=riga["label_id"], wine_id=riga["wine_id"],
                permissions=PERMESSI)

    def reinvia(self, k, chi):
        self.modulo.revoke_or_resend(invite_id=self.quale(k), actor=self.gente[chi], resend=True)

    def annulla(self, k, chi):
        self.modulo.revoke_or_resend(invite_id=self.quale(k), actor=self.gente[chi])

    def risponde(self, k, chi, come):
        self.modulo.decide_invitation_by_id(invite_id=self.quale(k), user=self.gente[chi], decision=come)

    def revoca(self, k, chi):
        self.modulo.revoke_invitation_access(invite_id=self.quale(k), actor=self.gente[chi])

    def spedito(self, k, riuscito):
        self.modulo.record_delivery(invite_id=self.quale(k), sent=riuscito)

    def scade(self, k):
        self.mondo.db.execute("UPDATE invites SET expires_at=now()-interval '1 day' WHERE id=%s AND status='pending'", (self.quale(k),))

    def ricompare(self, k):
        """Un invito già sostituito torna in attesa: restano così due inviti uguali, come potevano nascere prima."""
        self.mondo.db.execute("UPDATE invites SET status='pending',revoked_at=NULL,revoked_by_user_id=NULL WHERE id=%s AND status='revoked'",
                              (self.quale(k),))

    def due_ore_dopo(self):
        self.mondo.db.execute("UPDATE invites SET created_at=created_at-interval '2 hours',last_sent_at=NULL WHERE id=ANY(%s)", (self.inviti(),))

    def prova(self, azione):
        nome, *valori = azione
        try:
            getattr(self, nome)(*valori)
        except HTTPException as errore:
            return errore.status_code, errore.detail
        return "ok", ""

    def stato(self):
        """Tutto ciò che resta scritto, con le posizioni al posto dei numeri."""
        chi = {p["id"]: n for n, p in enumerate(self.gente)}
        email = {p["email"]: n for n, p in enumerate(self.gente)}
        numeri = self.inviti()
        invito = {numero: n for n, numero in enumerate(numeri)}
        ambito = {"winery": {self.cantina["id"]: 0}, "label": {e: n for n, e in enumerate(self.etichette)},
                  "wine": {v["id"]: n for n, v in enumerate(self.vini)}}

        def pulito(dati):
            dati = dict(dati or {})
            if dati.get("scope_id"):
                dati["scope_id"] = ambito[dati["scope_type"]][dati["scope_id"]]
            for nome in ("winery_id", "link_id", "created_link_id"):
                if dati.get(nome):
                    dati[nome] = "suo"
            if "pending_invite_ids" in dati:
                dati["pending_invite_ids"] = [invito[x] for x in dati["pending_invite_ids"]]
            return json.dumps(dati, sort_keys=True)

        return {
            "inviti": [(r["invite_type"], r["status"], chi[r["inviter_user_id"]], r["inviter_role"], email[r["invitee_email"]], r["target_role"],
                        r["winery_id"] == self.cantina["id"], ambito["label"].get(r["label_id"]), ambito["wine"].get(r["wine_id"]), r["studio_id"],
                        chi.get(r["revoked_by_user_id"]), r["revoked_at"] is None, chi.get(r["accepted_by_user_id"]), r["last_sent_at"] is None,
                        invito.get(r["supersedes_invite_id"]), r["send_attempts"], r["legacy_token"], len(r["token_hash"]), pulito(r["permissions_json"]),
                        pulito(r["audit_metadata"])) for r in self.righe("SELECT * FROM invites WHERE id=ANY(%s) ORDER BY id", numeri)],
            "registro": [(r["action"], r["role"], chi.get(r["user_id"]), invito[int(r["entity_id"])], pulito(r["meta"])) for r in self.righe(
                """SELECT action,role,user_id,entity_id,meta::jsonb AS meta FROM audit_log
                   WHERE entity_type='invite' AND entity_id::text=ANY(%s) ORDER BY id""", [str(x) for x in numeri])],
            "concessioni": [(invito[r["invitation_id"]], chi[r["user_id"]], r["scope_type"], ambito[r["scope_type"]][r["scope_id"]], r["active"],
                             chi.get(r["revoked_by_user_id"]), pulito(r["permissions"])) for r in self.righe(
                "SELECT * FROM invitation_grants WHERE invitation_id=ANY(%s) ORDER BY id", numeri)],
            "collegamenti": [(chi[r["studio_user_id"]], r["can_view"], r["can_edit"], r["can_create"]) for r in self.righe(
                "SELECT * FROM studio_clients WHERE winery_id=%s ORDER BY id", self.cantina["id"])],
            "affidamenti": [(ambito["label"][r["wine_label_id"]], chi[r["collaborator_user_id"]], r["active"], r["can_view"], r["can_edit"],
                             r["can_media"], r["can_export"], r["can_publish"]) for r in self.righe(
                "SELECT * FROM label_collaborators WHERE wine_label_id=ANY(%s) ORDER BY id", self.etichette)],
        }


def storia(caso, lunga):
    """Azioni a caso, comprese quelle da rifiutare."""
    for _ in range(lunga):
        n, studio = caso.randrange(60), caso.choice([1, 1, 2])
        # Di solito un invito nello stato adatto; ogni tanto uno qualsiasi, da rifiutare.
        attesa, accettato, annullato = ((n, stato if caso.random() < .8 else "") for stato in ("pending", "accepted", "revoked"))
        # Quasi sempre risponde o agisce una persona plausibile; ogni tanto quella sbagliata.
        chi = caso.choice([0, 0, 0, 0, 1, 2, 3])
        yield caso.choices([
            ("crea", caso.choice(["label", "label", "wine", "studio", "collaborator"]), 0, studio, caso.choice([0, 0, 1, 2]), caso.random() < .5,
             caso.random() < .2),
            ("crea", "winery", studio, 0, 0, caso.random() < .5),
            ("crea", caso.choice(["label", "studio", "winery", "altro"]), chi, studio, caso.choice([0, 3]), True),
            ("reinvia", attesa, chi), ("annulla", attesa, chi), ("risponde", attesa, caso.choice([0, 1, 1, 2]), caso.choice(["accept", "accept", "reject"])),
            ("revoca", accettato, chi), ("spedito", attesa, caso.random() < .5), ("scade", attesa), ("ricompare", annullato), ("due_ore_dopo",),
            ("crea_uguale", attesa),
        ], [9, 2, 2, 5, 2, 6, 4, 2, 1, 7, 2, 4])[0]


# Alla fine di ogni storia: rifiuti che il caso può non incontrare. Un invito già chiuso, poi uno appena spedito.
CHIUSURA = [("crea", "studio", 0, 2, 0, False), ("reinvia", (0, "pending"), 0),
            *((nome, (0, "revoked"), chi) for nome in ("reinvia", "annulla", "revoca") for chi in (0, 1, 2)),
            ("risponde", (0, "revoked"), 1, "accept"), ("due_ore_dopo",), ("spedito", (0, "pending"), True),
            *(("reinvia", (0, "pending"), chi) for chi in (0, 1, 2))]


def test_one_request_at_a_time_gives_the_same_result_as_before(mondo, capsys):  # noqa: F811
    """Stesse azioni, prima con il modulo di partenza e poi con quello nuovo: risposte, righe, permessi e registro uguali."""
    vecchio, esiti, insieme = di_prima(), Counter(), Counter()
    for seme in range(30):
        caso, lati = random.Random(seme), (Lato(mondo, vecchio), Lato(mondo, invitations))
        fatte = []
        for azione in [*storia(caso, 30), *CHIUSURA]:
            fatte.append(azione)
            attesa = Counter(r["status"] for r in lati[0].righe("SELECT status FROM invites WHERE id=ANY(%s)", lati[0].inviti()))["pending"]
            risposte = [lato.prova(azione) for lato in lati]
            assert risposte[0] == risposte[1], (seme, fatte)
            prima, dopo = (lato.stato() for lato in lati)
            assert prima == dopo, (seme, fatte)
            esiti[azione[0], risposte[0][0]] += 1
            if azione[0].startswith("crea") and risposte[0][0] == "ok":
                insieme[attesa + 1 - sum(r[1] == "pending" for r in dopo["inviti"])] += 1
    with capsys.disabled():
        print("\nCONFRONTO", dict(sorted(esiti.items(), key=str)), "sostituiti per volta:", dict(sorted(insieme.items())))
    # Il confronto vale solo se è passato da tutti i casi, compresi due o più inviti uguali da sostituire insieme.
    for voce in [("crea", "ok"), ("crea", 403), ("crea", 404), ("crea", 422), ("reinvia", "ok"), ("reinvia", 404), ("reinvia", 409), ("reinvia", 429),
                 ("annulla", "ok"), ("annulla", 409), ("risponde", "ok"), ("risponde", 403), ("risponde", 409), ("revoca", "ok"), ("revoca", 409)]:
        assert esiti[voce], voce
    assert insieme[0] and insieme[1] and sum(insieme[n] for n in insieme if n > 1) > 4, insieme


def test_the_hourly_limit_is_the_same_as_before(mondo):  # noqa: F811
    """Venti inviti in un'ora, reinvii compresi. Al ventunesimo il rifiuto non cambia nulla: il vecchio invito resta valido."""
    passi = []
    for modulo in (di_prima(), invitations):
        lato = Lato(mondo, modulo)
        risposte = [lato.prova(("crea", "label", 0, 1, n % 3, False)) for n in range(18)]
        risposte += [lato.prova(("reinvia", (17, ""), 0)), lato.prova(("crea", "studio", 0, 2, 0, False))]
        pieno = lato.stato()
        risposte += [lato.prova(("crea", "studio", 0, 1, 0, False)), lato.prova(("reinvia", (19, ""), 0)), lato.prova(("crea", "winery", 1, 0, 0, False))]
        dopo = lato.stato()
        assert dopo["inviti"][:20] == pieno["inviti"] and len(dopo["inviti"]) == 21
        lato.due_ore_dopo()
        risposte.append(lato.prova(("crea", "studio", 0, 1, 0, False)))
        passi.append((risposte, dopo, lato.stato()))
    assert passi[0] == passi[1]
    assert [r[0] for r in passi[1][0]] == ["ok"] * 20 + [429, 429, "ok", "ok"]


def test_the_hourly_limit_holds_when_the_requests_arrive_together(mondo):  # noqa: F811
    lotto = Lotto(mondo)
    richieste = [Richiesta(lambda n=n: invitations.create_invitation(
        invite_type="studio", inviter=lotto.titolare, recipient_email=f"tanti{n}@example.invalid", winery_id=mondo.mia["id"],
        permissions=PERMESSI)) for n in range(28)]
    fatti = [esito(r) for r in richieste]
    assert fatti.count(429) == 8 and len(in_attesa(mondo)) == 20


# ================================================================ 2. la fila: che cosa ferma e quanto dura


def in_fila(mondo):  # noqa: F811
    return mondo.db.execute("""SELECT ((classid::bigint<<32)|objid::bigint) AS chiave,objsubid,mode FROM pg_locks
                               WHERE locktype='advisory' AND database=(SELECT oid FROM pg_database WHERE datname=current_database())""").fetchall()


def test_the_queue_has_its_own_number_and_ends_with_the_request(mondo, monkeypatch):  # noqa: F811
    lotto = Lotto(mondo)
    sosta = Sosta(monkeypatch, invitations, "_audit")
    primo = Richiesta(lambda: crea(lotto, lotto.arrivato))
    sosta.attesa(primo)
    chiave = mondo.uno("SELECT hashtextextended('qrf:invite-sender:' || %s::text, 0)", (lotto.titolare["id"],))
    assert in_fila(mondo) == [{"chiave": chiave, "objsubid": 1, "mode": "ExclusiveLock"}]
    sosta.riparte()
    primo.fine()
    assert in_fila(mondo) == []
    # Anche una richiesta rifiutata dopo essersi messa in fila la lascia subito.
    with pytest.raises(HTTPException):
        invitations.create_invitation(invite_type="label", inviter=lotto.titolare, recipient_email=lotto.arrivato["email"],
                                      winery_id=mondo.mia["id"], label_id=10**9, permissions=PERMESSI)
    assert in_fila(mondo) == []
    # Le altre file dell'app usano due numeri piccoli, un numero di persona, hashtext() o un altro nome.
    numeri = mondo.db.execute("""
        WITH n AS (SELECT generate_series(1,200000)::text t), k AS (SELECT hashtextextended('qrf:invite-sender:'||t,0) k FROM n)
        SELECT (SELECT count(DISTINCT k) FROM k) diversi, (SELECT count(*) FROM k WHERE k BETWEEN -2147483648 AND 4294967295) piccoli,
               (SELECT count(*) FROM k WHERE k IN (SELECT hashtextextended(p||t,0) FROM n,unnest(
                   ARRAY['qrf:invoice:','qrf:invoice-form:','qrf:new-lot:']) p)) altrui""").fetchone()
    assert numeri == {"diversi": 200000, "piccoli": 0, "altrui": 0}


def test_a_new_invitation_takes_only_the_equal_ones(mondo, altra):  # noqa: F811
    """Altri inviti della stessa cantina, tenuti da qualcun altro, non fanno aspettare e non cambiano."""
    lotto = Lotto(mondo)
    uguale = crea(lotto, lotto.arrivato)["id"]
    diversi = [crea(lotto, lotto.arrivato, 1)["id"], crea(lotto, lotto.scelto)["id"]]
    for tipo, vino in (("wine", lotto.vino["id"]), ("studio", None), ("collaborator", None)):
        diversi.append(invitations.create_invitation(invite_type=tipo, inviter=lotto.titolare, recipient_email=lotto.arrivato["email"],
                                                     winery_id=mondo.mia["id"], wine_id=vino, permissions=PERMESSI)["id"])
    rifiutato = crea(lotto, lotto.prima)["id"]
    invitations.decide_invitation_by_id(invite_id=rifiutato, user=lotto.prima, decision="reject")
    altra.execute("SELECT 1 FROM invites WHERE id=ANY(%s) FOR UPDATE", (diversi + [rifiutato],))
    nuovo = Richiesta(lambda: crea(lotto, lotto.arrivato)).fine()["id"]
    altra.rollback()
    assert in_attesa(mondo) == sorted(diversi + [nuovo])
    assert [r["id"] for r in mondo.db.execute("SELECT id FROM invites WHERE status='revoked'").fetchall()] == [uguale]


@pytest.mark.parametrize("risposta, stato", [("accept", "accepted"), ("reject", "rejected")])
def test_an_answer_that_comes_first_is_not_overwritten(mondo, monkeypatch, risposta, stato):  # noqa: F811
    """Mentre si risponde a un invito ne nasce uno uguale: la risposta resta, il nuovo è in attesa."""
    lotto = Lotto(mondo)
    primo = crea(lotto, lotto.arrivato)["id"]
    sosta = Sosta(monkeypatch, invitations, "_grant" if risposta == "accept" else "_audit")
    risponde = Richiesta(lambda: invitations.decide_invitation_by_id(invite_id=primo, user=lotto.arrivato, decision=risposta))
    sosta.attesa(risponde)
    nuovo = Richiesta(lambda: crea(lotto, lotto.arrivato))
    ferme(mondo, 1, nuovo)
    assert nuovo.is_alive()
    sosta.riparte()
    risponde.fine()
    numero = nuovo.fine()["id"]
    assert in_attesa(mondo) == [numero]
    riga = mondo.db.execute("SELECT status,revoked_at,revoked_by_user_id FROM invites WHERE id=%s", (primo,)).fetchone()
    assert riga == {"status": stato, "revoked_at": None, "revoked_by_user_id": None}


@pytest.mark.parametrize("poi", ["reinvia", "annulla", "accetta", "scollega"])
def test_an_invitation_born_with_a_new_label_during_a_resend(mondo, monkeypatch, poi):  # noqa: F811
    """«Crea etichetta» con invito non si mette in fila: il suo invito ha un numero più basso ma compare dopo."""
    lotto = Lotto(mondo)
    legame = mondo.uno("SELECT id FROM studio_clients WHERE studio_user_id=%s", (lotto.scelto["id"],))
    con_etichetta = Sosta(monkeypatch, premium_ui, "_mark_label_creation")
    nuova = Richiesta(lambda: mondo.invia(lotto.titolare, "/app/new-label/create", wine_id=lotto.vino["id"], studio_work_mode="invite",
                                          invite_studio_email=lotto.arrivato["email"], creation_key="k" * 32))
    con_etichetta.attesa(nuova)
    altro_invito = Richiesta(lambda: crea(lotto, lotto.arrivato)).fine()["id"]
    durante = Sosta(monkeypatch, invitations, "_create")
    reinvio = cambia(lotto.titolare, altro_invito, True)
    durante.attesa(reinvio)
    con_etichetta.riparte()
    assert nuova.fine().status_code == 303
    tardi = mondo.uno("SELECT min(id) FROM invites WHERE status='pending'")
    assert tardi < altro_invito
    richiesta = {
        "reinvia": lambda: cambia(lotto.titolare, tardi, True),
        "annulla": lambda: cambia(lotto.titolare, tardi, False),
        "accetta": lambda: Richiesta(lambda: invitations.decide_invitation_by_id(invite_id=tardi, user=lotto.arrivato, decision="accept")),
        "scollega": lambda: Richiesta(lambda: servizio.revoke_studio_connection(actor=lotto.titolare, studio_client_id=legame)),
    }[poi]()
    ferme(mondo, 1, richiesta)
    durante.riparte()
    reinviato = esito(reinvio)
    fatto = richiesta.fine()
    assert in_attesa(mondo) == sorted({"reinvia": [reinviato, fatto.get("id")], "scollega": [tardi, reinviato]}.get(poi, [reinviato]))


# ================================================================ 3. email, doppio clic e ciò che legge chi riceve


@pytest.fixture
def posta(mondo, monkeypatch):  # noqa: F811
    """Email finte. Ogni persona è riconosciuta dall'intestazione della richiesta, così più persone lavorano insieme."""
    casella = SimpleNamespace(messaggi=[], durante=lambda: None, parte=lambda numero: True)

    def spedisce(*, to_email, subject, body, **altro):
        casella.durante()
        gettone = re.search(r"/app/invite/(\w+)/accept/([\w-]+)", body)
        numero = mondo.uno("SELECT id FROM invites WHERE token_hash=%s", (invitations.token_hash(gettone[2]),))
        partita = casella.parte(numero)
        casella.messaggi.append((numero, gettone[0], partita))
        return partita, "" if partita else "smtp_delivery_failed"

    for modulo in (invitations_ui, studio_area, invitation_management):
        monkeypatch.setattr(modulo, "send_text_email", spedisce)
    persone = {}

    def chi_e(request):
        return dict(persone[request.headers["x-prova"]])

    monkeypatch.setattr(auth_core, "get_current_user", chi_e)
    codice = csrf_token_for_request(SimpleNamespace(cookies={}))

    def invia(persona, indirizzo, **campi):
        persone[str(persona["id"])] = persona
        return mondo.client.post(indirizzo, data={"csrf_token": codice, **campi}, headers={"origin": "http://testserver", "x-prova": str(persona["id"])})

    casella.invia = invia
    return casella


@pytest.mark.parametrize("dove", ["nuovo", "reinvio", "studio", "impostazioni", "impostazioni-reinvio"])
def test_nothing_is_held_while_the_email_leaves(mondo, posta, dove):  # noqa: F811
    """Mentre l'email parte, anche lentamente, lo stesso mittente può già fare un altro invito e nessuno aspetta."""
    lotto, visti = Lotto(mondo), []
    mittente = mondo.persona("studio") if dove == "studio" else lotto.titolare
    numero = invitations.create_invitation(invite_type="studio", inviter=lotto.titolare, recipient_email=lotto.arrivato["email"],
                                           winery_id=mondo.mia["id"], permissions=PERMESSI)
    mondo.db.execute("UPDATE users SET email_verified=1")

    def durante():
        aperte = mondo.uno("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND state LIKE 'idle in transaction%%'")
        visti.append((len(in_fila(mondo)), aperte))
        Richiesta(lambda: invitations.create_invitation(
            invite_type="winery" if dove == "studio" else "studio", inviter=mittente, recipient_email="altro@example.invalid",
            winery_id=None if dove == "studio" else mondo.mia["id"], permissions=PERMESSI)).fine()

    posta.durante = durante
    risposta = posta.invia(mittente, {
        "nuovo": "/app/invitations", "reinvio": f"/app/invitations/{numero['id']}/resend", "studio": "/studio/invite",
        "impostazioni": "/app/settings/studios/invite", "impostazioni-reinvio": f"/app/settings/studios/invites/{numero['token_hash']}/resend",
    }[dove], **{"nuovo": {"recipient_email": lotto.arrivato["email"], "invite_type": "studio"},
                "studio": {"winery_email": lotto.titolare["email"]}, "impostazioni": {"studio_email": lotto.arrivato["email"]}}.get(dove, {}))
    assert risposta.status_code < 400, risposta.text[-500:]
    assert visti == [(0, 0)] and len(posta.messaggi) == 1


@pytest.mark.parametrize("seconda_parte", [True, False], ids=["due-email", "seconda-non-partita"])
def test_a_double_click_leaves_one_invitation_and_its_link_works(mondo, posta, monkeypatch, seconda_parte):  # noqa: F811
    lotto = Lotto(mondo)
    campi = {"recipient_email": lotto.arrivato["email"], "invite_type": "label", "label_id": lotto.etichette[0]}
    posta.parte = lambda numero: seconda_parte or numero == mondo.uno("SELECT min(id) FROM invites")
    sosta = Sosta(monkeypatch, invitations, "_audit")
    prima = Richiesta(lambda: posta.invia(lotto.titolare, "/app/invitations", **campi))
    sosta.attesa(prima)
    dopo = Richiesta(lambda: posta.invia(lotto.titolare, "/app/invitations", **campi))
    ferme(mondo, 1, dopo)
    assert dopo.is_alive() and posta.messaggi == []
    sosta.riparte()
    pagine = [prima.fine(), dopo.fine()]
    sostituito, valido = (r["id"] for r in mondo.db.execute("SELECT id FROM invites ORDER BY id").fetchall())
    assert in_attesa(mondo) == [valido]
    link = {numero: indirizzo for numero, indirizzo, _ in posta.messaggi}
    assert sorted(link) == [sostituito, valido] and len(posta.messaggi) == 2
    # Ogni pagina mostra il proprio link; vale quello della richiesta arrivata per ultima.
    assert [p.status_code for p in pagine] == [200, 200] and link[sostituito] in pagine[0].text and link[valido] in pagine[1].text
    assert ("Email inviata" in pagine[1].text) is seconda_parte and ("Email non inviata" in pagine[1].text) is not seconda_parte
    aperto, chiuso = mondo.client.get(link[valido]), mondo.client.get(link[sostituito])
    assert aperto.status_code == 200 and "Sei stato invitato" in aperto.text
    assert chiuso.status_code == 410 and "Questo invito è stato revocato" in chiuso.text
    assert "Chiedi a chi ti ha invitato di mandartene uno nuovo." in chiuso.text and lotto.titolare["email"] not in chiuso.text
    # L'esito dell'email del primo non lo rimette in attesa; quello valido si può reinviare subito solo se la sua email non è partita.
    righe = mondo.db.execute("SELECT status,last_sent_at IS NULL AS mai FROM invites ORDER BY id").fetchall()
    assert righe == [{"status": "revoked", "mai": False}, {"status": "pending", "mai": not seconda_parte}]
    ancora = posta.invia(lotto.titolare, f"/app/invitations/{valido}/resend")
    assert ancora.status_code == (429 if seconda_parte else 200)


def test_two_equal_forms_one_after_the_other_did_the_same_before(mondo):  # noqa: F811
    """Che il secondo invito sostituisca il primo è la regola di sempre, non un effetto della fila."""
    for modulo in (di_prima(), invitations):
        lato = Lato(mondo, modulo)
        for _ in range(2):
            assert lato.prova(("crea", "label", 0, 1, 0, False))[0] == "ok"
        assert [r[1] for r in lato.stato()["inviti"]] == ["revoked", "pending"]


def test_a_double_click_on_resend_sends_one_email(mondo, posta, monkeypatch):  # noqa: F811
    lotto = Lotto(mondo)
    numero = crea(lotto, lotto.arrivato)["id"]
    sosta = Sosta(monkeypatch, invitations, "_create")
    prima = Richiesta(lambda: posta.invia(lotto.titolare, f"/app/invitations/{numero}/resend"))
    sosta.attesa(prima)
    dopo = Richiesta(lambda: posta.invia(lotto.titolare, f"/app/invitations/{numero}/resend"))
    ferme(mondo, 1, dopo)
    sosta.riparte()
    pagine = [prima.fine(), dopo.fine()]
    assert [p.status_code for p in pagine] == [200, 409] and "vale il link più recente" in pagine[1].text
    assert len(posta.messaggi) == 1 and in_attesa(mondo) == [posta.messaggi[0][0]]


# ================================================================ 4. più mittenti insieme


def test_many_senders_together(mondo, posta, capsys):  # noqa: F811
    """Due cantine e due studi si invitano a vicenda: nuovi inviti, reinvii, annullamenti, risposte, revoche, scollegamenti
    ed etichette nuove con invito. Tutto finisce, senza errori, con al massimo un invito valido per ogni scopo."""
    cantine, studi = [mondo.mia, mondo.altra], [mondo.persona("studio") for _ in range(2)]
    mondo.db.execute("UPDATE users SET email_verified=1")
    vini = [mondo.vino(cantina) for cantina in cantine]
    etichette = [[mondo.etichetta(vino) for _ in range(3)] for vino in vini]
    for cantina in cantine:
        mondo.collega(studi[0], cantina)
    persone = {p["id"]: p for p in (*studi, *(c["titolare"] for c in cantine))}
    esiti, tempi, penna, fine = Counter(), defaultdict(float), threading.Lock(), time.monotonic() + 12

    def vecchi(db, condizione, *valori):  # il limite orario non deve fermare la prova
        db.execute(f"UPDATE invites SET created_at=now()-interval '2 hours',last_sent_at=NULL WHERE {condizione}", valori)

    def scelto(db, caso, condizione):
        righe = db.execute(f"SELECT * FROM invites WHERE {condizione} ORDER BY id").fetchall()
        if not righe:
            raise HTTPException(404, "nessuno")
        return caso.choice(righe)

    def nuovo(db, caso):
        n, studio, tipo = caso.randrange(2), caso.choice(studi), caso.choice(["label", "label", "wine", "studio", "collaborator", "winery"])
        if tipo == "winery":
            fatto = invitations.create_invitation(invite_type=tipo, inviter=studio, recipient_email=cantine[n]["titolare"]["email"], winery_id=None,
                                                  permissions=PERMESSI)
        else:
            fatto = invitations.create_invitation(
                invite_type=tipo, inviter=cantine[n]["titolare"], recipient_email=studio["email"], winery_id=cantine[n]["id"], permissions=PERMESSI,
                wine_id=vini[n]["id"] if tipo == "wine" else None, label_id=caso.choice(etichette[n]) if tipo == "label" else None)
        vecchi(db, "id=%s", fatto["id"])

    def reinvia(db, caso):
        riga = scelto(db, caso, "status='pending'")
        fatto = invitations.revoke_or_resend(invite_id=riga["id"], actor=persone[riga["inviter_user_id"]], resend=True)
        invitations.record_delivery(invite_id=fatto["id"], sent=False)
        vecchi(db, "id=%s", fatto["id"])

    def annulla(db, caso):
        riga = scelto(db, caso, "status='pending'")
        invitations.revoke_or_resend(invite_id=riga["id"], actor=persone[riga["inviter_user_id"]])

    def risponde(db, caso):
        riga = scelto(db, caso, "status='pending'")
        persona = next(p for p in persone.values() if p["email"] == riga["invitee_email"])
        invitations.decide_invitation_by_id(invite_id=riga["id"], user=persona, decision=caso.choice(["accept", "accept", "reject"]))

    def revoca(db, caso):
        riga = scelto(db, caso, """status='accepted' AND EXISTS (
            SELECT 1 FROM invitation_grants g WHERE g.invitation_id=invites.id AND g.active)""")
        invitations.revoke_invitation_access(invite_id=riga["id"], actor=persone[riga["inviter_user_id"]])

    def scollega(db, caso):
        riga = db.execute("SELECT id,winery_id FROM studio_clients ORDER BY random() LIMIT 1").fetchone()
        if not riga:
            raise HTTPException(404, "nessuno")
        titolare = next(c["titolare"] for c in cantine if c["id"] == riga["winery_id"])
        servizio.revoke_studio_connection(actor=titolare, studio_client_id=riga["id"])

    def etichetta(db, caso):
        n = caso.randrange(2)
        risposta = posta.invia(cantine[n]["titolare"], "/app/new-label/create", wine_id=vini[n]["id"], studio_work_mode="invite",
                               invite_studio_email=caso.choice(studi)["email"], creation_key=f"{caso.getrandbits(128):032x}")
        assert risposta.status_code == 303, risposta.status_code
        vecchi(db, "label_id=%s", int(risposta.headers["location"].rsplit("/", 1)[1]))

    azioni = {nuovo: 7, reinvia: 6, annulla: 2, risponde: 5, revoca: 2, scollega: 1, etichetta: 2}

    def lavora(seme):
        caso = random.Random(seme)
        with psycopg.connect(mondo.db.info.dsn, password=mondo.db.info.password, autocommit=True, row_factory=dict_row) as db:
            while time.monotonic() < fine:
                azione, avvio = caso.choices(list(azioni), list(azioni.values()))[0], time.monotonic()
                try:
                    azione(db, caso)
                    voce = azione.__name__, "ok"
                except HTTPException as errore:
                    voce = azione.__name__, f"http {errore.status_code}"
                except Exception as errore:  # noqa: BLE001 - contato e mostrato sotto
                    voce = azione.__name__, f"ERRORE {type(errore).__name__}: {str(errore)[:500]}"
                with penna:
                    esiti[voce] += 1
                    tempi[azione.__name__] = max(tempi[azione.__name__], time.monotonic() - avvio)

    lavoratori = [threading.Thread(target=lavora, args=(n,), daemon=True) for n in range(12)]
    for lavoratore in lavoratori:
        lavoratore.start()
    for lavoratore in lavoratori:
        lavoratore.join(60)
        assert not lavoratore.is_alive(), "una richiesta non finisce"
    riepilogo = "\n".join(f"{n:5} {k[0]:9} {k[1]}" for k, n in sorted(esiti.items()))
    with capsys.disabled():
        print("\nPIÙ MITTENTI\n" + riepilogo + "\nattesa più lunga, secondi:", {k: round(v, 2) for k, v in sorted(tempi.items())})
    assert not [k for k in esiti if "ERRORE" in k[1]], riepilogo
    assert all(esiti[azione.__name__, "ok"] > 3 for azione in azioni), riepilogo
    assert in_fila(mondo) == []
    assert mondo.db.execute("""SELECT 1 FROM invites WHERE status='pending'
        GROUP BY inviter_user_id,lower(invitee_email),invite_type,winery_id,label_id,wine_id HAVING count(*)>1""").fetchall() == []
    # Nessun accesso oltre il collegamento, nessun invito accettato e poi risultato annullato.
    assert mondo.db.execute("""
        SELECT lc.id FROM label_collaborators lc JOIN wine_labels wl ON wl.id=lc.wine_label_id
        LEFT JOIN studio_clients sc ON sc.studio_user_id=lc.collaborator_user_id AND sc.winery_id=wl.winery_id
        WHERE lc.active AND (sc.id IS NULL OR NOT sc.can_view OR (lc.can_edit AND NOT sc.can_edit) OR lc.can_publish)""").fetchall() == []
    assert mondo.db.execute("SELECT id FROM invites WHERE accepted_at IS NOT NULL AND status<>'accepted'").fetchall() == []
