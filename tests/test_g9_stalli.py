"""Due richieste sugli stessi accessi si mettono in fila, senza fermarsi a vicenda (PostgreSQL, più connessioni)."""
import time
from contextlib import closing

import psycopg
import pytest
from fastapi import HTTPException
from psycopg.rows import dict_row
from test_g4_accesso_vino_nuovo import RADICE, assegnazioni, mondo  # noqa: F401 - mondo e' una fixture condivisa
from test_g5_admin_cantina import conta
from test_g7_permessi_creazione import Richiesta, altra, ferma  # noqa: F401 - altra e' una fixture condivisa
from test_g8_blocchi import Invito

from qrfacile_app import premium_ui
from qrfacile_app.db import pg
from qrfacile_app.services import collaboration_management as servizio
from qrfacile_app.services import invitations
from qrfacile_app.shield import wine as shield

pytestmark = pytest.mark.integration


def attende(mondo, richiesta, conn):  # noqa: F811
    """Prosegue quando una richiesta è ferma proprio dietro a questa connessione."""
    limite = time.monotonic() + 20
    while not mondo.uno("SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))", (conn.info.backend_pid,)):
        assert richiesta.is_alive(), "la richiesta non ha aspettato"
        assert time.monotonic() < limite, "nessuna richiesta in attesa"
        time.sleep(0.02)


def in_due(mondo):  # noqa: F811
    """Prosegue quando due richieste sono ferme."""
    limite = time.monotonic() + 20
    while mondo.uno("SELECT count(*) FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid))>0") < 2:
        assert time.monotonic() < limite, "le due richieste non sono ferme"
        time.sleep(0.02)


def libera(mondo, tabella, numero):  # noqa: F811
    """Nessuno tiene questa riga: altrimenti PostgreSQL risponde subito con un errore."""
    mondo.db.execute(f"SELECT 1 FROM {tabella} WHERE id=%s FOR UPDATE NOWAIT", (numero,))


@pytest.fixture
def terza(altra, local_test_database_url):  # noqa: F811
    with closing(psycopg.connect(local_test_database_url)) as conn:
        yield conn


# ---------------------------------------------------------------- approvazione Shield e nuova etichetta


@pytest.fixture
def approva(mondo, monkeypatch):  # noqa: F811
    """La vera approvazione, come la chiama la pagina; solo il contenuto da firmare è già pronto."""
    mondo.db.execute((RADICE / "sql/2026_shield_v1.sql").read_text(encoding="utf-8"))
    monkeypatch.setenv("SHIELD_WINE_KEY", "k" * 40)
    vino, admin = mondo.vino(mondo.mia), mondo.persona("admin")
    mondo.db.execute("UPDATE qr_items SET status='attiva' WHERE id=%s", (vino["qr"],))
    dati = {"identity": [str(v) for v in (mondo.mia["titolare"]["id"], mondo.mia["id"], vino["qr"], vino["id"], vino["slug"], None, "L1")],
            "pages": {"it": "prova"}}

    def candidato(db, slug, actor):
        db.execute("SELECT 1 FROM qr_items").fetchall()
        return dati, "impronta"

    def esegui():
        with pg() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            return shield.approve(db, vino["slug"], admin["id"], "impronta")

    monkeypatch.setattr(shield, "candidate", candidato)
    esegui.vino = vino
    return esegui


@pytest.mark.parametrize("chiave", ["", "k" * 32], ids=["senza-chiave", "con-chiave"])
def test_the_approval_waits_for_the_new_label(mondo, monkeypatch, approva, chiave):  # noqa: F811
    originale, richieste = premium_ui._lock_label_creation, []

    def con_incontro(*valori):
        originale(*valori)
        richieste.append(Richiesta(approva))
        ferma(mondo, richieste[0])

    monkeypatch.setattr(premium_ui, "_lock_label_creation", con_incontro)
    risposta = mondo.invia(mondo.mia["titolare"], "/app/new-label/create", wine_id=approva.vino["id"],
                           studio_work_mode="self", creation_key=chiave)
    assert risposta.status_code == 303 and conta(mondo, "wine_labels") == 1
    if chiave:  # la scheda del QR è cambiata durante l'attesa: si ripete il riesame, senza salvare nulla
        richieste[0].join(30)
        assert isinstance(richieste[0].errore, HTTPException) and richieste[0].errore.status_code == 409
    else:
        assert richieste[0].fine()
    assert conta(mondo, "shield_wine_labels") == (0 if chiave else 1)


def test_the_new_label_waits_for_the_approval(mondo, monkeypatch, approva):  # noqa: F811
    originale, richieste = shield.emit, []

    def con_incontro(*valori, **altri):
        richieste.append(Richiesta(lambda: mondo.invia(
            mondo.mia["titolare"], "/app/new-label/create", wine_id=approva.vino["id"], studio_work_mode="self", creation_key="k" * 32)))
        ferma(mondo, richieste[0])
        return originale(*valori, **altri)

    monkeypatch.setattr(shield, "emit", con_incontro)
    assert approva()
    assert richieste[0].fine().status_code == 303
    assert (conta(mondo, "wine_labels"), conta(mondo, "shield_wine_labels")) == (1, 1)


# ---------------------------------------------------------------- revoca o scollegamento e inviti


class Legame:
    """Uno studio collegato con un invito, con un'etichetta affidata; la cantina può toglierlo in due modi."""

    def __init__(self, mondo):  # noqa: F811
        self.mondo, self.titolare, self.studio = mondo, mondo.mia["titolare"], mondo.persona("studio")
        self.vino = mondo.vino(mondo.mia)
        mondo.db.execute("UPDATE users SET email_verified=1")
        self.primo = self.invita("studio")
        self.accetta(self.primo)
        self.etichetta = mondo.etichetta(self.vino, self.studio)
        self.numero = mondo.uno("SELECT id FROM studio_clients WHERE studio_user_id=%s", (self.studio["id"],))

    def invita(self, tipo, **altri):
        return invitations.create_invitation(
            invite_type=tipo, inviter=self.titolare, recipient_email=self.studio["email"], winery_id=self.mondo.mia["id"],
            permissions={"can_view": True, "can_edit": True}, **altri)

    def accetta(self, invito, persona=None):
        return invitations.decide_invitation_by_id(invite_id=invito["id"], user=persona or self.studio, decision="accept")

    def togli(self, modo):
        if modo == "scollega":
            return servizio.revoke_studio_connection(actor=self.titolare, studio_client_id=self.numero)
        return invitations.revoke_invitation_access(invite_id=self.primo["id"], actor=self.titolare)

    def durante_la_chiusura(self, monkeypatch, azione):
        """`azione` parte quando la revoca ha già tolto il collegamento e sta per annullare gli inviti in attesa."""
        chiudi, richieste = invitations.close_studio_invitations, []

        def con_incontro(*valori, **altri):
            richieste.append(Richiesta(azione))
            ferma(self.mondo, richieste[0])
            return chiudi(*valori, **altri)

        monkeypatch.setattr(invitations, "close_studio_invitations", con_incontro)
        monkeypatch.setattr(servizio, "close_studio_invitations", con_incontro)
        return richieste

    def senza_accesso(self):
        return (assegnazioni(self.mondo, self.vino) == [] and conta(self.mondo, "studio_clients") == 0
                and self.mondo.uno("SELECT count(*) FROM invitation_grants WHERE active") == 0)

    def ultimo(self):
        return {"id": self.mondo.uno("SELECT max(id) FROM invites")}


MODI = pytest.mark.parametrize("modo", ["scollega", "revoca"])


def rifiutata(richiesta):
    richiesta.join(30)
    assert not richiesta.is_alive() and isinstance(richiesta.errore, HTTPException), richiesta.errore
    return richiesta.errore.status_code


@MODI
@pytest.mark.parametrize("nascita", ["vino", "etichetta", "cantina", "nuova-etichetta", "nuovo-lotto"])
def test_an_invitation_born_during_the_revocation_does_not_stop_it(mondo, monkeypatch, modo, nascita):  # noqa: F811
    """L'invito nuovo è una decisione successiva della cantina: vale solo per ciò che dice, dopo la revoca."""
    legame = Legame(mondo)
    invito = {"studio_work_mode": "invite", "invite_studio_email": legame.studio["email"]}
    if nascita == "nuovo-lotto":
        master = mondo.uno("INSERT INTO wines_master (winery_id,name,created_at,updated_at) VALUES (%s,'Fiano',1,1) RETURNING id",
                           (mondo.mia["id"],))
        mondo.db.execute("INSERT INTO credit_ledger (user_id,credit_type,delta,reason,created_at) VALUES (%s,'wine',3,'prova',1)",
                         (legame.titolare["id"],))

    def nasce():
        if nascita == "vino":
            return legame.invita("wine", wine_id=legame.vino["id"])
        if nascita == "etichetta":
            return legame.invita("label", label_id=legame.etichetta)
        if nascita == "cantina":
            return legame.invita("studio")
        if nascita == "nuova-etichetta":
            risposta = mondo.invia(legame.titolare, "/app/new-label/create", wine_id=legame.vino["id"], **invito)
        else:
            risposta = mondo.invia(legame.titolare, "/app/new-wine", winery_id=mondo.mia["id"], wine_master_id=master,
                                   volume_ml="750", **invito)
        assert risposta.status_code == 303, risposta.text
        return legame.ultimo()

    richieste = legame.durante_la_chiusura(monkeypatch, lambda: legame.accetta(nasce()))
    assert legame.togli(modo)
    assert richieste[0].fine()["status"] == "accepted"
    affidate = {"vino": 1, "etichetta": 1, "nuova-etichetta": 1}.get(nascita, 0)
    assert assegnazioni(mondo, legame.vino) == [(legame.studio["id"], True, True, False)] * affidate
    assert mondo.uno("SELECT count(*) FROM invitation_grants WHERE active AND invitation_id=%s", (legame.primo["id"],)) == 0
    assert conta(mondo, "studio_clients") == 1


@MODI
def test_an_invitation_sent_by_the_studio_during_the_revocation_is_cancelled(mondo, monkeypatch, modo):  # noqa: F811
    legame = Legame(mondo)

    def dallo_studio():
        fatto = invitations.create_invitation(
            invite_type="winery", inviter=legame.studio, recipient_email=legame.titolare["email"], winery_id=None,
            permissions={"can_view": True, "can_edit": True})
        return legame.accetta(fatto, legame.titolare)

    richieste = legame.durante_la_chiusura(monkeypatch, dallo_studio)
    assert legame.togli(modo)
    assert rifiutata(richieste[0]) == 409
    assert legame.senza_accesso() and mondo.uno("SELECT count(*) FROM invites WHERE status='pending'") == 0


@MODI
def test_a_waiting_invitation_accepted_during_the_revocation_is_cancelled(mondo, monkeypatch, modo):  # noqa: F811
    legame = Legame(mondo)
    attesa = legame.invita("wine", wine_id=legame.vino["id"])
    richieste = legame.durante_la_chiusura(monkeypatch, lambda: legame.accetta(attesa))
    assert legame.togli(modo)
    assert rifiutata(richieste[0]) == 409 and legame.senza_accesso()


@pytest.mark.parametrize("tipo", ["wine", "winery"])
def test_the_disconnection_also_removes_what_is_being_accepted(mondo, monkeypatch, tipo):  # noqa: F811
    legame = Legame(mondo)
    if tipo == "wine":
        attesa, chi = legame.invita("wine", wine_id=legame.vino["id"]), legame.studio
    else:
        attesa, chi = invitations.create_invitation(
            invite_type="winery", inviter=legame.studio, recipient_email=legame.titolare["email"], winery_id=None,
            permissions={"can_view": True, "can_edit": True}), legame.titolare
    annota, richieste = invitations._audit, []

    def con_incontro(cur, azione, *altri):
        annota(cur, azione, *altri)
        if azione == "invitation_accepted":
            richieste.append(Richiesta(lambda: legame.togli("scollega")))
            ferma(mondo, richieste[0])

    monkeypatch.setattr(invitations, "_audit", con_incontro)
    assert legame.accetta(attesa, chi)["status"] == "accepted"
    assert richieste[0].fine() and legame.senza_accesso()


@MODI
def test_an_invitation_sent_again_and_the_revocation_both_finish(mondo, monkeypatch, modo):  # noqa: F811
    legame = Legame(mondo)
    attesa = legame.invita("wine", wine_id=legame.vino["id"])
    crea, richieste = invitations._create, []

    def con_incontro(*valori, **altri):
        richieste.append(Richiesta(lambda: legame.togli(modo)))
        ferma(mondo, richieste[0])
        return crea(*valori, **altri)

    monkeypatch.setattr(invitations, "_create", con_incontro)
    assert invitations.revoke_or_resend(invite_id=attesa["id"], actor=legame.titolare, resend=True)["status"] == "pending"
    assert richieste[0].fine() and legame.senza_accesso()
    assert mondo.uno("SELECT count(*) FROM invites WHERE status='pending'") == 0


# ---------------------------------------------------------------- una sola etichetta e profilo dello studio


@pytest.mark.parametrize("altro", ["accetta", "annulla", "reinvia"])
def test_an_invitation_sent_again_is_answered_only_once(mondo, monkeypatch, altro):  # noqa: F811
    """Mentre si accetta un invito reinviato, chi vuole cambiarlo aspetta e trova la risposta già data."""
    invito = Invito(mondo, accettato=False)
    numero = invitations.revoke_or_resend(invite_id=invito.fatto["id"], actor=invito.titolare, resend=True)["id"]

    def accetta():
        return invitations.decide_invitation_by_id(invite_id=numero, user=invito.studio, decision="accept")

    ricorda, richieste, in_attesa = invitations._remember_link, [], []
    seconda = accetta if altro == "accetta" else lambda: invitations.revoke_or_resend(
        invite_id=numero, actor=invito.titolare, resend=altro == "reinvia")

    def con_incontro(cur, **valori):
        ricorda(cur, **valori)
        richieste.append(Richiesta(seconda))
        ferma(mondo, richieste[0])
        in_attesa.append(richieste[0].is_alive())

    monkeypatch.setattr(invitations, "_remember_link", con_incontro)
    assert accetta()["status"] == "accepted"
    if altro == "accetta":
        assert richieste[0].fine()["status"] == "accepted"
    else:
        rifiutata(richieste[0])
    assert in_attesa == [True], "la seconda richiesta non ha aspettato"
    assert mondo.db.execute("SELECT status FROM invites ORDER BY id").fetchall() == [{"status": "revoked"}, {"status": "accepted"}]
    assert conta(mondo, "invitation_grants") == 2 and conta(mondo, "label_collaborators") == 1


class Etichette:
    """Due etichette, ognuna affidata agli stessi due studi; un terzo studio è collegato e non ne ha."""

    def __init__(self, mondo):  # noqa: F811
        self.mondo, self.titolare, self.vino = mondo, mondo.mia["titolare"], mondo.vino(mondo.mia)
        self.a, self.b, self.nuovo = (mondo.persona("studio") for _ in range(3))
        self.legami = {p["id"]: mondo.collega(p, mondo.mia) for p in (self.a, self.b, self.nuovo)}
        self.numeri = [mondo.etichetta(self.vino) for _ in range(2)]
        # Le righe sono scritte in ordine opposto: chi scorre l'etichetta e chi scorre lo studio si incrociano.
        for etichetta, persone in zip(self.numeri, ((self.b, self.a), (self.a, self.b)), strict=True):
            for persona in persone:
                self.affidata(mondo.db, etichetta, persona)

    @staticmethod
    def affidata(conn, etichetta, persona):
        conn.execute("""INSERT INTO label_collaborators (wine_label_id,collaborator_user_id,role,can_view,can_edit)
                        VALUES (%s,%s,'studio',TRUE,TRUE)""", (etichetta, persona["id"]))

    def cambia(self, servizio_scelto, etichetta):
        if servizio_scelto == "ritiro":
            return Richiesta(lambda: servizio.clear_label_collaboration(actor=self.titolare, label_id=etichetta))
        return Richiesta(lambda: servizio.assign_studio_to_label(
            actor=self.titolare, label_id=etichetta, studio_user_id=self.nuovo["id"]))

    def riduci(self, conn, etichetta, persona):
        """Il cambio di profilo, una riga alla volta: il servizio vero le prende con una sola istruzione, in ordine non deciso."""
        conn.execute("UPDATE label_collaborators SET can_edit=FALSE WHERE wine_label_id=%s AND collaborator_user_id=%s AND active",
                     (etichetta, persona["id"]))

    def finali(self, servizio_scelto, etichette):
        return [(self.nuovo["id"], True, True, False)] * (etichette if servizio_scelto == "affidamento" else 0)


SERVIZI = pytest.mark.parametrize("scelto", ["affidamento", "ritiro"])


@SERVIZI
def test_labels_and_profiles_in_opposite_order_all_finish(mondo, altra, terza, monkeypatch, scelto):  # noqa: F811
    casi = Etichette(mondo)
    # Così ogni istruzione scorre le righe nell'ordine in cui sono scritte, che è quello della prova.
    monkeypatch.setenv("PGOPTIONS", "-c enable_indexscan=off -c enable_bitmapscan=off -c enable_indexonlyscan=off")
    for conn, persona, etichetta in ((altra, casi.a, casi.numeri[0]), (terza, casi.b, casi.numeri[1])):
        conn.execute("SELECT 1 FROM studio_clients WHERE id=%s FOR UPDATE", (casi.legami[persona["id"]],))
        casi.riduci(conn, etichetta, persona)
    richieste = [casi.cambia(scelto, casi.numeri[0])]
    attende(mondo, richieste[0], altra)
    richieste.append(casi.cambia(scelto, casi.numeri[1]))
    in_due(mondo)

    def finisci(conn, etichetta, persona):
        casi.riduci(conn, etichetta, persona)
        conn.commit()

    profili = [Richiesta(lambda: finisci(altra, casi.numeri[1], casi.a)), Richiesta(lambda: finisci(terza, casi.numeri[0], casi.b))]
    for richiesta in (*profili, *richieste):
        richiesta.fine()
    assert assegnazioni(mondo, casi.vino) == casi.finali(scelto, 2)


@SERVIZI
def test_a_single_label_waits_for_the_profile_without_holding_anything(mondo, altra, scelto):  # noqa: F811
    casi = Etichette(mondo)
    altra.execute("UPDATE studio_clients SET can_edit=FALSE WHERE id=%s", (casi.legami[casi.a["id"]],))
    richiesta = casi.cambia(scelto, casi.numeri[0])
    attende(mondo, richiesta, altra)
    libera(mondo, "wine_labels", casi.numeri[0])
    # Quelle di chi cambia profilo le tiene il cambio stesso: contano tutte le altre.
    for riga in mondo.db.execute("SELECT id FROM label_collaborators WHERE collaborator_user_id<>%s", (casi.a["id"],)).fetchall():
        libera(mondo, "label_collaborators", riga["id"])
    altra.commit()
    richiesta.fine()
    assert mondo.uno("SELECT count(*) FROM label_collaborators WHERE active AND wine_label_id=%s",
                     (casi.numeri[0],)) == len(casi.finali(scelto, 1))


@SERVIZI
def test_a_studio_arrived_meanwhile_is_taken_in_order_too(mondo, altra, terza, scelto):  # noqa: F811
    """Mentre si aspetta l'etichetta arriva un altro studio: si lascia tutto e si riparte dal suo collegamento."""
    casi = Etichette(mondo)
    arrivato = mondo.persona("studio")
    legame = mondo.collega(arrivato, mondo.mia)
    etichetta = casi.numeri[0]
    terza.execute("SELECT 1 FROM studio_clients WHERE id=%s FOR UPDATE", (legame,))
    casi.affidata(altra, etichetta, arrivato)
    richiesta = casi.cambia(scelto, etichetta)
    attende(mondo, richiesta, altra)
    altra.commit()
    attende(mondo, richiesta, terza)
    libera(mondo, "wine_labels", etichetta)
    terza.commit()
    richiesta.fine()
    assert mondo.uno("SELECT count(*) FROM label_collaborators WHERE active AND wine_label_id=%s AND collaborator_user_id<>%s",
                     (etichetta, casi.nuovo["id"])) == 0


@pytest.mark.parametrize("cambio", ["view", "scollega"])
def test_a_change_during_the_assignment_reaches_the_label(mondo, altra, cambio):  # noqa: F811
    casi = Etichette(mondo)
    legame = casi.legami[casi.nuovo["id"]]
    altra.execute("SELECT 1 FROM wine_labels WHERE id=%s FOR UPDATE", (casi.numeri[0],))
    affidamento = casi.cambia("affidamento", casi.numeri[0])
    attende(mondo, affidamento, altra)
    dopo = Richiesta(lambda: servizio.revoke_studio_connection(actor=casi.titolare, studio_client_id=legame) if cambio == "scollega"
                     else servizio.update_studio_connection_profile(actor=casi.titolare, studio_client_id=legame, profile=cambio))
    in_due(mondo)
    altra.commit()
    affidamento.fine()
    dopo.fine()
    sue = mondo.db.execute("SELECT can_edit FROM label_collaborators WHERE active AND collaborator_user_id=%s", (casi.nuovo["id"],)).fetchall()
    assert [r["can_edit"] for r in sue] == ([] if cambio == "scollega" else [False])


@SERVIZI
def test_who_may_not_manage_the_label_still_may_not(mondo, scelto):  # noqa: F811
    casi = Etichette(mondo)
    prima = assegnazioni(mondo, casi.vino)
    for persona in (casi.a, mondo.altra["titolare"]):
        casi.titolare = persona
        assert rifiutata(casi.cambia(scelto, casi.numeri[0])) == 403
    assert rifiutata(casi.cambia(scelto, 999999)) == 404
    assert assegnazioni(mondo, casi.vino) == prima


# ---------------------------------------------------------------- blocchi davvero presi


class Invitato:
    def __init__(self, mondo):  # noqa: F811
        self.mondo, self.studio, self.vino = mondo, mondo.persona("studio"), mondo.vino(mondo.mia)
        mondo.db.execute("UPDATE users SET email_verified=1")
        mondo.etichetta(self.vino)
        fatto = invitations.create_invitation(
            invite_type="wine", inviter=mondo.mia["titolare"], recipient_email=self.studio["email"], winery_id=mondo.mia["id"],
            wine_id=self.vino["id"], permissions={"can_view": True, "can_edit": True})
        invitations.decide_invitation(raw=fatto["raw_token"], user=self.studio, decision="accept")
        self.legame = mondo.uno("SELECT id FROM studio_clients")

    def nuova(self, blocca):
        with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
            blocca(cur)
            cur.execute("""INSERT INTO wine_labels (wine_id,winery_id,qr_item_id,label_type,created_at,updated_at)
                           VALUES (%s,%s,%s,'back',1,1) RETURNING id""", (self.vino["id"], self.mondo.mia["id"], self.vino["qr"]))
            invitations.assign_wine_invitees(cur, wine_id=self.vino["id"], label_id=cur.fetchone()["id"])
            conn.commit()

    def regolare(self, cur):
        invitations.lock_wine_for_new_label(cur, wine_id=self.vino["id"], winery_id=self.mondo.mia["id"])


def test_the_invited_studio_gets_the_label_when_everything_is_locked(mondo, altra):  # noqa: F811
    invitato = Invitato(mondo)
    # Un'altra richiesta che legge lo stesso collegamento non deve far sembrare perso il nostro blocco.
    altra.execute("SELECT 1 FROM studio_clients WHERE id=%s FOR SHARE", (invitato.legame,))
    invitato.nuova(invitato.regolare)
    assert len(assegnazioni(mondo, invitato.vino)) == 2


@pytest.mark.parametrize("caso", ["niente", "vino-leggero", "solo-vino", "altro-vino", "annullati", "di-un-altro"])
def test_without_the_locks_nothing_is_assigned(mondo, altra, caso):  # noqa: F811
    invitato = Invitato(mondo)
    vino, altro = invitato.vino["id"], mondo.vino(mondo.mia)["id"]

    def blocca(cur):
        if caso == "vino-leggero":
            cur.execute("SELECT 1 FROM qr_wines WHERE id=%s FOR KEY SHARE", (vino,))
        elif caso == "solo-vino":
            cur.execute("SELECT 1 FROM qr_wines WHERE id=%s FOR UPDATE", (vino,))
        elif caso == "altro-vino":
            invitations.lock_wine_for_new_label(cur, wine_id=altro, winery_id=mondo.mia["id"])
        elif caso == "annullati":
            with cur.connection.transaction(force_rollback=True):
                invitato.regolare(cur)
        elif caso == "di-un-altro":
            altra.execute("SELECT 1 FROM qr_wines WHERE id=%s FOR NO KEY UPDATE", (vino,))

    with pytest.raises(RuntimeError, match="blocchi"):
        invitato.nuova(blocca)
    altra.rollback()
    assert conta(mondo, "wine_labels") == 1 and len(assegnazioni(mondo, invitato.vino)) == 1
