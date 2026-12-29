"""Giro 13, inviti: che cosa dice la pagina dopo «Reinvia» e da quando comincia «Oggi» in Shield."""
from __future__ import annotations

import re
import time
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from aiuti_etichette import entra
from ambiente import crea_account
from playwright.sync_api import expect
from prova_g12_accesso import nello_schermo

pytestmark = pytest.mark.area("g13_inviti")
CENTRO, SHIELD = "/app/invitations", "/admin/shield"
CERTA = "Il link precedente non funziona più."
PRUDENTE = "Se avevi già mandato un altro link per questo invito, il precedente non vale più."


def crea_etichetta_con_invito(page, bozza, email):
    page.goto(f"/app/new-label?wine_id={bozza}")
    page.locator("details.newWineStudioDetails > summary").click()
    page.locator("input[name=studio_work_mode][value=invite]").check()
    page.get_by_label("Email Studio Grafico").fill(email)
    page.get_by_role("button", name="Crea etichetta", exact=True).click()
    expect(page).to_have_url(re.compile(r"/app/label/\d+$"))


@pytest.mark.parametrize("parte", [True, False], ids=["email-partita", "email-non-partita"])
def prova_g13_la_pagina_di_reinvia_dice_il_vero(nav, db, posta, cantina, bozza, parte):
    page = nav.page
    # Il finto server di posta rifiuta gli indirizzi che cominciano cosi'.
    email = f"{'studio' if parte else 'rifiutato'}-{uuid.uuid4().hex[:10]}@example.test"
    esito, seconda = ("Email inviata", CERTA) if parte else ("Email non inviata", PRUDENTE)
    entra(nav, cantina)
    crea_etichetta_con_invito(page, bozza, email)
    for attesa, descrizione in ((None, "nessun link mandato prima: la pagina non ne parla"),
                                (seconda, "la pagina dice che cosa succede al link di prima")):
        page.goto(CENTRO)
        with nav.controllo(CENTRO, "Reinvia", f"{esito}: {descrizione}"):
            page.locator("article.card", has_text=email).get_by_role("button", name="Reinvia", exact=True).click()
            expect(page.locator("main .h1")).to_have_text("Nuovo link di invito")
            expect(page.locator("main")).to_contain_text(esito)
            for frase in (CERTA, PRUDENTE):
                expect(page.get_by_text(frase, exact=True)).to_have_count(int(frase == attesa))
            nello_schermo(page)
        # Un minuto dopo un invio riuscito si puo' reinviare; dopo uno fallito, subito.
        db.execute("UPDATE invites SET last_sent_at=now()-interval '2 minutes' WHERE invitee_email=%s AND last_sent_at IS NOT NULL", (email,))
    assert len(posta.per(email)) == (2 if parte else 0)


def prova_g13_oggi_in_shield_comincia_a_mezzanotte_italiana(nav, db):
    page, admin = nav.page, crea_account(db, "admin")
    # A ridosso della mezzanotte si aspetta: la prova deve stare tutta nello stesso giorno italiano.
    if (resta := 3600 - time.time() % 3600) < 60:
        time.sleep(resta + 1)
    mezzanotte = datetime.now(ZoneInfo("Europe/Rome")).replace(hour=0, minute=0, second=0, microsecond=0)
    dentro, fuori = uuid.uuid4(), uuid.uuid4()
    tipo = f"G13_{uuid.uuid4().hex[:8]}"
    for numero, quando in ((dentro, mezzanotte), (fuori, mezzanotte - timedelta(seconds=1))):
        db.execute("""INSERT INTO shield_events (id,ts,tenant,kind,severity,reason,action,dedup)
                      VALUES (%s,%s,0,%s,'P2','MOTIVO','HELD',%s)""", (numero, quando, tipo, str(numero)))
    entra(nav, admin)
    page.goto(SHIELD)
    for giorni, visti in (("7", {dentro, fuori}), ("1", {dentro})):
        with nav.controllo(SHIELD, "Filtra", f"giorni {giorni}: {len(visti)} incidenti a cavallo della mezzanotte italiana", "admin"):
            page.locator("select[name=days]").select_option(giorni)
            page.locator("input[name=q]").fill(tipo)
            page.get_by_role("button", name="Filtra").click()
            expect(page.locator("select[name=days]")).to_have_value(giorni)
            for numero in (dentro, fuori):
                expect(page.locator("p", has_text=str(numero))).to_have_count(int(numero in visti))
            nello_schermo(page)
