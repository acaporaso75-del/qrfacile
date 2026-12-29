"""Giro 12: «Accedi» in tutte le pagine di accesso, email di un invito che ne sostituisce un altro, invito ricordato dopo la registrazione."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_audit_invitations_database import OWNER, STUDIO, db, site  # noqa: F401 - fixture condivise
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g11_inviti_registrazione import RIPRENDI, ricordo, visita  # noqa: F401 - visita e' una fixture
from test_ux_studio_acquisti import TOKEN, inviting  # noqa: F401 - inviting e' una fixture

from qrfacile_app import auth_routes, invitations_ui
from qrfacile_app.services import invitations

APP = Path(__file__).resolve().parents[1] / "qrfacile_app"
SOSTITUITO = "Usa questo link: sostituisce quello che ti avevamo mandato prima."
FORSE = "Se ti è già arrivato un altro link per questo invito, usa questo: il precedente non vale più."
CENTRO = "/app/invitations"


def test_l_accesso_ha_un_nome_solo():
    fonte = (APP / "auth_routes.py").read_text(encoding="utf-8")
    assert 'title="QRFACILE · Accedi",\n        subtitle="Accedi",' in fonte
    assert "Login\"" not in fonte and "al login" not in fonte and fonte.count(">Torna all'accesso</a>") == 3
    for pagina in (auth_routes._forgot_password_body(login="/login?next=/app/invite/resume"),
                   auth_routes._reset_password_body("x", login="/login?next=/app/invite/resume")):
        assert re.search(r"""<a class="btn" href="/login\?next=/app/invite/resume"[^>]*>Torna all'accesso</a>""", pagina)


# ------------------------------------------------------------------ email dell'invito


def invia(client, **campi):
    risposta = client.post(CENTRO, data={"recipient_email": STUDIO["email"], "invite_type": "studio", **campi})
    assert risposta.status_code == 200
    return TOKEN.findall(risposta.text)[0]


def corpo(messaggio):
    return messaggio.get_content()


def nessuna_frase(messaggio):
    return "sostituisce" not in corpo(messaggio) and "precedente" not in corpo(messaggio)


@pytest.mark.integration
@pytest.mark.parametrize("campi", [{}, {"invite_type": "collaborator"}, {"invite_type": "wine", "wine_id": 70}, {"invite_type": "label", "label_id": 10}])
def test_il_secondo_invito_dice_di_usare_il_suo_link(inviting, campi):  # noqa: F811
    client, sent, _ = inviting
    primo, secondo = invia(client, **campi), invia(client, **campi)
    assert nessuna_frase(sent[0]) and SOSTITUITO in corpo(sent[1]) and FORSE not in corpo(sent[1])
    assert secondo in corpo(sent[1]) and primo not in corpo(sent[1])
    assert (invitations.get_invitation(primo)["status"], invitations.get_invitation(secondo)["status"]) == ("revoked", "pending")


@pytest.mark.integration
@pytest.mark.parametrize("caso", ["altro-tipo", "altra-persona", "altra-etichetta", "annullato", "scaduto", "rifiutato", "mai-mandato"])
def test_senza_un_link_ancora_valido_da_sostituire_non_lo_dice(inviting, db, caso):  # noqa: F811
    client, sent, _ = inviting
    prima, dopo = {}, {}
    if caso == "altro-tipo":
        prima = {"invite_type": "collaborator"}
    elif caso == "altra-persona":
        prima = {"recipient_email": "altro@example.invalid"}
    elif caso == "altra-etichetta":
        prima, dopo = {"invite_type": "label", "label_id": 10}, {"invite_type": "label", "label_id": 11}
    codice = invia(client, **prima)
    numero = invitations.get_invitation(codice)["id"]
    if caso == "annullato":
        invitations.revoke_or_resend(invite_id=numero, actor=OWNER)
    elif caso == "scaduto":
        db.execute("UPDATE invites SET created_at=now()-interval '2 days',expires_at=now()-interval '1 day' WHERE id=%s", (numero,))
    elif caso == "rifiutato":
        invitations.decide_invitation(raw=codice, user=STUDIO, decision="reject")
    elif caso == "mai-mandato":  # nato insieme a un'etichetta: nessuno ne ha mai visto il link
        db.execute("UPDATE invites SET send_attempts=0,last_sent_at=NULL WHERE id=%s", (numero,))
    invia(client, **dopo)
    assert len(sent) == 2 and all(nessuna_frase(m) for m in sent)


@pytest.mark.integration
def test_se_la_prima_email_non_risulta_partita_non_lo_afferma(inviting):  # noqa: F811
    """Il link può essere stato mandato a mano, o l'email può essere ancora in viaggio dopo un doppio clic."""
    client, sent, smtp = inviting
    smtp.fail = True
    invia(client)
    smtp.fail = False
    invia(client)
    assert len(sent) == 1 and FORSE in corpo(sent[0]) and SOSTITUITO not in corpo(sent[0])


@pytest.mark.integration
def test_doppio_clic_con_la_prima_email_ancora_in_viaggio(inviting, monkeypatch):  # noqa: F811
    client, sent, _ = inviting
    vero, dentro = invitations_ui.send_text_email, []

    def lento(**dati):
        if not dentro:
            dentro.append(True)
            invia(client)  # il secondo clic arriva mentre parte la prima email
        return vero(**dati)

    monkeypatch.setattr(invitations_ui, "send_text_email", lento)
    ultimo = invia(client)
    seconda, prima = sent
    assert FORSE in corpo(seconda) and nessuna_frase(prima)
    assert ultimo in corpo(prima) and invitations.get_invitation(ultimo)["status"] == "revoked"


@pytest.mark.integration
def test_un_registro_illeggibile_non_ferma_l_invito(inviting, monkeypatch, caplog):  # noqa: F811
    client, sent, _ = inviting
    invia(client)
    monkeypatch.setattr(invitations_ui, "REPLACED_INVITE", "SELECT manca FROM nessuna_tabella WHERE id=%s")
    invia(client)
    assert len(sent) == 2 and nessuna_frase(sent[1])
    assert "replaced invitation not read" in caplog.text and STUDIO["email"] not in caplog.text


@pytest.mark.integration
def test_la_frase_non_parla_di_altre_cantine(inviting, db):  # noqa: F811
    client, sent, _ = inviting
    db.execute("INSERT INTO wineries(id,owner_user_id,name) VALUES (200,3,'Cantina Riservata')")
    invitations.create_invitation(invite_type="studio", inviter={"id": 3, "role": "winery"}, recipient_email=STUDIO["email"],
                                  winery_id=200, permissions={"can_view": True})
    invia(client)
    assert nessuna_frase(sent[0]) and "Riservata" not in corpo(sent[0])


# ------------------------------------------------------------------ invito ricordato dal browser


@pytest.mark.integration
@pytest.mark.parametrize("sito, sicuro", [("http://testserver", False), ("https://testserver", True)])
@pytest.mark.parametrize("tipo", ["studio", "winery"])
def test_la_registrazione_rinnova_il_riferimento_con_le_stesse_protezioni(visita, tipo, sito, sicuro):  # noqa: F811
    v = visita(tipo)
    v.client.base_url = sito
    aperto = ricordo(v.client.get(v.link))
    registra = v.client.post
    v.client.post = lambda pagina, data, headers: registra(pagina, data=data, headers={"origin": sito})
    rinnovato = ricordo(v.registra(RIPRENDI))
    assert rinnovato == aperto and len(rinnovato) == 1
    assert "HttpOnly" in rinnovato[0] and "SameSite=lax" in rinnovato[0] and "Max-Age=1800" in rinnovato[0]
    assert ("Secure" in rinnovato[0]) is sicuro


@pytest.mark.integration
@pytest.mark.parametrize("tipo", ["studio", "winery"])
@pytest.mark.parametrize("caso", ["email-gia-usata", "annullato", "altra-pagina"])
def test_negli_altri_casi_il_riferimento_non_si_rinnova(visita, tipo, caso):  # noqa: F811
    v = visita(tipo)
    v.client.get(v.link)
    chiesta, email = RIPRENDI, "nuova@example.invalid"
    if caso == "email-gia-usata":
        email = v.mondo.mia["titolare"]["email"]
    elif caso == "annullato":
        v.mondo.db.execute("UPDATE invites SET status='revoked',revoked_at=now() WHERE id=%s", (v.invito,))
    else:
        chiesta = "/app/billing"
    assert ricordo(v.registra(chiesta, email=email)) == []
