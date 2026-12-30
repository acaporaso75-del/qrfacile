"""Giro 12, seguito: giorno italiano negli inviti e in Shield, e che cosa dicono del link precedente le altre email di invito."""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from test_audit_invitations_database import OWNER, STUDIO, db, site  # noqa: F401 - fixture condivise
from test_g12_accesso import FORSE, SOSTITUITO, corpo, nessuna_frase
from test_g12_admin import ISTANTI, fuso_del_server  # noqa: F401 - fuso_del_server e' una fixture
from test_shield_wine import lab  # noqa: F401 - fixture condivisa
from test_shield_wine import request as richiesta_shield
from test_ux_studio_acquisti import TOKEN, inviting, words  # noqa: F401 - inviting e' una fixture

from qrfacile_app import invitations_ui, premium_ui
from qrfacile_app.services import invitations

PRECEDENTE = "e sostituisce quello ricevuto in precedenza"
DALLO_STUDIO, DALLE_IMPOSTAZIONI = ("/studio/invite", "winery_email", OWNER), ("/app/settings/studios/invite", "studio_email", STUDIO)
STRADE = pytest.mark.parametrize("strada", [DALLO_STUDIO, DALLE_IMPOSTAZIONI], ids=["studio", "impostazioni"])

# ------------------------------------------------------------------ ora italiana


@pytest.mark.parametrize("istante, letto", ISTANTI)
def test_il_giorno_di_un_invito_e_quello_italiano(fuso_del_server, istante, letto):  # noqa: F811
    for fuso in (timezone.utc, timezone(timedelta(hours=-5)), timezone(timedelta(hours=9))):
        assert invitations_ui.format_date(istante.astimezone(fuso)) == letto[:10]


def test_un_invito_senza_data_mostra_un_trattino():
    assert invitations_ui.format_date(None) == "-"


@pytest.mark.integration
@pytest.mark.parametrize("fuso", ["UTC", "America/New_York", "Asia/Tokyo"])
def test_centro_inviti_invito_e_area_studio_mostrano_il_giorno_italiano(inviting, db, monkeypatch, fuso):  # noqa: F811
    client, _, _ = inviting
    monkeypatch.setenv("PGOPTIONS", f"-c timezone={fuso}")  # il database consegna le date in questo fuso
    dalla_cantina = invitations.create_invitation(invite_type="studio", inviter=OWNER, recipient_email=STUDIO["email"], winery_id=100)
    invitations.create_invitation(invite_type="winery", inviter=STUDIO, recipient_email=OWNER["email"], winery_id=None)
    creato, scade = datetime(2026, 7, 1, 22, 30, tzinfo=timezone.utc), datetime(2031, 12, 31, 23, 30, tzinfo=timezone.utc)
    db.execute("UPDATE invites SET created_at=%s,expires_at=%s", (creato, scade))
    centro = words(client.get("/app/invitations").text)
    assert centro.count("Creato il 02/07/2026 · scadenza 01/01/2032") == 2
    assert "Scadenza: 01/01/2032" in words(client.get(f"/app/invite/studio/accept/{dalla_cantina['raw_token']}").text)
    studio = client.get("/studio").text
    assert re.search(r'data-label="Creato">02/07/2026<', studio) and re.search(r'data-label="Scadenza">01/01/2032<', studio)
    assert db.execute("SELECT DISTINCT created_at,expires_at FROM invites").fetchall() == [{"created_at": creato, "expires_at": scade}]


@pytest.mark.integration
def test_shield_mostra_data_e_ora_italiane(lab, monkeypatch):  # noqa: F811
    from qrfacile_app.shield import admin

    monkeypatch.setattr(admin, "require_any_role", lambda *a: {"id": 9})
    monkeypatch.setattr(admin, "csrf_input", lambda *a: "")
    monkeypatch.setenv("PGOPTIONS", os.environ["PGOPTIONS"] + " -c timezone=America/New_York")
    lab.execute("""INSERT INTO shield_events(id,ts,tenant,qr,kind,severity,reason,action,dedup)
                   VALUES(gen_random_uuid(),now()-interval '3 days',1,31,'PROVA','P2','MOTIVO','HELD','g12')""")
    lab.execute("""INSERT INTO shield_versions(tenant,qr,actor,ts,target,digest,reason,kind,valid_until)
                   VALUES(1,31,9,now()-interval '5 days','','','MOTIVO','PROVA',now())""")
    lab.execute("INSERT INTO shield_health(component,state,detail,ts) VALUES('ClamAV','OK','pronto',now()-interval '1 minute')")

    def letta(tabella):
        return lab.execute(f"SELECT ts FROM {tabella}").fetchone()["ts"].astimezone(ZoneInfo("Europe/Rome")).strftime("%d/%m/%Y %H:%M")

    pagina = words(admin.dashboard(richiesta_shield(), days=30, q="", severity="", export=False).body.decode())
    assert f"ClamAV · OK · pronto · {letta('shield_health')}" in pagina
    assert f"{letta('shield_events')} · P2 · PROVA" in pagina
    assert re.search(rf"QR 31 · v\d+ · {letta('shield_versions')} · PROVA", pagina)


# ------------------------------------------------------------------ inviti da studio e da Impostazioni cantina


def invia(client, strada, email=None):
    indirizzo, campo, persona = strada
    risposta = client.post(indirizzo, data={campo: email or persona["email"]})
    assert risposta.status_code in (200, 303) and "err=" not in risposta.headers.get("location", "")


def link(messaggio):
    trovato, = TOKEN.findall(corpo(messaggio))
    return trovato


@pytest.mark.integration
@STRADE
def test_il_secondo_invito_dice_di_usare_il_suo_link(inviting, strada):  # noqa: F811
    client, sent, _ = inviting
    invia(client, strada)
    invia(client, strada)
    assert nessuna_frase(sent[0]) and corpo(sent[1]).count(SOSTITUITO) == 1 and FORSE not in corpo(sent[1])
    assert [invitations.get_invitation(link(m))["status"] for m in sent] == ["revoked", "pending"]


@pytest.mark.integration
@STRADE
@pytest.mark.parametrize("caso", ["altra-persona", "annullato", "scaduto", "mai-mandato"])
def test_senza_un_link_ancora_valido_da_sostituire_non_lo_dice(inviting, db, strada, caso):  # noqa: F811
    client, sent, _ = inviting
    invia(client, strada, "altro@example.invalid" if caso == "altra-persona" else None)
    if caso == "annullato":
        invitations.revoke_or_resend(invite_id=invitations.get_invitation(link(sent[0]))["id"], actor=STUDIO if strada is DALLO_STUDIO else OWNER)
    elif caso == "scaduto":
        db.execute("UPDATE invites SET created_at=now()-interval '2 days',expires_at=now()-interval '1 day'")
    elif caso == "mai-mandato":
        db.execute("UPDATE invites SET send_attempts=0,last_sent_at=NULL")
    invia(client, strada)
    assert len(sent) == 2 and all(nessuna_frase(m) for m in sent)


@pytest.mark.integration
@STRADE
def test_se_la_prima_email_non_e_partita_non_lo_afferma(inviting, strada):  # noqa: F811
    client, sent, smtp = inviting
    smtp.fail = True
    invia_senza_esito = client.post(strada[0], data={strada[1]: strada[2]["email"]})
    assert invia_senza_esito.status_code in (200, 303) and sent == []
    smtp.fail = False
    invia(client, strada)
    assert FORSE in corpo(sent[0]) and SOSTITUITO not in corpo(sent[0])


@pytest.mark.integration
@STRADE
def test_un_controllo_non_riuscito_non_ferma_l_email(inviting, monkeypatch, caplog, strada):  # noqa: F811
    client, sent, _ = inviting
    invia(client, strada)
    monkeypatch.setattr(invitations_ui, "REPLACED_INVITE", "SELECT manca FROM nessuna_tabella WHERE id=%s")
    invia(client, strada)
    assert len(sent) == 2 and nessuna_frase(sent[1]) and link(sent[1])
    assert "replaced invitation not read" in caplog.text and strada[2]["email"] not in caplog.text


@pytest.mark.integration
def test_la_frase_non_parla_di_altre_cantine_o_studi(inviting, db):  # noqa: F811
    client, sent, _ = inviting
    db.execute("INSERT INTO wineries(id,owner_user_id,name) VALUES (200,3,'Cantina Riservata')")
    invitations.create_invitation(invite_type="studio", inviter={"id": 3, "role": "winery"}, recipient_email=STUDIO["email"], winery_id=200)
    invitations.create_invitation(invite_type="winery", inviter={"id": 3, "role": "studio"}, recipient_email=OWNER["email"], winery_id=None)
    for strada in (DALLO_STUDIO, DALLE_IMPOSTAZIONI):
        invia(client, strada)
    assert len(sent) == 2 and all(nessuna_frase(m) and "Riservata" not in corpo(m) for m in sent)


@pytest.mark.integration
@STRADE
def test_durante_l_invio_non_resta_nulla_di_aperto(inviting, db, monkeypatch, strada):  # noqa: F811
    client, sent, smtp = inviting
    vero, aperte = smtp.send_message, []

    def spia(self, messaggio):
        aperte.append(db.execute("""SELECT count(*) AS n FROM pg_stat_activity WHERE datname=current_database()
                                    AND pid<>pg_backend_pid() AND state LIKE 'idle in transaction%%'""").fetchone()["n"])
        aperte.append(db.execute("SELECT count(*) AS n FROM pg_locks WHERE relation='invites'::regclass AND pid<>pg_backend_pid()").fetchone()["n"])
        return vero(self, messaggio)

    monkeypatch.setattr(smtp, "send_message", spia)
    invia(client, strada)
    invia(client, strada)
    assert SOSTITUITO in corpo(sent[1]) and aperte == [0, 0, 0, 0]


# ------------------------------------------------------------------ «Reinvia»


def nato_con_un_etichetta(db):  # noqa: F811
    """Come «Crea etichetta» con «Invita nuovo Studio»: l'invito c'è, ma nessuno ne ha mai visto il link."""
    with db.cursor() as cur:
        premium_ui._create_studio_invite_for_context(cur, winery_id=100, inviter_user_id=OWNER["id"], studio_email=STUDIO["email"],
                                                     wine_id=70, label_id=10)
    return db.execute("SELECT max(id) AS n FROM invites").fetchone()["n"]


def reinvia(client, numero):
    risposta = client.post(f"/app/invitations/{numero}/resend")
    assert risposta.status_code == 200
    return TOKEN.findall(risposta.text)[0]


@pytest.mark.integration
def test_reinvia_non_parla_di_un_link_mai_mandato(inviting, db):  # noqa: F811
    client, sent, _ = inviting
    numero = nato_con_un_etichetta(db)
    nuovo = reinvia(client, numero)
    assert nessuna_frase(sent[0]) and "Il link scade dopo 14 giorni.\n" in corpo(sent[0]) and nuovo in corpo(sent[0])
    # Da qui in poi un link è stato mandato davvero: la frase torna.
    db.execute("UPDATE invites SET last_sent_at=now()-interval '2 minutes' WHERE last_sent_at IS NOT NULL")
    reinvia(client, invitations.get_invitation(nuovo)["id"])
    assert PRECEDENTE in corpo(sent[1])


@pytest.mark.integration
@pytest.mark.parametrize("caso", ["mandato", "scaduto", "vecchio-archivio", "vecchio-codice"])
def test_reinvia_negli_altri_casi_dice_ancora_che_sostituisce(inviting, db, caso):  # noqa: F811
    client, sent, _ = inviting
    numero = nato_con_un_etichetta(db)
    db.execute({
        "mandato": "UPDATE invites SET send_attempts=1,last_sent_at=now()-interval '2 minutes'",
        "scaduto": "UPDATE invites SET send_attempts=1,created_at=now()-interval '20 days',last_sent_at=now()-interval '20 days',expires_at=now()-interval '6 days'",
        # Copiato dalla vecchia tabella: non si sa se l'email era partita, quindi la frase e' quella prudente.
        "vecchio-archivio": """UPDATE invites SET audit_metadata='{"legacy_table":"studio_invites"}'""",
        "vecchio-codice": "UPDATE invites SET legacy_token='codice-di-prova'",
    }[caso])
    reinvia(client, numero)
    attesa, altra = (FORSE, PRECEDENTE) if caso == "vecchio-archivio" else (PRECEDENTE, FORSE)
    assert corpo(sent[0]).count(attesa) == 1 and altra not in corpo(sent[0]) and SOSTITUITO not in corpo(sent[0])


@pytest.mark.integration
def test_reinvia_dopo_un_email_non_partita_usa_la_frase_prudente(inviting, db):  # noqa: F811
    client, sent, _ = inviting
    numero = nato_con_un_etichetta(db)
    db.execute("UPDATE invites SET send_attempts=1")
    reinvia(client, numero)
    testo = corpo(sent[0])
    assert testo.count("Se ti è già arrivato un altro link per questo invito, usa questo") == 1
    assert PRECEDENTE not in testo and SOSTITUITO not in testo


@pytest.mark.integration
def test_reinvia_dice_il_vero_se_insieme_ne_sostituisce_uno_mandato(inviting, db):  # noqa: F811
    client, sent, _ = inviting
    client.post("/app/invitations", data={"recipient_email": STUDIO["email"], "invite_type": "label", "label_id": 10})
    db.execute("UPDATE invites SET wine_id=70")
    reinvia(client, nato_con_un_etichetta(db))
    assert corpo(sent[1]).count(SOSTITUITO) == 1 and PRECEDENTE not in corpo(sent[1])
    assert invitations.get_invitation(link(sent[0]))["status"] == "revoked"


@pytest.mark.integration
def test_il_reinvio_dal_vecchio_indirizzo_delle_impostazioni(inviting, db):  # noqa: F811
    client, sent, _ = inviting
    invia(client, DALLE_IMPOSTAZIONI)
    for atteso in (True, False):
        db.execute("UPDATE invites SET last_sent_at=now()-interval '2 minutes'")
        if not atteso:
            db.execute("UPDATE invites SET send_attempts=0,last_sent_at=NULL")
        impronta = db.execute("SELECT token_hash FROM invites WHERE status='pending'").fetchone()["token_hash"]
        assert client.post(f"/app/settings/studios/invites/{impronta}/resend").status_code == 303
        assert (SOSTITUITO in corpo(sent[-1])) is atteso and nessuna_frase(sent[-1]) is not atteso
    assert len(sent) == 3
