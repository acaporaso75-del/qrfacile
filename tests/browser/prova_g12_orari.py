"""Crediti e Impostazioni cantina: data e ora italiane, anche a ridosso della mezzanotte. 390 px e desktop."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from aiuti_etichette import Errori, entra
from area_g9_aspetto_scatti import foto
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g12_orari")
# In Italia sono gia' il giorno dopo: d'estate due ore avanti, d'inverno una.
ESTATE, INVERNO = datetime(2026, 7, 1, 22, 30, tzinfo=timezone.utc), datetime(2025, 12, 31, 23, 30, tzinfo=timezone.utc)
SCADENZA = datetime(2031, 7, 1, 22, 30, tzinfo=timezone.utc)
ESTATE_LETTA, INVERNO_LETTO, SCADENZA_LETTA = "02/07/2026 00:30", "01/01/2026 00:30", "02/07/2031 00:30"


def prova_g12_ora_italiana_in_crediti_e_impostazioni(nav, db, cantina, nuovo_studio):
    page, studio = nav.page, nuovo_studio()
    estate, inverno, scadenza = (int(quando.timestamp()) for quando in (ESTATE, INVERNO, SCADENZA))
    db.execute("UPDATE credit_ledger SET created_at=%s WHERE user_id=%s", (estate, cantina["id"]))
    db.execute("""INSERT INTO orders (user_id, billing_winery_id, pack, amount_cents, status, paid_at, created_at, payment_environment)
                  VALUES (%s,%s,'start',100,'paid',%s,%s,'sandbox')""", (cantina["id"], cantina["cantina_id"], inverno, inverno))
    db.execute("""INSERT INTO subscriptions (user_id, winery_id, plan, status, starts_at, expires_at, created_at, updated_at)
                  VALUES (%s,%s,'pro','active',%s,%s,%s,%s)""", (cantina["id"], cantina["cantina_id"], inverno, scadenza, inverno, inverno))
    db.execute("""INSERT INTO studio_clients (studio_user_id, winery_id, can_view, can_edit, can_create, created_at)
                  VALUES (%s,%s,TRUE,FALSE,FALSE,%s)""", (studio["id"], cantina["cantina_id"], estate))
    db.execute("""INSERT INTO invites (token_hash, invite_type, inviter_user_id, inviter_role, invitee_email, target_role, winery_id,
                    permissions_json, status, created_at, expires_at)
                  VALUES (%s,'studio',%s,'winery','studio-orari@example.test','studio',%s,'{"can_view":true}','pending',%s,%s)""",
               (cantina["codice"].ljust(64, "0"), cantina["id"], cantina["cantina_id"], INVERNO, SCADENZA))
    entra(nav, cantina)
    with Errori() as errori:
        for nome, indirizzo, frasi in (
            ("crediti", "/app/billing", ((".billingSubscriptionBox", f"Valido fino al {SCADENZA_LETTA}"),
                                         (".billingOrderRow", f"Richiesta del {INVERNO_LETTO}"), ('td[data-label="Data"]', ESTATE_LETTA))),
            ("impostazioni", "/app/winery/settings", ((".wineryStudioStatus", f"Dal {ESTATE_LETTA[:10]}"),
                                                      (".wineryInvitePending", f"Creato il {INVERNO_LETTO[:10]} · valido fino al {SCADENZA_LETTA[:10]}"))),
        ):
            foto(nav, errori, "cantina", f"g12-orari-{nome}", indirizzo, aperti=True)
            for riquadro, frase in frasi:
                with errori.voce(f"{nome}: {frase}"):
                    expect(page.locator(riquadro).first).to_contain_text(frase)
