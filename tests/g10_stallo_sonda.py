"""TEMPORANEO: controllo su premium_ui.py, da togliere prima dello SHA finale."""
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401
from test_g7_permessi_creazione import Richiesta

from qrfacile_app import premium_ui
from qrfacile_app.services import collaboration_management as servizio


def test_sonda(mondo, monkeypatch):  # noqa: F811
    persona, vino = mondo.persona("studio"), mondo.vino(mondo.mia)
    vero, legame, fatto = premium_ui._assign_connected_studio_to_label, [], []

    def assegna(*argomenti, **altri):
        legame.append(mondo.collega(persona, mondo.mia))
        esito = vero(*argomenti, **altri)
        scollega = Richiesta(lambda: servizio.revoke_studio_connection(
            actor=mondo.mia["titolare"], studio_client_id=legame[0]))
        scollega.join(3)
        fatto.append(scollega)
        return esito

    monkeypatch.setattr(premium_ui, "_assign_connected_studio_to_label", assegna)
    risposta = mondo.invia(mondo.mia["titolare"], "/app/new-label/create", wine_id=vino["id"],
                           studio_work_mode="connected", assigned_studio_user_id=persona["id"])
    fatto[0].fine()
    assert risposta.status_code == 303
    assert mondo.db.execute("SELECT 1 FROM label_collaborators WHERE active").fetchall() == []
