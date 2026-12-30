"""Accesso, uscita, email gia' registrata e prova terminata, per i ruoli non ancora coperti."""
from __future__ import annotations

import os
import re

import pytest
from ambiente import BASE
from grafica_comuni2 import scegli_grafica, tabelle_della_grafica
from passi_admin_studio import entra
from passi_comuni2 import ACCESSO, RUOLI, persona, rientra, sessioni
from playwright.sync_api import expect
from prova_comuni2_accesso import CAMPI, registra
from strumenti import pulsante_uscita

pytestmark = pytest.mark.area("g6_ruoli_accesso")
RESTA, ESCI = "Resta collegato", "Esci dall’account"
CAMBIA = "Esci da questo account"
CENTRO = "QRFACILE · Centro Moduli"


@pytest.fixture(scope="session", autouse=True)
def tabelle(dsn):
    tabelle_della_grafica(dsn)


def prova_accesso_dell_amministratore(nav, db):
    page, admin = nav.page, persona(db, "admin")
    page.goto("/login")
    with nav.controllo("/login", "Entra", "sessione aperta e si arriva al Centro Moduli", "admin"):
        rientra(page, admin)
        expect(page).to_have_url(f"{BASE}/app/start")
        expect(page).to_have_title(CENTRO)
        assert sessioni(db, admin) == 1
    page.context.clear_cookies()
    page.goto("/admin")
    with nav.controllo("/login", "Entra", "dopo l'accesso si apre la pagina di amministrazione chiesta", "admin"):
        rientra(page, admin)
        expect(page).to_have_url(f"{BASE}/admin")
        expect(page).to_have_title("QRFACILE · Admin")


@pytest.mark.parametrize("ruolo", [r for r in RUOLI if r != "cantina"])
def prova_resta_o_esci(nav, db, ruolo):
    page, account = nav.page, persona(db, ruolo)
    entra(nav, account)
    page.goto("/logout")
    with nav.controllo("/logout", RESTA, "si apre il Centro Moduli con la sessione ancora aperta", ruolo):
        page.get_by_role("link", name=RESTA, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/start")
        expect(page).to_have_title(CENTRO)
        assert sessioni(db, account) == 1
    page.goto("/logout")
    with nav.controllo("/logout", ESCI, "sessione cancellata e si arriva all'accesso", ruolo):
        pulsante_uscita(page, ESCI, "main").click()
        expect(page).to_have_url(ACCESSO)
        assert sessioni(db, account) == 0
    page.goto("/app/start")
    expect(page).to_have_url(re.compile(r"/login\?"))


def prova_uscita_da_visitatore(nav, db):
    """Senza una sessione aperta non c'e' nulla da cui uscire: la pagina lo dice e porta all'accesso."""
    page, account = nav.page, persona(db, "studio")
    page.goto("/logout")
    expect(page.get_by_role("heading", name="Non c’è un accesso attivo")).to_be_visible()
    expect(page.get_by_role("link", name=RESTA, exact=True)).to_have_count(0)
    with nav.controllo("/logout", "Accedi", "si arriva all'accesso e poi al Centro Moduli", "visitatore"):
        page.locator("main").get_by_role("link", name="Accedi", exact=True).click()
        expect(page).to_have_url(f"{BASE}/login")
        rientra(page, account)
        expect(page).to_have_url(f"{BASE}/app/start")
        expect(page).to_have_title(CENTRO)


@pytest.mark.parametrize("pagina", CAMPI)
@pytest.mark.parametrize("ruolo", ["cantina", "business"])
def prova_accedi_con_email_gia_registrata(nav, db, ruolo, pagina):
    page, account = nav.page, persona(db, ruolo)
    nav.ammetti("422")  # la risposta con l'errore, letta senza ricaricare la pagina
    entra(nav, account)
    quanti = db.execute("SELECT count(*) AS n FROM users").fetchone()["n"]
    registra(page, pagina, account)
    with nav.controllo(pagina, "Accedi", "chi e' gia' entrato arriva subito alla pagina di partenza", ruolo, "/login?next={form.login_next}"):
        if ruolo == "business":
            nav.ammetti("403")  # gli inviti restano chiusi all'azienda: la pagina lo spiega
        page.locator("#email-error").get_by_role("link", name="Accedi", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/invitations")
        assert db.execute("SELECT count(*) AS n FROM users").fetchone()["n"] == quanti
        if ruolo == "business":
            expect(page.locator("main")).to_contain_text("account studio o collaboratore")
            expect(pulsante_uscita(page, CAMBIA, "main")).to_be_visible()
        else:
            expect(page.locator(".sidebarUserEmail")).to_have_text(account["email"])
        assert sessioni(db, account) >= 1


@pytest.mark.parametrize("ruolo", [r for r in RUOLI if r != "studio"])
def prova_consulta_i_piani(nav, db, ruolo):
    page, account, pagina = nav.page, persona(db, ruolo), "/app/ai/link/prova"
    scegli_grafica(db, account, "link")
    db.execute("""INSERT INTO module_passes (owner_id, sku, source, request_key, amount_cents, starts_at, ends_at)
                  VALUES (%s,'trial','trial',%s,0,now()-interval '91 days',now()-interval '1 day')""", (account["id"], f"vecchia-{account['codice']}"))
    entra(nav, account)
    page.goto(pagina)
    expect(page.get_by_role("button", name="Avvia 90 giorni gratis e continua")).to_have_count(0)
    with nav.controllo(pagina, "Consulta i piani", "a prova terminata porta ai piani", ruolo):
        page.get_by_role("link", name="Consulta i piani", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/piani")
        expect(page.get_by_text(re.compile("Prova terminata il"))).to_be_visible()


@pytest.mark.parametrize("tipo, serve", [("studio", "studio o collaboratore"), ("collaborator", "studio o collaboratore"), ("winery", "cantina")])
def prova_invito_aperto_da_un_azienda(nav, dsn, db, cantina, nuovo_studio, tipo, serve):
    """L'azienda invitata legge quale account serve ed esce da li'; l'invito resta in attesa e nulla viene collegato."""
    os.environ["DATABASE_URL"] = dsn
    from qrfacile_app.services.invitations import create_invitation

    page, azienda = nav.page, persona(db, "business")
    da_studio = tipo == "winery"
    mittente = {"id": nuovo_studio()["id"], "role": "studio"} if da_studio else {"id": cantina["id"], "role": "winery"}
    invito = create_invitation(invite_type=tipo, inviter=mittente, recipient_email=azienda["email"],
                               winery_id=None if da_studio else cantina["cantina_id"], permissions={"can_view": True})
    page.goto(f"/app/invite/{tipo}/accept/{invito['raw_token']}")
    with nav.controllo(f"/app/invite/{tipo}/accept/…", "Accedi per accettare", "si torna all'invito, che spiega quale account serve", "business",
                       "/login?next=/app/invite/resume"):
        page.get_by_role("link", name="Accedi per accettare", exact=True).click()
        rientra(page, azienda)
        expect(page).to_have_url(f"{BASE}/app/invite/resume")
        expect(page.locator("body")).to_contain_text(f"Questo invito richiede un account {serve}.")
        for pulsante in ("Accetta invito", "Rifiuta"):
            expect(page.get_by_role("button", name=pulsante)).to_have_count(0)
        page.wait_for_load_state()  # senza lo stile la larghezza non vale
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    with nav.controllo("/app/invite/resume", CAMBIA, "sessione cancellata e si arriva all'accesso", "business"):
        page.get_by_role("button", name=CAMBIA, exact=True).click()
        expect(page).to_have_url(ACCESSO)
        assert sessioni(db, azienda) == 0
        assert db.execute("SELECT status FROM invites WHERE id=%s", (invito["id"],)).fetchone()["status"] == "pending"
        assert db.execute("SELECT count(*) AS n FROM studio_clients WHERE studio_user_id=%s", (azienda["id"],)).fetchone()["n"] == 0
