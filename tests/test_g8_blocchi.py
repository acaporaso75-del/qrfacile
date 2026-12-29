"""Nuova etichetta mentre qualcun altro cambia gli stessi accessi: le richieste si mettono in fila (PostgreSQL, più connessioni)."""
import pytest
from test_g4_accesso_vino_nuovo import assegnazioni, mondo  # noqa: F401 - mondo e' una fixture condivisa
from test_g5_admin_cantina import conta
from test_g7_permessi_creazione import Richiesta, altra, crea_etichetta, ferma  # noqa: F401 - altra e' una fixture condivisa

from qrfacile_app import premium_ui
from qrfacile_app.services import collaboration_management, invitations

pytestmark = pytest.mark.integration


class Invito:
    """Un vino con un'etichetta e uno studio invitato a tutto il vino."""

    def __init__(self, mondo, accettato=True, collegato=False):  # noqa: F811
        self.mondo, self.titolare = mondo, mondo.mia["titolare"]
        self.studio, self.vino = mondo.persona("studio"), mondo.vino(mondo.mia)
        mondo.db.execute("UPDATE users SET email_verified=1")
        mondo.etichetta(self.vino)
        if collegato:
            mondo.collega(self.studio, mondo.mia)
        self.fatto = invitations.create_invitation(
            invite_type="wine", inviter=self.titolare, recipient_email=self.studio["email"], winery_id=mondo.mia["id"],
            wine_id=self.vino["id"], permissions={"can_view": True, "can_edit": True})
        if accettato:
            self.accetta()

    @property
    def legame(self):
        return self.mondo.uno("SELECT id FROM studio_clients WHERE studio_user_id=%s", (self.studio["id"],))

    def accetta(self):
        return invitations.decide_invitation(raw=self.fatto["raw_token"], user=self.studio, decision="accept")

    def revoca(self):
        return invitations.revoke_invitation_access(invite_id=self.fatto["id"], actor=self.titolare)

    def crea(self):
        """La cantina crea l'etichetta e la tiene per sé: allo studio arriva solo per l'invito."""
        return self.mondo.invia(self.titolare, "/app/new-label/create", wine_id=self.vino["id"], studio_work_mode="self")

    def permessi(self):
        return assegnazioni(self.mondo, self.vino)


# ---------------------------------------------------------------- chi è stato invitato al vino


def test_the_invited_studio_gets_the_new_label(mondo):  # noqa: F811
    invito = Invito(mondo)
    assert invito.crea().status_code == 303
    assert invito.permessi() == [(invito.studio["id"], True, True, False)] * 2


def test_the_new_label_waits_for_the_permissions_being_saved(mondo, altra):  # noqa: F811
    invito = Invito(mondo)
    altra.execute("UPDATE studio_clients SET can_edit=FALSE WHERE id=%s", (invito.legame,))
    creazione = Richiesta(invito.crea)
    ferma(mondo, creazione)
    altra.commit()
    assert creazione.fine().status_code == 303
    assert invito.permessi() == [(invito.studio["id"], True, False, False)] * 2


def test_the_new_label_waits_for_a_disconnection(mondo, altra):  # noqa: F811
    invito = Invito(mondo)
    altra.execute("DELETE FROM studio_clients WHERE id=%s", (invito.legame,))
    creazione = Richiesta(invito.crea)
    ferma(mondo, creazione)
    altra.commit()
    assert creazione.fine().status_code == 303
    assert conta(mondo, "wine_labels") == 2 and invito.permessi() == []


@pytest.mark.parametrize("cambio", ["profilo", "scollega", "revoca"])
def test_a_change_during_the_creation_includes_the_new_label(mondo, monkeypatch, cambio):  # noqa: F811
    """Il servizio vero arriva quando l'etichetta è già dello studio invitato ma non ancora salvata."""
    invito = Invito(mondo)
    legame, assegna, richieste = invito.legame, premium_ui.assign_wine_invitees, []
    servizio = {
        "profilo": lambda: collaboration_management.update_studio_connection_profile(
            actor=invito.titolare, studio_client_id=legame, profile="view"),
        "scollega": lambda: collaboration_management.revoke_studio_connection(actor=invito.titolare, studio_client_id=legame),
        "revoca": invito.revoca,
    }[cambio]

    def con_incontro(*valori, **altri):
        assegna(*valori, **altri)
        richieste.append(Richiesta(servizio))
        ferma(mondo, richieste[0])

    monkeypatch.setattr(premium_ui, "assign_wine_invitees", con_incontro)
    assert invito.crea().status_code == 303
    richieste[0].fine()
    assert conta(mondo, "wine_labels") == 2
    assert invito.permessi() == ([(invito.studio["id"], True, False, False)] * 2 if cambio == "profilo" else [])


# ---------------------------------------------------------------- tre richieste insieme


@pytest.mark.parametrize("scelto", [True, False], ids=["studio-scelto", "gestisce-la-cantina"])
def test_label_acceptance_and_revocation_all_finish(mondo, monkeypatch, scelto):  # noqa: F811
    invito = Invito(mondo, accettato=False, collegato=True)
    annota, assegna, richieste = invitations._audit, premium_ui.assign_wine_invitees, {}

    def durante_l_accettazione(cur, azione, *altri):
        annota(cur, azione, *altri)
        if azione == "invitation_accepted":
            richieste["etichetta"] = Richiesta(
                (lambda: crea_etichetta(mondo, invito.vino, invito.studio)) if scelto else invito.crea)
            ferma(mondo, richieste["etichetta"])

    def durante_la_creazione(*valori, **altri):
        richieste["revoca"] = Richiesta(invito.revoca)
        ferma(mondo, richieste["revoca"])
        assegna(*valori, **altri)

    monkeypatch.setattr(invitations, "_audit", durante_l_accettazione)
    monkeypatch.setattr(premium_ui, "assign_wine_invitees", durante_la_creazione)
    assert invito.accetta()["status"] == "accepted"
    assert richieste["etichetta"].fine().status_code == 303
    assert richieste["revoca"].fine()["grants_revoked"] >= 2
    assert conta(mondo, "wine_labels") == 2 and invito.permessi() == []
    assert mondo.uno("SELECT count(*) FROM invitation_grants WHERE active") == 0


def test_the_label_created_during_the_acceptance_goes_to_the_invited_studio(mondo, monkeypatch):  # noqa: F811
    invito = Invito(mondo, accettato=False)
    annota, richieste = invitations._audit, []

    def durante_l_accettazione(cur, azione, *altri):
        annota(cur, azione, *altri)
        if azione == "invitation_accepted":
            richieste.append(Richiesta(invito.crea))
            ferma(mondo, richieste[0])

    monkeypatch.setattr(invitations, "_audit", durante_l_accettazione)
    invito.accetta()
    assert richieste[0].fine().status_code == 303
    assert invito.permessi() == [(invito.studio["id"], True, True, False)] * 2


def test_the_label_and_the_invitation_of_the_studio_both_finish(mondo, monkeypatch):  # noqa: F811
    """La cantina accetta l'invito dello studio mentre gli affida una nuova etichetta."""
    studio, titolare, vino = mondo.persona("studio"), mondo.mia["titolare"], mondo.vino(mondo.mia)
    mondo.collega(studio, mondo.mia)
    fatto = invitations.create_invitation(invite_type="winery", inviter=studio, recipient_email=titolare["email"], winery_id=None,
                                          permissions={"can_view": True, "can_edit": True})
    blocca, richieste = premium_ui._lock_label_creation, []

    def con_incontro(*valori):
        blocca(*valori)
        richieste.append(Richiesta(
            lambda: invitations.decide_invitation(raw=fatto["raw_token"], user=titolare, decision="accept")))
        ferma(mondo, richieste[0])

    monkeypatch.setattr(premium_ui, "_lock_label_creation", con_incontro)
    assert crea_etichetta(mondo, vino, studio).status_code == 303
    assert richieste[0].fine()["status"] == "accepted"
    assert assegnazioni(mondo, vino) == [(studio["id"], True, True, False)]
