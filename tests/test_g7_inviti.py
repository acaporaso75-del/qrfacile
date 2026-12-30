"""Invito aperto con l'account sbagliato, conferme del centro accessi e strada per invitare un collaboratore."""
import html as testo_html
from contextlib import nullcontext
from unittest.mock import MagicMock

import pytest

from qrfacile_app import collaboration_access_ui, invitations_ui, winery_settings_ui
from qrfacile_app.collaboration_access_ui import _access_html
from qrfacile_app.g6_parole import LABEL_ASSIGNED, MANAGED_BY_WINERY
from tests.test_g6_ruoli_ai_inviti import invite, request_of

RITORNO = '<input type="hidden" name="ritorno" value="invito">'  # dove porta lo prova test_g8_accesso.py
DESTINATARIO = "destinatario@example.invalid"


def apri(monkeypatch, role, email="chi@example.invalid", kind="studio"):
    request = request_of(role) if role else request_of("studio")
    monkeypatch.setattr(invitations_ui, "csrf_input", lambda _request: "")
    monkeypatch.setattr(invitations_ui, "get_current_user", lambda _request: request.state._auth_user)
    monkeypatch.setattr(invitations_ui, "_current_user_or_none", lambda _request: request.state._auth_user if role else None)
    return invitations_ui._landing(request, {**invite(kind), "invitee_email": email}, None)


@pytest.mark.parametrize("kind", ["studio", "collaborator", "label", "wine", "winery"])
@pytest.mark.parametrize("role", ["winery", "studio", "collaborator", "admin", "business"])
def test_con_l_account_sbagliato_si_esce_e_si_torna_all_invito(monkeypatch, role, kind):
    risposta = apri(monkeypatch, role, DESTINATARIO, kind)
    pagina = risposta.body.decode()
    assert "Questo invito è destinato a un altro indirizzo email." in pagina
    assert pagina.count('method="post" action="/logout"') == 1 and "Esci da questo account</button>" in pagina
    assert RITORNO in pagina
    assert f"{invitations_ui.RESUME_COOKIE}=" in risposta.headers["set-cookie"]
    assert "/app/invite/decide" not in pagina
    assert DESTINATARIO not in pagina  # l'indirizzo giusto non si dice a chi non lo conosce


@pytest.mark.parametrize("role", ["studio", "winery", "admin", None])
def test_chi_puo_rispondere_e_il_visitatore_non_trovano_l_uscita(monkeypatch, role):
    assert "Esci da questo account" not in apri(monkeypatch, role).body.decode()


def centro(monkeypatch, **argomenti):
    richiesta = request_of("winery")
    monkeypatch.setattr(collaboration_access_ui, "require_any_role", lambda *_a: richiesta.state._auth_user)
    monkeypatch.setattr(collaboration_access_ui, "list_wine_access", lambda *_a: {"labels": [], "studios": []})
    return testo_html.unescape(collaboration_access_ui.wine_access_center(richiesta, 7, **argomenti).body.decode())


@pytest.mark.parametrize("messaggio", [LABEL_ASSIGNED, MANAGED_BY_WINERY])
def test_il_centro_accessi_conferma_cio_che_e_stato_fatto(monkeypatch, messaggio):
    pagina = centro(monkeypatch, msg=messaggio)
    assert messaggio in pagina and "role='status'" in pagina


@pytest.mark.parametrize("messaggio", ["", "Scrivi a questo numero", LABEL_ASSIGNED + ".", f" {LABEL_ASSIGNED}", "<b>x</b>"])
def test_il_centro_accessi_non_ripete_testi_dall_indirizzo(monkeypatch, messaggio):
    pagina = centro(monkeypatch, msg=messaggio)
    assert "<b>OK:</b>" not in pagina
    assert not messaggio or messaggio not in pagina


@pytest.mark.parametrize("role, detto", [("winery", True), ("admin", False), ("studio", False)])
def test_per_un_collaboratore_si_indica_il_centro_inviti(role, detto):
    etichetta = {"label_id": 9, "label_type": "front", "language": "it"}
    pagina = _access_html(7, {"labels": [etichetta], "studios": []}, role)
    assert ("Per invitare un collaboratore" in pagina and "href='/app/invitations'" in pagina) is detto


@pytest.mark.parametrize("role, detto", [("winery", True), ("admin", False)])
@pytest.mark.parametrize("collegati", [False, True])
def test_il_modulo_per_soli_studi_indica_il_centro_inviti(monkeypatch, role, detto, collegati):
    richiesta, conn = request_of(role), MagicMock()
    conn.cursor.return_value.__enter__.return_value.fetchone.return_value = {"id": 11, "name": "Cantina Prova"}
    riga = {"id": 1, "studio_user_id": 4, "winery_id": 11, "winery_name": "Cantina Prova", "studio_email": "ada@example.invalid",
            "kind": "studio", "company_name": "Ada", "can_view": True, "can_edit": True, "can_create": False, "created_at": 1}
    for nome, finto in {"require_any_role": lambda *_a: richiesta.state._auth_user, "pg": lambda: nullcontext(conn), "csrf_input": lambda _r: "",
                        "_load_rows": lambda *_a: [riga] if collegati else [], "_load_invites": lambda *_a: []}.items():
        monkeypatch.setattr(winery_settings_ui, nome, finto)
    pagina = winery_settings_ui.winery_settings_page(richiesta).body.decode()
    assert ('action="/app/settings/studios/invite"' in pagina) is detto
    assert ("Per invitare un collaboratore" in pagina) is detto
    if detto:
        riquadro = pagina.split('id="invite-studio"')[1].split("<form")[0]
        assert 'Per invitare un collaboratore apri il <a href="/app/invitations">Centro inviti</a>.' in riquadro
