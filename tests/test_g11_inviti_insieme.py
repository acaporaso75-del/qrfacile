"""Due inviti della stessa cantina accettati insieme danno gli stessi permessi delle due accettazioni in fila."""
import psycopg
import pytest
from fastapi import HTTPException
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g7_permessi_creazione import Richiesta, altra, ferma  # noqa: F401 - altra e' una fixture condivisa
from test_g9_stalli import attende, terza  # noqa: F401 - terza e' una fixture condivisa
from test_g10_stallo import ferme

from qrfacile_app.services import collaboration_management as servizio
from qrfacile_app.services import invitations

pytestmark = pytest.mark.integration
COPPIE = [("label", "label"), ("label", "wine"), ("wine", "label")]
ALTRE = [("studio", "label"), ("label", "studio"), ("collaborator", "wine"), ("wine", "collaborator")]
PERMESSI = [(False, True), (True, False), (True, True), (False, False)]


class Cantina:
    """Un vino con due etichette. Ogni confronto usa uno studio nuovo, non ancora collegato."""

    def __init__(self, mondo):  # noqa: F811
        self.mondo, self.titolare, self.vino = mondo, mondo.mia["titolare"], mondo.vino(mondo.mia)
        self.etichette = [mondo.etichetta(self.vino) for _ in range(2)]

    def studio(self):
        studio = self.mondo.persona("studio")
        self.mondo.db.execute("UPDATE users SET email_verified=1 WHERE id=%s", (studio["id"],))
        return studio

    def inviti(self, studio, tipi, modifiche):
        self.mondo.db.execute("UPDATE invites SET created_at=created_at-interval '2 hours'")  # limite di 20 inviti all'ora
        return [invitations.create_invitation(
            invite_type=tipo, inviter=self.titolare, recipient_email=studio["email"], winery_id=self.mondo.mia["id"],
            label_id=self.etichette[posto] if tipo == "label" else None, wine_id=self.vino["id"] if tipo == "wine" else None,
            permissions={"can_view": True, "can_edit": modifica})
            for posto, (tipo, modifica) in enumerate(zip(tipi, modifiche))]

    def accetta(self, studio, invito):
        return invitations.decide_invitation(raw=invito["raw_token"], user=studio, decision="accept")

    def profilo(self, studio, scelto):
        numero = self.mondo.uno("SELECT id FROM studio_clients WHERE studio_user_id=%s", (studio["id"],))
        servizio.update_studio_connection_profile(actor=self.titolare, studio_client_id=numero, profile=scelto)

    def stato(self, studio):
        def righe(query):
            return [tuple(r.values()) for r in self.mondo.db.execute(query, (studio["id"],)).fetchall()]
        return {
            "collegamento": righe("SELECT can_view,can_edit,can_create FROM studio_clients WHERE studio_user_id=%s"),
            "etichette": righe("""SELECT wine_label_id,can_view,can_edit,can_media,can_export,can_publish
                                  FROM label_collaborators WHERE collaborator_user_id=%s AND active ORDER BY 1"""),
            "concessioni": righe("""SELECT i.invite_type,g.scope_type,g.scope_id,(g.permissions-'link_id')::text AS permessi,g.active
                                    FROM invitation_grants g JOIN invites i ON i.id=g.invitation_id WHERE g.user_id=%s
                                    ORDER BY g.invitation_id,g.scope_type,g.scope_id"""),
            "inviti": righe("""SELECT status,COALESCE(audit_metadata->>'created_link_id','')<>'' AS nato FROM invites
                               WHERE lower(invitee_email)=(SELECT lower(email) FROM users WHERE id=%s) ORDER BY id"""),
        }

    def revoca(self, invito):
        try:
            esito = invitations.revoke_invitation_access(invite_id=invito["id"], actor=self.titolare)
            return bool(esito.get("access_retained"))
        except HTTPException as errore:
            return errore.status_code

    def storia(self, studio, inviti, prima_revoca):
        """Lo stato dopo le accettazioni e dopo ciascuna revoca."""
        passi = [self.stato(studio)]
        for posto in (prima_revoca, 1 - prima_revoca):
            passi += [self.revoca(inviti[posto]), self.stato(studio)]
        return passi


@pytest.mark.parametrize("tipi", COPPIE + ALTRE, ids="-".join)
@pytest.mark.parametrize("modifiche", PERMESSI, ids=["vede-modifica", "modifica-vede", "modificano", "vedono"])
def test_two_answers_together_are_like_one_after_the_other(mondo, terza, tipi, modifiche):  # noqa: F811
    cantina = Cantina(mondo)
    for prima_revoca in (0, 1):
        in_fila, insieme = cantina.studio(), cantina.studio()
        uno, due = cantina.inviti(in_fila, tipi, modifiche), cantina.inviti(insieme, tipi, modifiche)
        for invito in uno:
            cantina.accetta(in_fila, invito)
        terza.execute("LOCK TABLE audit_log IN SHARE MODE")  # la prima risposta si ferma poco prima di confermare
        prima = Richiesta(lambda: cantina.accetta(insieme, due[0]))
        attende(mondo, prima, terza)
        seconda = Richiesta(lambda: cantina.accetta(insieme, due[1]))
        ferme(mondo, 2, seconda)
        terza.commit()
        assert [prima.fine()["status"], seconda.fine()["status"]] == ["accepted"] * 2
        atteso, ottenuto = cantina.storia(in_fila, uno, prima_revoca), cantina.storia(insieme, due, prima_revoca)
        assert ottenuto == atteso
        assert atteso[-1]["collegamento"] == [] and atteso[-1]["etichette"] == []


class Passo:
    """Un cursore che si ferma prima e dopo il tentativo di creare il collegamento."""

    def __init__(self, cur, prima, dopo):
        self.cur, self.prima, self.dopo = cur, prima, dopo

    def __getattr__(self, nome):
        return getattr(self.cur, nome)

    def execute(self, query, valori=()):
        crea = "INSERT INTO studio_clients" in query
        if crea:
            self.prima()
        self.cur.execute(query, valori)
        if crea:
            self.dopo()


@pytest.fixture
def nel_mezzo(monkeypatch):
    originale = invitations._link_for_labels

    def fai(azione, prima, dopo):
        with monkeypatch.context() as sostituzione:
            volte = []

            def con_incontro(cur, **valori):
                if volte:  # si ferma solo la risposta che aspetta, non quella che arriva prima
                    return originale(cur, **valori)
                volte.append(1)
                return originale(Passo(cur, prima, dopo), **valori)

            sostituzione.setattr(invitations, "_link_for_labels", con_incontro)
            return azione()
    return fai


@pytest.mark.parametrize("tipi", COPPIE, ids="-".join)
def test_a_choice_of_the_winery_in_between_counts_as_in_line(mondo, nel_mezzo, tipi):  # noqa: F811
    """Il collegamento nasce con il primo invito, la cantina ne sceglie il profilo, poi finisce la seconda risposta."""
    cantina = Cantina(mondo)
    for scelto in (None, "view", "graphic", "full"):
        for modifiche in PERMESSI:
            def cambia(studio):
                if scelto:
                    cantina.profilo(studio, scelto)

            in_fila, insieme = cantina.studio(), cantina.studio()
            uno, due = cantina.inviti(in_fila, tipi, modifiche), cantina.inviti(insieme, tipi, modifiche)
            cantina.accetta(in_fila, uno[0])
            cambia(in_fila)
            cantina.accetta(in_fila, uno[1])
            nel_mezzo(lambda: cantina.accetta(insieme, due[1]), lambda: cantina.accetta(insieme, due[0]), lambda: cambia(insieme))
            atteso, ottenuto = cantina.storia(in_fila, uno, 0), cantina.storia(insieme, due, 0)
            assert ottenuto == atteso, (scelto, modifiche)
            (_, modifica, crea), = ottenuto[0]["collegamento"]
            assert crea is (scelto == "full")
            if scelto is None:
                assert modifica is any(modifiche)
            if scelto == "view" and modifiche[0]:
                assert modifica is False  # la cantina l'ha tolta: un altro invito non la rimette


@pytest.mark.parametrize("modifica", [False, True])
def test_a_link_made_by_the_winery_keeps_its_permissions(mondo, altra, modifica):  # noqa: F811
    cantina = Cantina(mondo)
    studio = cantina.studio()
    invito, = cantina.inviti(studio, ["label"], [True])
    altra.execute("""INSERT INTO studio_clients (studio_user_id,winery_id,can_view,can_edit,can_create,created_at)
                     VALUES (%s,%s,TRUE,%s,FALSE,1)""", (studio["id"], mondo.mia["id"], modifica))
    risposta = Richiesta(lambda: cantina.accetta(studio, invito))
    attende(mondo, risposta, altra)
    altra.commit()
    assert risposta.fine()["status"] == "accepted"
    stato = cantina.stato(studio)
    assert stato["collegamento"] == [(True, modifica, False)] and stato["inviti"] == [("accepted", False)]


def test_a_removed_link_is_not_made_again(mondo, nel_mezzo, local_test_database_url):  # noqa: F811
    cantina = Cantina(mondo)
    studio = cantina.studio()
    primo, secondo = cantina.inviti(studio, ["label", "label"], [False, True])

    def togli():
        with psycopg.connect(local_test_database_url) as conn:
            conn.execute("DELETE FROM studio_clients WHERE studio_user_id=%s", (studio["id"],))

    with pytest.raises(HTTPException) as errore:
        nel_mezzo(lambda: cantina.accetta(studio, secondo), lambda: cantina.accetta(studio, primo), togli)
    assert errore.value.status_code == 409
    stato = cantina.stato(studio)
    assert stato["collegamento"] == [] and stato["inviti"][1][0] == "pending"
    assert [riga[0] for riga in stato["etichette"]] == [cantina.etichette[0]]  # niente di nuovo dal secondo invito


@pytest.mark.parametrize("modo", ["scollega", "revoca"])
def test_a_revocation_started_in_between_wins(mondo, nel_mezzo, modo):  # noqa: F811
    """La revoca aspetta la risposta in corso, poi toglie ciò che deve togliere."""
    cantina, richieste = Cantina(mondo), []
    studio = cantina.studio()
    primo, secondo = cantina.inviti(studio, ["label", "label"], [False, True])

    def togli():
        if modo == "scollega":
            numero = mondo.uno("SELECT id FROM studio_clients WHERE studio_user_id=%s", (studio["id"],))
            richieste.append(Richiesta(lambda: servizio.revoke_studio_connection(actor=cantina.titolare, studio_client_id=numero)))
        else:
            richieste.append(Richiesta(lambda: invitations.revoke_invitation_access(invite_id=primo["id"], actor=cantina.titolare)))
        ferma(mondo, richieste[0])

    nel_mezzo(lambda: cantina.accetta(studio, secondo), lambda: cantina.accetta(studio, primo), togli)
    richieste[0].fine()
    stato = cantina.stato(studio)
    if modo == "scollega":
        assert stato["collegamento"] == [] and stato["etichette"] == [] and not any(r[-1] for r in stato["concessioni"])
    else:  # resta solo ciò che concede il secondo invito
        assert stato["collegamento"] == [(True, True, False)]
        assert [riga[0] for riga in stato["etichette"]] == [cantina.etichette[1]]
        cantina.revoca(secondo)
        assert cantina.stato(studio)["collegamento"] == []
