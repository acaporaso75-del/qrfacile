"""Più richieste sugli inviti della stessa persona finiscono sempre, una dopo l'altra (PostgreSQL, più connessioni)."""
import random
import threading
import time
from collections import Counter

import psycopg
import pytest
from fastapi import HTTPException
from psycopg.rows import dict_row
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g7_permessi_creazione import (  # noqa: F401 - altra e' una fixture condivisa
    Richiesta,
    altra,
)
from test_g9_affidamento import Lotto
from test_g9_stalli import attende
from test_g10_stallo import ferme

from qrfacile_app.services import collaboration_management as servizio
from qrfacile_app.services import invitations

pytestmark = pytest.mark.integration


class Sosta:
    """La prima richiesta che arriva a questa funzione si ferma lì, con i suoi blocchi, finché non riparte."""

    def __init__(self, monkeypatch, modulo, nome):
        originale, self.prima = getattr(modulo, nome), []
        self.arrivata, self.via = threading.Event(), threading.Event()

        def con_sosta(*valori, **altri):
            if not self.prima:
                self.prima.append(threading.current_thread())
                self.arrivata.set()
                assert self.via.wait(60)
            return originale(*valori, **altri)

        monkeypatch.setattr(modulo, nome, con_sosta)

    def attesa(self, richiesta):
        assert self.arrivata.wait(30), richiesta.errore

    def riparte(self):
        self.via.set()


def esito(richiesta):
    """Numero dell'invito, oppure 409 se qualcuno ha già risposto. Ogni altro errore fa fallire la prova."""
    richiesta.join(30)
    assert not richiesta.is_alive(), "una richiesta non finisce"
    if isinstance(richiesta.errore, HTTPException):
        return richiesta.errore.status_code
    assert richiesta.errore is None, richiesta.errore
    return richiesta.risposta["id"]


def crea(lotto, persona, etichetta=0):
    return invitations.create_invitation(
        invite_type="label", inviter=lotto.titolare, recipient_email=persona["email"], winery_id=lotto.mondo.mia["id"],
        label_id=lotto.etichette[etichetta], permissions={"can_view": True, "can_edit": False})


def cambia(titolare, numero, reinvia):
    return Richiesta(lambda: invitations.revoke_or_resend(invite_id=numero, actor=titolare, resend=reinvia))


def in_attesa(mondo):  # noqa: F811
    return [r["id"] for r in mondo.db.execute("SELECT id FROM invites WHERE status='pending' ORDER BY id").fetchall()]


def due_inviti_insieme(mondo, monkeypatch, crea_uno):  # noqa: F811
    """Due inviti uguali creati nello stesso istante: il primo prende il numero ma conferma per ultimo, se può.

    Restituisce le due richieste e il passaggio che fa confermare la prima.
    """
    sosta = Sosta(monkeypatch, invitations, "_audit")
    primo = Richiesta(crea_uno)
    sosta.attesa(primo)
    secondo = Richiesta(crea_uno)
    ferme(mondo, 1, secondo)
    if secondo.is_alive():  # si è messo in fila: finisce dopo il primo
        sosta.riparte()
    secondo.fine()

    def conferma():
        sosta.riparte()
        return primo.fine()["id"]

    return secondo.risposta["id"], conferma


@pytest.mark.parametrize("poi", ["reinvia", "annulla", "crea"])
def test_an_invitation_sent_again_meets_one_just_born(mondo, monkeypatch, poi):  # noqa: F811
    """Mentre un invito si reinvia ne compare uno uguale, nato prima, e un'altra richiesta li vuole entrambi."""
    lotto = Lotto(mondo)
    secondo, conferma = due_inviti_insieme(mondo, monkeypatch, lambda: crea(lotto, lotto.arrivato))
    sosta = Sosta(monkeypatch, invitations, "_create")
    reinvio = cambia(lotto.titolare, secondo, True)
    sosta.attesa(reinvio)  # tiene già gli inviti che ha visto
    primo = conferma()
    altro = Richiesta(lambda: crea(lotto, lotto.arrivato)) if poi == "crea" else cambia(lotto.titolare, primo, poi == "reinvia")
    ferme(mondo, 1, altro)
    sosta.riparte()
    nuovo, risposta = esito(reinvio), esito(altro)
    assert nuovo > secondo > primo
    # Il primo era già sostituito dal secondo: reinviarlo o annullarlo non cambia più nulla.
    assert risposta == 409 if poi != "crea" else risposta > nuovo
    assert in_attesa(mondo) == [risposta if poi == "crea" else nuovo]


def test_two_equal_invitations_already_there_are_taken_in_order(mondo, altra):  # noqa: F811
    """Due inviti uguali già in attesa, scritti in ordine inverso: chi annulla e chi ne crea un altro si mettono in fila."""
    lotto = Lotto(mondo)
    primo, secondo = crea(lotto, lotto.arrivato)["id"], crea(lotto, lotto.scelto)["id"]
    mondo.db.execute("UPDATE invites SET invitee_email=%s WHERE id=%s", (lotto.arrivato["email"], secondo))
    mondo.db.execute("UPDATE invites SET invitee_email=upper(invitee_email) WHERE id=%s", (primo,))  # ora è scritto per ultimo
    altra.execute("SELECT 1 FROM invites WHERE id=%s FOR UPDATE", (primo,))
    annulla = cambia(lotto.titolare, primo, False)
    attende(mondo, annulla, altra)
    nuovo = Richiesta(lambda: crea(lotto, lotto.arrivato))
    ferme(mondo, 2, nuovo)
    altra.commit()
    fatti = esito(annulla), esito(nuovo)
    assert fatti[0] == primo and in_attesa(mondo) == [fatti[1]]


def test_an_invitation_written_meanwhile_is_still_replaced(mondo, altra):  # noqa: F811
    """Si annota l'esito dell'email mentre nasce un invito uguale: il primo viene sostituito comunque."""
    lotto = Lotto(mondo)
    primo = crea(lotto, lotto.arrivato)["id"]
    altra.execute("UPDATE invites SET last_sent_at=now() WHERE id=%s", (primo,))
    nuovo = Richiesta(lambda: crea(lotto, lotto.arrivato))
    attende(mondo, nuovo, altra)
    altra.commit()
    numero = esito(nuovo)
    assert numero != primo and in_attesa(mondo) == [numero]


def test_the_disconnection_meets_the_studio_sending_again(mondo, monkeypatch):  # noqa: F811
    """La cantina scollega lo studio mentre lui crea e reinvia un invito alla stessa cantina."""
    titolare, studio = mondo.mia["titolare"], mondo.persona("studio")
    mondo.db.execute("UPDATE users SET email_verified=1")
    legame = mondo.collega(studio, mondo.mia)
    secondo, conferma = due_inviti_insieme(mondo, monkeypatch, lambda: invitations.create_invitation(
        invite_type="winery", inviter=studio, recipient_email=titolare["email"], winery_id=None,
        permissions={"can_view": True, "can_edit": True}))
    sosta = Sosta(monkeypatch, servizio, "close_studio_invitations")
    scollega = Richiesta(lambda: servizio.revoke_studio_connection(actor=titolare, studio_client_id=legame))
    sosta.attesa(scollega)
    primo = conferma()
    reinvio = cambia(studio, primo, True)
    ferme(mondo, 1, reinvio)
    sosta.riparte()
    assert esito(reinvio) == 409
    assert scollega.fine()["pending_invite_ids"] == [secondo]
    assert in_attesa(mondo) == []


def test_who_invites_somebody_else_does_not_wait(mondo, monkeypatch):  # noqa: F811
    """La fila riguarda solo chi invita: l'altra cantina, lo studio e la nuova etichetta con invito non aspettano."""
    lotto, studio = Lotto(mondo), mondo.persona("studio")
    mondo.db.execute("UPDATE users SET email_verified=1")
    vino = mondo.vino(mondo.altra)
    etichetta = mondo.etichetta(vino)
    sosta = Sosta(monkeypatch, invitations, "_audit")
    primo = Richiesta(lambda: crea(lotto, lotto.arrivato))
    sosta.attesa(primo)
    altri = [
        Richiesta(lambda: invitations.create_invitation(
            invite_type="label", inviter=mondo.altra["titolare"], recipient_email=lotto.arrivato["email"],
            winery_id=mondo.altra["id"], label_id=etichetta, permissions={"can_view": True})),
        Richiesta(lambda: invitations.create_invitation(
            invite_type="winery", inviter=studio, recipient_email=lotto.titolare["email"], winery_id=None,
            permissions={"can_view": True})),
        Richiesta(lambda: mondo.invia(
            lotto.titolare, "/app/new-label/create", wine_id=lotto.vino["id"], studio_work_mode="invite",
            invite_studio_email="nuovo@example.invalid", creation_key="k" * 32)),
    ]
    for richiesta in altri:
        richiesta.fine()
    assert altri[2].risposta.status_code == 303 and "/app/label/" in altri[2].risposta.headers["location"]
    assert primo.is_alive()
    sosta.riparte()
    assert primo.fine()["status"] == "pending"
    assert len(in_attesa(mondo)) == 4


def test_many_requests_on_the_same_invitations(mondo, capsys):  # noqa: F811
    """Dieci richieste insieme sugli inviti di una sola persona: nuovi, reinviati, annullati, accettati ed email inviate."""
    lotto = Lotto(mondo)
    lotto.etichette += [mondo.etichetta(lotto.vino) for _ in range(6)]
    esiti, penna, fine = Counter(), threading.Lock(), time.monotonic() + 6

    def scelto(db, caso):
        righe = db.execute("SELECT id FROM invites WHERE status='pending' ORDER BY id").fetchall()
        return caso.choice(righe)["id"] if righe else 0

    def nuovo(db, caso):
        numero = crea(lotto, lotto.arrivato, caso.randrange(8))["id"]
        # Il limite orario non deve fermare la prova.
        db.execute("UPDATE invites SET created_at=now()-interval '2 hours' WHERE id=%s", (numero,))

    def reinvia(db, caso):
        numero = invitations.revoke_or_resend(invite_id=scelto(db, caso), actor=lotto.titolare, resend=True)["id"]
        invitations.record_delivery(invite_id=numero, sent=False)
        db.execute("UPDATE invites SET created_at=now()-interval '2 hours' WHERE id=%s", (numero,))

    def annulla(db, caso):
        invitations.revoke_or_resend(invite_id=scelto(db, caso), actor=lotto.titolare)

    def accetta(db, caso):
        invitations.decide_invitation_by_id(invite_id=scelto(db, caso), user=lotto.arrivato, decision="accept")

    def lavora(seme):
        caso = random.Random(seme)
        with psycopg.connect(mondo.db.info.dsn, password=mondo.db.info.password, autocommit=True, row_factory=dict_row) as db:
            while time.monotonic() < fine:
                azione = caso.choices([nuovo, reinvia, annulla, accetta], [6, 5, 1, 2])[0]
                try:
                    azione(db, caso)
                    voce = azione.__name__, "ok"
                except HTTPException as errore:
                    voce = azione.__name__, f"http {errore.status_code}"
                except Exception as errore:  # noqa: BLE001 - contato e mostrato sotto
                    voce = azione.__name__, f"ERRORE {type(errore).__name__}: {str(errore)[:500]}"
                with penna:
                    esiti[voce] += 1

    lavoratori = [threading.Thread(target=lavora, args=(n,), daemon=True) for n in range(10)]
    for lavoratore in lavoratori:
        lavoratore.start()
    for lavoratore in lavoratori:
        lavoratore.join(60)
        assert not lavoratore.is_alive(), "una richiesta non finisce"
    riepilogo = "\n".join(f"{n:5} {k[0]:8} {k[1]}" for k, n in sorted(esiti.items()))
    with capsys.disabled():
        print("\nINVITI CONTESI\n" + riepilogo)
    assert not [k for k in esiti if "ERRORE" in k[1]], riepilogo
    assert all(esiti[nome, "ok"] > 10 for nome in ("nuovo", "reinvia", "accetta")), riepilogo
    # Per ogni etichetta resta al massimo un invito valido.
    assert mondo.db.execute("SELECT label_id FROM invites WHERE status='pending' GROUP BY label_id HAVING count(*)>1").fetchall() == []
