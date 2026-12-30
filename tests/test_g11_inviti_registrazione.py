"""Dopo la registrazione l'accesso ritrova l'invito dal riferimento del browser, senza il codice nell'indirizzo."""
import pytest
from fastapi.testclient import TestClient
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g8_cantine import FISCALE, codice

from qrfacile_app import invitations_ui, studio_register_routes, winery_register_routes
from qrfacile_app.legal_core import REQUIRED_LEGAL_DOCUMENTS
from qrfacile_app.services import invitations

pytestmark = pytest.mark.integration
RIPRENDI = "/app/invite/resume"
TIPI = ["studio", "collaborator", "label", "wine", "winery"]


class Visita:
    """Un visitatore senza account e un invito per lui."""

    def __init__(self, mondo, tipo):  # noqa: F811
        self.mondo, self.tipo = mondo, tipo
        # Con le condizioni accettate si salva l'indirizzo IP: quello predefinito del client di prova non è valido.
        self.client = TestClient(mondo.client.app, follow_redirects=False, client=("127.0.0.1", 50000))
        self.invito, self.codice, self.link = self.invita(tipo)

    def invita(self, tipo):
        vino = self.mondo.vino(self.mondo.mia)
        etichetta = self.mondo.etichetta(vino)
        da_studio = tipo == "winery"
        creato = invitations.create_invitation(
            invite_type=tipo, inviter=self.mondo.persona("studio") if da_studio else self.mondo.mia["titolare"],
            recipient_email="nuova@example.invalid", winery_id=None if da_studio else self.mondo.mia["id"],
            label_id=etichetta if tipo == "label" else None, wine_id=vino["id"] if tipo == "wine" else None,
            permissions={"can_view": True})
        return creato["id"], creato["raw_token"], f"/app/invite/{tipo}/accept/{creato['raw_token']}"

    def registra(self, chiesta, email="nuova@example.invalid", **intestazioni):
        password = codice()[:24]
        campi = {"email": email, "password": password, "password_confirm": password, "next": chiesta,
                 "terms_accepted": REQUIRED_LEGAL_DOCUMENTS["terms"], "privacy_acknowledged": REQUIRED_LEGAL_DOCUMENTS["privacy"]}
        campi |= {"name": FISCALE["name"]} if self.tipo == "winery" else {
            "company_name": "Studio Prova", "vat": FISCALE["vat"], "sdi": FISCALE["sdi"], "contact_name": "Ada", "contact_phone": "000"}
        pagina = "/register-winery" if self.tipo == "winery" else "/register-studio"
        return self.client.post(pagina, data=campi, headers={"origin": "http://testserver", **intestazioni})

    def ricordato(self):
        valore = self.client.cookies.get(invitations_ui.RESUME_COOKIE)
        return int(valore.split(".")[0]) if valore else None


@pytest.fixture
def visita(mondo, monkeypatch):  # noqa: F811
    for modulo in (studio_register_routes, winery_register_routes):
        monkeypatch.setattr(modulo, "create_verification", lambda **_k: None)
    return lambda tipo: Visita(mondo, tipo)


def ricordo(risposta):
    """Il riferimento lasciato al browser, senza il valore: durata e protezioni."""
    righe = [r for r in risposta.headers.get_list("set-cookie") if r.startswith(invitations_ui.RESUME_COOKIE + "=")]
    return [r.split(";", 1)[1] for r in righe]


@pytest.mark.parametrize("coda", ["", "/", "?da=posta"])
@pytest.mark.parametrize("tipo", TIPI)
def test_the_code_leaves_the_address_and_the_invitation_is_found(visita, tipo, coda):
    v = visita(tipo)
    risposta = v.registra(v.link + coda)
    assert (risposta.status_code, risposta.headers["location"]) == (303, f"/login?created=1&next={RIPRENDI}")
    assert v.codice not in str(risposta.headers)
    assert v.ricordato() == v.invito
    assert v.codice not in v.client.get(risposta.headers["location"]).text
    pagina = v.client.get(RIPRENDI)
    assert pagina.status_code == 200 and "Sei stato invitato" in pagina.text
    # La stessa durata e le stesse protezioni di chi apre il link.
    assert ricordo(risposta) == ricordo(v.client.get(v.link)) and "Max-Age=1800" in ricordo(risposta)[0]


@pytest.mark.parametrize("tipo", ["studio", "winery"])
@pytest.mark.parametrize("chiesta", ["link", "riferimento"])
def test_a_remembered_invitation_starts_its_thirty_minutes_again(visita, tipo, chiesta):
    v = visita(tipo)
    v.client.get(v.link)
    risposta = v.registra(v.link if chiesta == "link" else RIPRENDI)
    assert risposta.headers["location"] == f"/login?created=1&next={RIPRENDI}"
    # Gli stessi 30 minuti e le stesse protezioni di chi apre il link, contati da adesso.
    assert ricordo(risposta) == ricordo(v.client.get(v.link)) and "Max-Age=1800" in ricordo(risposta)[0]
    assert v.ricordato() == v.invito


@pytest.mark.parametrize("tipo", ["studio", "winery"])
def test_the_invitation_asked_for_replaces_another_one(visita, tipo):
    v = visita(tipo)
    v.client.get(v.invita("collaborator")[2])
    assert v.ricordato() != v.invito
    assert v.registra(v.link).headers["location"] == f"/login?created=1&next={RIPRENDI}"
    assert v.ricordato() == v.invito


@pytest.mark.parametrize("tipo", ["studio", "winery"])
@pytest.mark.parametrize("caso", ["annullato", "scaduto", "sconosciuto", "altro-tipo", "errore"])
def test_an_invitation_that_cannot_be_remembered_keeps_its_page(visita, monkeypatch, tipo, caso):
    """L'account nasce comunque, e dopo l'accesso la pagina dell'invito spiega che cosa è successo."""
    v = visita(tipo)
    link = v.link
    if caso == "annullato":
        v.mondo.db.execute("UPDATE invites SET status='revoked',revoked_at=now() WHERE id=%s", (v.invito,))
    elif caso == "scaduto":
        v.mondo.db.execute("UPDATE invites SET created_at=now()-interval '2 days',expires_at=now()-interval '1 day' WHERE id=%s", (v.invito,))
    elif caso == "sconosciuto":
        link = f"/app/invite/{tipo}/accept/{'x' * 43}"
    elif caso == "altro-tipo":
        link = f"/app/invite/{'studio' if tipo == 'winery' else 'winery'}/accept/{v.codice}"
    else:
        def rotto(*_a, **_k):
            raise RuntimeError("database fermo")
        monkeypatch.setattr(invitations_ui, "get_invitation", rotto)
    risposta = v.registra(link)
    assert (risposta.status_code, risposta.headers["location"]) == (303, f"/login?created=1&next={link}")
    assert ricordo(risposta) == []
    assert v.mondo.uno("SELECT count(*) FROM users WHERE email='nuova@example.invalid'") == 1


@pytest.mark.parametrize("tipo", ["studio", "winery"])
@pytest.mark.parametrize("chiesta, arrivo", [
    ("", "/login?created=1"), ("https://altrove.example.test/", "/login?created=1"),
    ("/app/billing", "/login?created=1&next=/app/billing"), (RIPRENDI, f"/login?created=1&next={RIPRENDI}")])
def test_every_other_page_is_unchanged(visita, tipo, chiesta, arrivo):
    v = visita(tipo)
    risposta = v.registra(chiesta)
    assert risposta.headers["location"] == arrivo and ricordo(risposta) == []


@pytest.mark.parametrize("tipo", ["studio", "winery"])
def test_nothing_is_remembered_without_a_new_account(visita, tipo):
    v = visita(tipo)
    risposta = v.registra(v.link, email=v.mondo.mia["titolare"]["email"])
    assert risposta.headers["location"].startswith("/register-") and ricordo(risposta) == []


@pytest.mark.parametrize("tipo", TIPI)
def test_the_invitation_is_remembered_without_reloading_the_page(visita, tipo):
    v = visita(tipo)
    risposta = v.registra(v.link, **{"X-QRFacile-Registration": "inline"})
    assert (risposta.status_code, risposta.json()) == (200, {"login": f"/login?created=1&next={RIPRENDI}"})
    assert v.codice not in str(risposta.headers) + risposta.text
    assert v.ricordato() == v.invito
    assert ricordo(risposta) == ricordo(v.client.get(v.link)) and "Max-Age=1800" in ricordo(risposta)[0]
