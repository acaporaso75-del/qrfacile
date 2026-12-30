"""«Crea etichetta» affidata a uno studio mentre il suo collegamento cambia (PostgreSQL, più connessioni).

Regola provata: alla fine nessun affidamento attivo resta senza collegamento o oltre i suoi permessi, e nessuna
delle due richieste blocca l'altra, chiunque arrivi prima.
"""
import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g5_admin_cantina import conta
from test_g7_permessi_creazione import Richiesta, altra  # noqa: F401 - altra e' una fixture condivisa
from test_g9_stalli import terza  # noqa: F401 - terza e' una fixture condivisa
from test_g10_stallo import ferme

from qrfacile_app import premium_ui
from qrfacile_app.services import collaboration_management as servizio
from qrfacile_app.services import invitations

pytestmark = pytest.mark.integration
CHIAVE = "k" * 32
OPERAZIONI = ("scollega", "profilo", "lotto", "altro-lotto")


class Creazione:
    """Uno studio e due vini della cantina, ognuno con un'etichetta; se ne crea un'altra sul primo, affidata a lui."""

    def __init__(self, mondo):  # noqa: F811
        self.mondo, self.titolare, self.studio = mondo, mondo.mia["titolare"], mondo.persona("studio")
        mondo.db.execute("UPDATE users SET email_verified=1")
        self.vino, self.altro = mondo.vino(mondo.mia), mondo.vino(mondo.mia)
        self.pronte = {vino["id"]: mondo.etichetta(vino) for vino in (self.vino, self.altro)}
        self.legame = None

    def collega(self):
        self.legame = self.mondo.collega(self.studio, self.mondo.mia)

    def crea(self):
        return self.mondo.invia(self.titolare, "/app/new-label/create", wine_id=self.vino["id"], studio_work_mode="connected",
                                assigned_studio_user_id=self.studio["id"], title_override="Retro", creation_key=CHIAVE)

    def lancia(self, operazione):
        vino = self.altro if operazione == "altro-lotto" else self.vino
        return Richiesta({
            "scollega": lambda: servizio.revoke_studio_connection(actor=self.titolare, studio_client_id=self.legame),
            "profilo": lambda: servizio.update_studio_connection_profile(
                actor=self.titolare, studio_client_id=self.legame, profile="view"),
        }.get(operazione, lambda: self.mondo.invia(
            self.titolare, f"/app/wine/{vino['id']}/management/set", management_value=f"studio:{self.studio['id']}")))

    def a_meta(self, conn, operazione):
        """L'operazione parte e si ferma con le sue righe già prese, perché `conn` tiene un affidamento che le serve."""
        etichetta = self.pronte[(self.altro if operazione == "altro-lotto" else self.vino)["id"]]
        self.mondo.db.execute("""INSERT INTO label_collaborators (wine_label_id,collaborator_user_id,role,can_view,can_edit)
                                 VALUES (%s,%s,'studio',TRUE,TRUE)""", (etichetta, self.studio["id"]))
        conn.execute("SELECT 1 FROM label_collaborators WHERE wine_label_id=%s AND active FOR UPDATE", (etichetta,))
        richiesta = self.lancia(operazione)
        ferme(self.mondo, 1, richiesta)
        assert richiesta.is_alive(), "l'operazione non si è fermata"
        return richiesta

    def nuove(self):
        """Le etichette appena create, ciascuna con il permesso di modifica dello studio (None se non è affidata)."""
        return [riga["can_edit"] for riga in self.mondo.db.execute(
            """SELECT lc.can_edit FROM wine_labels wl
               LEFT JOIN label_collaborators lc ON lc.wine_label_id=wl.id AND lc.active
               WHERE wl.title_override='Retro' ORDER BY wl.id""").fetchall()]

    def orfani(self):
        return self.mondo.uno("""SELECT count(*) FROM label_collaborators lc JOIN wine_labels wl ON wl.id=lc.wine_label_id
                                 WHERE lc.active AND NOT EXISTS (SELECT 1 FROM studio_clients sc
                                   WHERE sc.studio_user_id=lc.collaborator_user_id AND sc.winery_id=wl.winery_id)""")


def dopo(monkeypatch, nome, azione):
    """`azione` avviene dentro «Crea etichetta», subito dopo il passaggio indicato."""
    originale = getattr(premium_ui, nome)

    def con_incontro(*valori):
        esito = originale(*valori)
        azione()
        return esito

    monkeypatch.setattr(premium_ui, nome, con_incontro)


@pytest.mark.parametrize("operazione", OPERAZIONI)
@pytest.mark.parametrize("nato", [False, True], ids=["gia-collegato", "collegato-intanto"])
def test_the_new_label_first_then_the_other(mondo, monkeypatch, nato, operazione):  # noqa: F811
    prova, richieste = Creazione(mondo), []
    if nato:
        dopo(monkeypatch, "_lock_label_creation", prova.collega)
    else:
        prova.collega()

    def arriva():
        richieste.append(prova.lancia(operazione))
        ferme(mondo, 1, richieste[0])

    dopo(monkeypatch, "_assign_connected_studio_to_label", arriva)
    assert prova.crea().status_code == 303
    assert richieste[0].fine()
    assert prova.orfani() == 0
    assert prova.nuove() == [{"scollega": None, "profilo": False}.get(operazione, True)]


@pytest.mark.parametrize("operazione", OPERAZIONI)
@pytest.mark.parametrize("nato", [False, True], ids=["gia-collegato", "collegato-intanto"])
def test_the_other_first_then_the_new_label(mondo, monkeypatch, terza, nato, operazione):  # noqa: F811
    prova, richieste = Creazione(mondo), []

    def arriva():
        prova.collega()
        richieste.append(prova.a_meta(terza, operazione))

    if nato:
        dopo(monkeypatch, "_lock_label_creation", arriva)
    else:
        arriva()
    creazione = Richiesta(prova.crea)
    ferme(mondo, 2, creazione)
    terza.commit()
    risposta = creazione.fine()
    assert richieste[0].fine()
    assert prova.orfani() == 0
    assert risposta.status_code == (422 if operazione == "scollega" else 303)
    assert prova.nuove() == {"scollega": [], "profilo": [False]}.get(operazione, [True])


def test_nothing_is_left_halfway_when_the_studio_goes_away(mondo, altra, monkeypatch):  # noqa: F811
    prova = Creazione(mondo)
    prima = mondo.uno("SELECT payload FROM qr_items WHERE id=%s", (prova.vino["qr"],))

    def se_ne_va():
        if prova.legame is None:
            prova.collega()
            altra.execute("DELETE FROM studio_clients WHERE id=%s", (prova.legame,))

    dopo(monkeypatch, "_lock_label_creation", se_ne_va)
    creazione = Richiesta(prova.crea)
    ferme(mondo, 1, creazione)
    altra.commit()
    risposta = creazione.fine()
    assert risposta.status_code == 422 and premium_ui.CHOOSE_STUDIO in risposta.text
    assert 'value="Retro"' in risposta.text
    assert conta(mondo, "wine_labels") == 2 and conta(mondo, "label_collaborators") == 0
    assert conta(mondo, "credit_ledger") == 0
    assert mondo.uno("SELECT payload FROM qr_items WHERE id=%s", (prova.vino["qr"],)) == prima
    # Ricollegato lo studio, lo stesso modulo funziona e crea una sola etichetta.
    prova.collega()
    assert prova.crea().status_code == 303 and prova.nuove() == [True]


def test_connecting_the_studio_again_does_not_bring_the_label_back(mondo, monkeypatch):  # noqa: F811
    """Invito accettato e revocato davvero durante la creazione; un nuovo collegamento parte senza etichette."""
    prova, richieste = Creazione(mondo), []
    invito = invitations.create_invitation(
        invite_type="studio", inviter=prova.titolare, recipient_email=prova.studio["email"], winery_id=mondo.mia["id"],
        permissions={"can_view": True, "can_edit": True})
    dopo(monkeypatch, "_lock_label_creation", lambda: invitations.decide_invitation(
        raw=invito["raw_token"], user=prova.studio, decision="accept"))

    def revoca():
        richieste.append(Richiesta(lambda: invitations.revoke_invitation_access(invite_id=invito["id"], actor=prova.titolare)))
        ferme(mondo, 1, richieste[0])

    dopo(monkeypatch, "_assign_connected_studio_to_label", revoca)
    assert prova.crea().status_code == 303
    assert richieste[0].fine()
    assert conta(mondo, "studio_clients") == 0
    prova.collega()
    assert prova.nuove() == [None]


def test_the_same_form_sent_twice_still_opens_the_label(mondo):  # noqa: F811
    """Il secondo invio porta all'etichetta già creata anche se nel frattempo lo studio è stato scollegato."""
    prova = Creazione(mondo)
    prova.collega()
    prima = prova.crea()
    servizio.revoke_studio_connection(actor=prova.titolare, studio_client_id=prova.legame)
    seconda = prova.crea()
    assert prima.status_code == seconda.status_code == 303
    assert prima.headers["location"] == seconda.headers["location"]
    assert prova.nuove() == [None]
