"""Elementi scritti nel codice ma mai mostrati: la vecchia pagina dell'invito allo studio e «Non acquistabile online»."""
from fastapi import HTTPException
from fastapi.testclient import TestClient

from qrfacile_app import invitation_acceptance_ui, invitations_ui, pricing_config
from qrfacile_app.main import app


def test_all_indirizzo_dell_invito_risponde_la_pagina_nuova(monkeypatch):
    chiamate = []

    def nuova(token):
        chiamate.append(("nuova", token))
        raise HTTPException(410, "Questo invito è scaduto.")

    monkeypatch.setattr(invitations_ui, "get_invitation", nuova)
    monkeypatch.setattr(invitation_acceptance_ui, "get_invite_by_token", lambda token: chiamate.append(("vecchia", token)))
    risposta = TestClient(app).get("/app/invite/studio/accept/prova")
    assert risposta.status_code == 410
    assert chiamate == [("nuova", "prova")]


def test_ogni_pacchetto_spento_resta_fuori_dalla_pagina_crediti():
    pacchetti = dict(pricing_config.list_billing_packs())
    spenti = {k for k, v in pacchetti.items() if v.get("disabled") or int(v.get("amount_cents") or 0) <= 0}
    nascosti = {k for k, v in pacchetti.items() if v.get("hidden_in_billing")} | {"unlimited"}
    assert spenti and spenti <= nascosti
    assert all(int(p.get("amount_cents") or 0) > 0 for _, p in pricing_config.list_qr_packs())
