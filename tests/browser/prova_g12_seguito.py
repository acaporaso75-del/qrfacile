"""Giro 12, seguito: giorno italiano negli inviti e in Shield; email dell'invito da studio, da Impostazioni cantina e con «Reinvia»."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from aiuti_etichette import entra
from ambiente import crea_account
from playwright.sync_api import expect
from prova_g12_accesso import FRASE, nello_schermo
from prova_ruoli import invito_diretto, link_invito
from prova_studio import nuovo_grafico

pytestmark = pytest.mark.area("g12_seguito")
CENTRO, IMPOSTAZIONI, SHIELD = "/app/invitations", "/app/winery/settings", "/admin/shield"
# In Italia sono gia' il giorno dopo: d'estate due ore avanti, d'inverno una.
CREATO, SCADE = datetime(2026, 7, 1, 22, 30, tzinfo=timezone.utc), datetime(2031, 12, 31, 23, 30, tzinfo=timezone.utc)
CREATO_LETTO, SCADE_LETTA = "02/07/2026", "01/01/2032"


def prova_g12_il_giorno_italiano_negli_inviti(nav, dsn, db, cantina, nuovo_studio):
    page, studio = nav.page, nuovo_studio()
    numero, link = invito_diretto(dsn, cantina, studio, {"can_view": True})
    db.execute("UPDATE invites SET created_at=%s,expires_at=%s WHERE id=%s", (CREATO, SCADE, numero))
    db.execute("""INSERT INTO invites (token_hash,invite_type,inviter_user_id,inviter_role,invitee_email,target_role,permissions_json,status,created_at,expires_at)
                  VALUES (%s,'winery',%s,'studio',%s,'winery','{"can_view":true}','pending',%s,%s)""",
               (uuid.uuid4().hex * 2, studio["id"], f"cantina-{studio['codice']}@example.test", CREATO, SCADE))
    entra(nav, cantina)
    page.goto(CENTRO)
    expect(page.locator("article.card", has_text=studio["email"])).to_contain_text(f"Creato il {CREATO_LETTO} · scadenza {SCADE_LETTA}")
    nello_schermo(page)
    entra(nav, studio)
    page.goto(link)
    expect(page.locator("main")).to_contain_text(f"Scadenza: {SCADE_LETTA}")
    nello_schermo(page)
    page.goto("/studio")
    riga = page.get_by_role("row").filter(has_text=f"cantina-{studio['codice']}")
    expect(riga).to_contain_text(CREATO_LETTO)
    expect(riga).to_contain_text(SCADE_LETTA)
    nello_schermo(page)


def prova_g12_data_e_ora_italiane_in_shield(nav, db):
    page, admin, segno = nav.page, crea_account(db, "admin"), uuid.uuid4()
    db.execute("""INSERT INTO shield_events (id,ts,tenant,kind,severity,reason,action,dedup)
                  VALUES (%s,now()-interval '2 days',0,'SHIELD_PROVA','P2','MOTIVO','HELD',%s)""", (segno, str(segno)))
    quando = db.execute("SELECT ts FROM shield_events WHERE id=%s", (segno,)).fetchone()["ts"]
    entra(nav, admin)
    page.goto(SHIELD)
    with nav.controllo(SHIELD, "Filtra", "l'incidente cercato mostra data e ora italiane", "admin"):
        page.locator("select[name=days]").select_option("7")
        page.locator("input[name=q]").fill(str(segno))
        page.get_by_role("button", name="Filtra").click()
        expect(page.locator("p", has_text=str(segno))).to_contain_text(
            quando.astimezone(ZoneInfo("Europe/Rome")).strftime("%d/%m/%Y %H:%M") + " · P2")
        nello_schermo(page)


@pytest.mark.parametrize("da", ["studio", "impostazioni"])
def prova_g12_il_secondo_invito_dice_quale_link_usare(nav, db, posta, cantina, nuovo_studio, da):
    page = nav.page
    if da == "studio":
        chi = nuovo_grafico(db, "studio")
        email, pagina, campo, pulsante, tipo = f"cantina-{chi['codice']}@example.test", "/studio", "Email della cantina da invitare", "Invita una cantina", "winery"
    else:
        chi, email = cantina, nuovo_studio()["email"]
        pagina, campo, pulsante, tipo = IMPOSTAZIONI, "Email studio", "Invita studio", "studio"
    entra(nav, chi)
    for volta, atteso in enumerate(("il primo messaggio non parla di altri link", "il secondo messaggio dice di usare il suo link"), 1):
        page.goto(pagina)
        with nav.controllo(pagina, pulsante, atteso, "studio" if da == "studio" else "cantina"):
            page.get_by_label(campo, exact=True).fill(email)
            page.get_by_role("button", name=pulsante, exact=True).click()
            messaggi = [m.get_content() for m in posta.attendi(email, volta)]
            assert len(messaggi) == volta and (FRASE in messaggi[-1]) is (volta == 2)
            nello_schermo(page)
    ospite = nav.nuovo_contesto().new_page()
    nav.ammetti("410")
    ospite.goto(link_invito(messaggi[0], tipo))
    expect(ospite.locator("main")).to_contain_text("Questo invito è stato revocato")
    ospite.goto(link_invito(messaggi[1], tipo))
    expect(ospite.locator("main")).to_contain_text("Sei stato invitato")


def prova_g12_reinvia_un_invito_nato_con_l_etichetta(nav, db, posta, cantina, nuovo_studio, bozza):
    page, email = nav.page, nuovo_studio()["email"]
    entra(nav, cantina)
    page.goto(f"/app/new-label?wine_id={bozza}")
    page.locator("details.newWineStudioDetails > summary").click()
    page.locator("input[name=studio_work_mode][value=invite]").check()
    page.get_by_label("Email Studio Grafico").fill(email)
    page.get_by_role("button", name="Crea etichetta", exact=True).click()
    expect(page).to_have_url(re.compile(r"/app/label/\d+$"))
    assert posta.per(email) == []
    for volta, atteso in enumerate(("il primo link mandato davvero: l'email non parla di altri link", "poi l'email dice che sostituisce il precedente"), 1):
        page.goto(CENTRO)
        with nav.controllo(CENTRO, "Reinvia", atteso):
            page.locator("article.card", has_text=email).get_by_role("button", name="Reinvia", exact=True).click()
            expect(page.locator("main .h1")).to_have_text("Nuovo link di invito")
            testo = posta.attendi(email, volta)[-1].get_content()
            assert page.get_by_label("Link di invito").input_value() in testo
            assert ("sostituisce quello ricevuto in precedenza" in testo) is (volta == 2)
        # Un minuto dopo si può reinviare.
        db.execute("UPDATE invites SET last_sent_at=now()-interval '2 minutes' WHERE invitee_email=%s AND last_sent_at IS NOT NULL", (email,))
