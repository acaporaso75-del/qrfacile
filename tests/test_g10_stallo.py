"""Lotto, etichetta singola e accettazione restano in fila anche mentre qualcuno salva la stessa etichetta.

Un salvataggio che sposta la riga in un'altra pagina (o ne scrive un testo lungo) può far perdere a PostgreSQL i
blocchi FOR KEY SHARE presi in quell'istante, compresi quelli delle chiavi esterne:
https://www.postgresql.org/message-id/flat/ce8b11dd-5908-45ac-bb3a-4ccfd5f88cf5@iki.fi
Perciò l'ordine non può dipendere solo da quel blocco. Ogni caso è ripetuto senza salvataggio, come confronto.
"""
import secrets
import time

import psycopg
import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g7_permessi_creazione import Richiesta, altra  # noqa: F401 - altra e' una fixture condivisa
from test_g9_affidamento import Lotto
from test_g9_stalli import attende, terza  # noqa: F401 - terza e' una fixture condivisa

from qrfacile_app.services import collaboration_management as servizio
from qrfacile_app.services import invitations

pytestmark = pytest.mark.integration
SALVA = pytest.mark.parametrize("salvataggio", [False, True], ids=["senza-salvataggio", "con-salvataggio"])


class Salvataggio:
    """Un salvataggio dell'etichetta fermo a metà: ha segnato la riga e sta scrivendo il testo lungo."""

    def __init__(self, mondo, altra, etichetta, acceso):  # noqa: F811
        self.altra, self.richiesta = altra, None
        if not acceso:
            return
        # Ricostruire l'indice dei testi lunghi, senza confermare, ferma chi ne sta scrivendo uno.
        testi = mondo.uno("SELECT reltoastrelid::regclass::text FROM pg_class WHERE oid='wine_labels'::regclass")
        altra.execute(f"REINDEX TABLE {testi}")

        def salva():
            with psycopg.connect(mondo.db.info.dsn, password=mondo.db.info.password, autocommit=True) as db:
                db.execute("UPDATE wine_labels SET title_override=%s WHERE id=%s", (secrets.token_hex(8000), etichetta))

        self.richiesta = Richiesta(salva)
        attende(mondo, self.richiesta, altra)

    def finisce(self):
        self.altra.commit()
        if self.richiesta:
            self.richiesta.fine()


def ferme(mondo, quante, richiesta):  # noqa: F811
    """Prosegue quando ci sono almeno `quante` richieste in attesa, oppure quando questa ha già finito."""
    limite = time.monotonic() + 20
    while richiesta.is_alive() and mondo.uno(
        "SELECT count(*) FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid))>0"
    ) < quante:
        assert time.monotonic() < limite, "le richieste non sono ferme"
        time.sleep(0.02)


def due_studi(mondo):  # noqa: F811
    """Due etichette, ciascuna affidata agli stessi due studi."""
    lotto = Lotto(mondo)
    for numero in lotto.etichette:
        mondo.db.execute("""INSERT INTO label_collaborators (wine_label_id,collaborator_user_id,role,can_view)
                            VALUES (%s,%s,'studio',TRUE)""", (numero, lotto.scelto["id"]))
    return lotto


def affidati(lotto):
    return sorted((lotto.etichette.index(r["wine_label_id"]), r["collaborator_user_id"]) for r in lotto.mondo.db.execute(
        "SELECT wine_label_id,collaborator_user_id FROM label_collaborators WHERE active").fetchall())


def tutto_il_lotto(lotto, valore):
    return Richiesta(lambda: lotto.mondo.invia(
        lotto.titolare, f"/app/wine/{lotto.vino['id']}/management/set", management_value=valore))


def tiene(conn, etichetta, persona):
    conn.execute("SELECT 1 FROM label_collaborators WHERE wine_label_id=%s AND collaborator_user_id=%s AND active FOR UPDATE",
                 (etichetta, persona["id"]))


@SALVA
def test_the_lot_and_one_label_do_not_block_each_other(mondo, altra, terza, salvataggio):  # noqa: F811
    lotto = due_studi(mondo)
    prima_etichetta, etichetta = lotto.etichette
    salva = Salvataggio(mondo, altra, etichetta, salvataggio)
    tiene(terza, prima_etichetta, lotto.prima)
    tutte = tutto_il_lotto(lotto, f"studio:{lotto.prima['id']}")
    attende(mondo, tutte, terza)
    salva.finisce()
    singola = Richiesta(lambda: servizio.assign_studio_to_label(
        actor=lotto.titolare, label_id=etichetta, studio_user_id=lotto.scelto["id"]))
    ferme(mondo, 2, singola)
    terza.commit()
    risposta = tutte.fine()
    assert risposta.status_code == 303 and "msg=" in risposta.headers["location"]
    assert singola.fine()["new_studio"]["studio_user_id"] == lotto.scelto["id"]
    # Come le due azioni in fila: prima il lotto, poi la singola etichetta.
    assert affidati(lotto) == [(0, lotto.prima["id"]), (1, lotto.scelto["id"])]


@SALVA
def test_the_winery_takes_the_lot_back_before_the_single_label(mondo, altra, terza, salvataggio):  # noqa: F811
    lotto = due_studi(mondo)
    prima_etichetta, etichetta = lotto.etichette
    salva = Salvataggio(mondo, altra, etichetta, salvataggio)
    tiene(terza, prima_etichetta, lotto.prima)
    tutte = tutto_il_lotto(lotto, "self")
    attende(mondo, tutte, terza)
    salva.finisce()
    singola = Richiesta(lambda: servizio.assign_studio_to_label(
        actor=lotto.titolare, label_id=etichetta, studio_user_id=lotto.prima["id"]))
    ferme(mondo, 2, singola)
    terza.commit()
    risposta = tutte.fine()
    assert risposta.status_code == 303 and "msg=" in risposta.headers["location"]
    assert singola.fine()["new_studio"]["studio_user_id"] == lotto.prima["id"]
    assert affidati(lotto) == [(1, lotto.prima["id"])]


@SALVA
def test_an_acceptance_and_the_single_label_stay_in_line(mondo, altra, terza, salvataggio):  # noqa: F811
    """La cantina riprende un'etichetta mentre uno studio nuovo la accetta: prima finisce chi è arrivato prima."""
    lotto = Lotto(mondo)
    etichetta = lotto.etichette[1]
    invito = invitations.create_invitation(
        invite_type="label", inviter=lotto.titolare, recipient_email=lotto.arrivato["email"], winery_id=mondo.mia["id"],
        label_id=etichetta, permissions={"can_view": True, "can_edit": False})
    salva = Salvataggio(mondo, altra, etichetta, salvataggio)
    terza.execute("LOCK TABLE audit_log IN SHARE MODE")  # l'accettazione si ferma poco prima di confermare
    accetta = Richiesta(lambda: invitations.decide_invitation(raw=invito["raw_token"], user=lotto.arrivato, decision="accept"))
    ferme(mondo, 2 if salvataggio else 1, accetta)
    salva.finisce()
    attende(mondo, accetta, terza)
    tiene(altra, etichetta, lotto.prima)
    ritira = Richiesta(lambda: servizio.clear_label_collaboration(actor=lotto.titolare, label_id=etichetta))
    ferme(mondo, 2, ritira)
    terza.commit()
    assert accetta.fine()["status"] == "accepted"
    altra.commit()
    assert ritira.fine()["new_studio"] is None
    assert affidati(lotto) == [(0, lotto.prima["id"])]


def test_a_link_born_meanwhile_is_held_until_the_end(mondo, altra, terza):  # noqa: F811
    """Il collegamento nasce mentre lo studio accetta, poi la cantina ne riduce il profilo: vince il limite più basso."""
    lotto = Lotto(mondo)
    invito = invitations.create_invitation(
        invite_type="label", inviter=lotto.titolare, recipient_email=lotto.arrivato["email"], winery_id=mondo.mia["id"],
        label_id=lotto.etichette[1], permissions={"can_view": True, "can_edit": True})
    legame = altra.execute("""INSERT INTO studio_clients (studio_user_id,winery_id,can_view,can_edit,can_create,created_at)
                              VALUES (%s,%s,TRUE,TRUE,FALSE,1) RETURNING id""", (lotto.arrivato["id"], mondo.mia["id"])).fetchone()[0]
    terza.execute("LOCK TABLE audit_log IN SHARE MODE")
    accetta = Richiesta(lambda: invitations.decide_invitation(raw=invito["raw_token"], user=lotto.arrivato, decision="accept"))
    attende(mondo, accetta, altra)
    altra.commit()
    attende(mondo, accetta, terza)
    profilo = Richiesta(lambda: servizio.update_studio_connection_profile(
        actor=lotto.titolare, studio_client_id=legame, profile="view"))
    ferme(mondo, 2, profilo)
    terza.commit()
    assert accetta.fine()["status"] == "accepted" and profilo.fine()
    assert mondo.db.execute("SELECT can_view,can_edit,can_media FROM label_collaborators WHERE collaborator_user_id=%s AND active",
                            (lotto.arrivato["id"],)).fetchall() == [{"can_view": True, "can_edit": False, "can_media": False}]


def test_no_grant_stays_open_without_a_link(mondo):  # noqa: F811
    """Due etichette per invito: ritirata la prima e revocata la seconda, il collegamento finisce e con lui le concessioni."""
    lotto = Lotto(mondo)
    inviti = [invitations.create_invitation(
        invite_type="label", inviter=lotto.titolare, recipient_email=lotto.arrivato["email"], winery_id=mondo.mia["id"],
        label_id=numero, permissions={"can_view": True, "can_edit": False}) for numero in lotto.etichette]
    for invito in inviti:
        invitations.decide_invitation(raw=invito["raw_token"], user=lotto.arrivato, decision="accept")
    servizio.clear_label_collaboration(actor=lotto.titolare, label_id=lotto.etichette[0])
    assert mondo.uno("SELECT count(*) FROM studio_clients WHERE studio_user_id=%s", (lotto.arrivato["id"],)) == 1
    invitations.revoke_invitation_access(invite_id=inviti[1]["id"], actor=lotto.titolare)
    assert mondo.uno("SELECT count(*) FROM studio_clients WHERE studio_user_id=%s", (lotto.arrivato["id"],)) == 0
    assert mondo.uno("SELECT count(*) FROM invitation_grants WHERE active AND user_id=%s", (lotto.arrivato["id"],)) == 0
