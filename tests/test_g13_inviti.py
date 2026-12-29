"""Giro 13, inviti: che cosa dicono la pagina e l'email di «Reinvia», testo di chi non ha fatto l'accesso, «Oggi» in Shield."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException, Request
from test_audit_invitations_database import OWNER, STUDIO, db, site  # noqa: F401 - fixture condivise
from test_g12_accesso import FORSE, SOSTITUITO, corpo, invia, nessuna_frase
from test_g12_seguito import PRECEDENTE, nato_con_un_etichetta
from test_shield_wine import lab  # noqa: F401 - fixture condivisa
from test_shield_wine import request as richiesta_shield
from test_ux_studio_acquisti import TOKEN, inviting, words  # noqa: F401 - inviting e' una fixture

from qrfacile_app import auth_core
from qrfacile_app.services import invitations

CERTA = "Il link precedente non funziona più."
PRUDENTE = "Se avevi già mandato un altro link per questo invito, il precedente non vale più."
MAI_PARTITA = "UPDATE invites SET send_attempts=1,last_sent_at=NULL"
PARTITA = "UPDATE invites SET send_attempts=1,last_sent_at=now()-interval '2 minutes'"
ARCHIVIO = """UPDATE invites SET audit_metadata='{"legacy_table":"studio_invites"}'"""
SCADUTO = "UPDATE invites SET created_at=now()-interval '20 days',expires_at=now()-interval '6 days'"


def reinvia(client, numero):
    """Preme «Reinvia»: il testo della pagina e il numero del nuovo invito."""
    risposta = client.post(f"/app/invitations/{numero}/resend")
    assert risposta.status_code == 200
    codice, = TOKEN.findall(risposta.text)
    return words(risposta.text), invitations.get_invitation(codice)["id"]


def controlla(pagina, messaggio, *, in_pagina, nell_email):
    for frase in (CERTA, PRUDENTE):
        assert pagina.count(frase) == int(frase == in_pagina), pagina
    if nell_email is None:
        assert nessuna_frase(messaggio) and "Il link scade dopo 14 giorni.\n" in corpo(messaggio)
    for frase in (PRECEDENTE, SOSTITUITO, FORSE):
        assert corpo(messaggio).count(frase) == int(frase == nell_email), corpo(messaggio)


# ------------------------------------------------------------------ «Reinvia»


@pytest.mark.integration
@pytest.mark.parametrize("prima, in_pagina, nell_email", [
    ([], None, None),
    ([PARTITA], CERTA, PRECEDENTE),
    ([PARTITA, SCADUTO], CERTA, PRECEDENTE),
    ([MAI_PARTITA], PRUDENTE, FORSE),
    ([MAI_PARTITA, SCADUTO], None, None),
], ids=["mai-mandato", "partito", "scaduto-e-partito", "non-partito", "scaduto-e-mai-partito"])
def test_reinvia_parla_del_link_di_prima_solo_quando_e_vero(inviting, db, prima, in_pagina, nell_email):  # noqa: F811
    client, sent, _ = inviting
    numero = nato_con_un_etichetta(db)
    for comando in prima:
        db.execute(comando)
    pagina, _ = reinvia(client, numero)
    controlla(pagina, sent[0], in_pagina=in_pagina, nell_email=nell_email)


@pytest.mark.integration
@pytest.mark.parametrize("scaduto", [False, True], ids=["in-attesa", "scaduto"])
@pytest.mark.parametrize("tipo", ["label", "wine", "studio"])
def test_un_invito_del_vecchio_archivio_forse_non_era_mai_partito(inviting, db, tipo, scaduto):  # noqa: F811
    client, sent, _ = inviting
    numero = nato_con_un_etichetta(db)
    db.execute(ARCHIVIO)
    db.execute("""UPDATE invites SET invite_type=%s,label_id=CASE WHEN %s='label' THEN label_id END,
                  wine_id=CASE WHEN %s<>'studio' THEN wine_id END""", (tipo, tipo, tipo))
    if scaduto:
        db.execute(SCADUTO)
        db.execute("UPDATE invites SET status='expired'")
    pagina, nuovo = reinvia(client, numero)
    controlla(pagina, sent[0], in_pagina=PRUDENTE, nell_email=FORSE)
    # Questa volta l'email e' partita davvero: dal reinvio successivo la frase e' certa.
    db.execute("UPDATE invites SET last_sent_at=now()-interval '2 minutes' WHERE id=%s", (nuovo,))
    pagina, _ = reinvia(client, nuovo)
    controlla(pagina, sent[1], in_pagina=CERTA, nell_email=PRECEDENTE)


@pytest.mark.integration
def test_un_invito_del_vecchio_archivio_reinviato_dopo_un_invio_riuscito(inviting, db):  # noqa: F811
    client, sent, _ = inviting
    numero = nato_con_un_etichetta(db)
    db.execute(ARCHIVIO)
    db.execute(PARTITA)
    pagina, _ = reinvia(client, numero)
    controlla(pagina, sent[0], in_pagina=CERTA, nell_email=PRECEDENTE)


@pytest.mark.integration
def test_due_reinvii_di_fila_con_il_primo_non_riuscito(inviting, db):  # noqa: F811
    client, sent, smtp = inviting
    smtp.fail = True
    pagina, nuovo = reinvia(client, nato_con_un_etichetta(db))
    assert sent == [] and "Email non inviata" in pagina and CERTA not in pagina and PRUDENTE not in pagina
    assert db.execute("SELECT send_attempts,last_sent_at FROM invites WHERE id=%s", (nuovo,)).fetchone() == {"send_attempts": 1, "last_sent_at": None}
    smtp.fail = False
    # Nessuna attesa e nessun ritocco al database: il primo tentativo non e' partito, si riprova subito.
    pagina, ultimo = reinvia(client, nuovo)
    assert len(sent) == 1 and "Email inviata" in pagina
    controlla(pagina, sent[0], in_pagina=PRUDENTE, nell_email=FORSE)
    stati = {r["id"]: r["status"] for r in db.execute("SELECT id,status FROM invites").fetchall()}
    assert stati.pop(ultimo) == "pending" and set(stati.values()) == {"revoked"}


@pytest.mark.integration
def test_reinvia_dice_il_vero_se_insieme_ne_sostituisce_uno_mandato(inviting, db):  # noqa: F811
    client, sent, _ = inviting
    invia(client, invite_type="label", label_id=10)
    db.execute("UPDATE invites SET wine_id=70")
    pagina, _ = reinvia(client, nato_con_un_etichetta(db))
    controlla(pagina, sent[1], in_pagina=CERTA, nell_email=SOSTITUITO)


# ------------------------------------------------------------------ accesso


@pytest.mark.parametrize("cookie, atteso", [(b"", "/login?next=/app"), (b"session_token=vecchio", "/login?next=/app&expired=1")])
def test_senza_accesso_il_testo_dice_accedi_e_porta_ancora_alla_stessa_pagina(cookie, atteso):
    richiesta = Request({"type": "http", "method": "GET", "scheme": "https", "path": "/app", "query_string": b"", "root_path": "",
                         "headers": [(b"host", b"qr.example.test"), (b"cookie", cookie)], "server": ("qr.example.test", 443)})
    with pytest.raises(HTTPException) as errore:
        auth_core._redirect_login(richiesta)
    assert (errore.value.status_code, errore.value.headers) == (303, {"Location": atteso})
    assert errore.value.detail == "Accedi per continuare"


# ------------------------------------------------------------------ Shield


def _utc(*parti):
    return datetime(*parti, tzinfo=timezone.utc)


@pytest.mark.integration
@pytest.mark.parametrize("fuso", ["UTC", "America/New_York", "Asia/Tokyo"])
@pytest.mark.parametrize("adesso, giorni, inizio", [
    (_utc(2026, 1, 15, 12), 1, _utc(2026, 1, 14, 23)),
    (_utc(2026, 7, 1, 21, 30), 1, _utc(2026, 6, 30, 22)),
    (_utc(2026, 7, 1, 22, 30), 1, _utc(2026, 7, 1, 22)),
    # I giorni dei cambi d'ora del 2026 e quelli dopo: la mezzanotte italiana si sposta di un'ora.
    (_utc(2026, 3, 29, 12), 1, _utc(2026, 3, 28, 23)),
    (_utc(2026, 3, 30, 12), 1, _utc(2026, 3, 29, 22)),
    (_utc(2026, 3, 30, 12), 7, _utc(2026, 3, 23, 23)),
    (_utc(2026, 10, 25, 12), 1, _utc(2026, 10, 24, 22)),
    (_utc(2026, 10, 26, 12), 1, _utc(2026, 10, 25, 23)),
    (_utc(2026, 10, 26, 12), 7, _utc(2026, 10, 19, 22)),
    (_utc(2026, 4, 10, 12), 30, _utc(2026, 3, 11, 23)),
])
def test_in_shield_i_giorni_cominciano_a_mezzanotte_italiana(lab, monkeypatch, fuso, adesso, giorni, inizio):  # noqa: F811
    from qrfacile_app.shield import admin

    monkeypatch.setattr(admin, "require_any_role", lambda *a: {"id": 9})
    monkeypatch.setattr(admin, "csrf_input", lambda *a: "")
    # Solo qui l'orologio del database e' fermo: la funzione di prova viene trovata prima di quella vera.
    lab.execute(f"CREATE FUNCTION now() RETURNS timestamptz LANGUAGE sql STABLE AS $$SELECT '{adesso.isoformat()}'::timestamptz$$")
    monkeypatch.setenv("PGOPTIONS", os.environ["PGOPTIONS"] + f",pg_catalog -c timezone={fuso}")
    with admin.pg() as conn:
        assert conn.execute("SELECT now() AS t").fetchone()["t"] == adesso
    for nome, quando in (("DENTRO", inizio), ("FUORI", inizio - timedelta(seconds=1))):
        lab.execute("""INSERT INTO shield_events(id,ts,tenant,qr,kind,severity,reason,action,dedup)
                       VALUES(gen_random_uuid(),%s,1,31,%s,'P2','MOTIVO','HELD',%s)""", (quando, nome, nome))

    def apri(export):
        return admin.dashboard(richiesta_shield(), days=giorni, q="", severity="", export=export).body.decode()

    assert "DENTRO" in apri(False) and "FUORI" not in apri(False)
    assert json.loads(apri(True))["counts"]["aperti"] == 1
