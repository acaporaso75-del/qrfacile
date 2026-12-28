"""Area studio grafico: menu, profilo, workspace, commissioni. Stessi percorsi per studio e collaboratore."""
from __future__ import annotations

import re
import secrets
import time

import psycopg
import pytest
from ambiente import VINO, crea_account
from passi_admin_studio import COMMISSIONI, arrivato, due_clic, entra, in_vista, nome, scade_la_sessione, segui, uscito
from playwright.sync_api import expect
from strumenti import vino

pytestmark = pytest.mark.area("studio")
RUOLI = {"studio": "studio", "collaborator": "collaboratore", "admin": "admin"}


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute(COMMISSIONI)


def nuovo_grafico(db, tipo):
    account = {**crea_account(db, tipo), "ruolo": RUOLI[tipo]}
    if tipo == "studio":
        db.execute("INSERT INTO studios (user_id, company_name, created_at) VALUES (%s,%s,1)",
                   (account["id"], f"Studio Segno {account['codice']}"))
    return account


@pytest.fixture(params=["studio", "collaborator"])
def grafico(request, db):
    return nuovo_grafico(db, request.param)


@pytest.fixture(params=["studio", "collaborator", "admin"])
def persona(request, db):
    return nuovo_grafico(db, request.param)


def collega(db, account, cantina, etichetta_del_vino):
    """Collega lo studio alla cantina e gli assegna l'etichetta, come fanno invito e assegnazione."""
    if account["ruolo"] == "admin":
        return
    db.execute("""INSERT INTO studio_clients (studio_user_id, winery_id, can_view, can_edit, can_create, created_at)
                  VALUES (%s,%s,TRUE,TRUE,FALSE,1)""", (account["id"], cantina["cantina_id"]))
    db.execute("""INSERT INTO label_collaborators (wine_label_id, collaborator_user_id, role, can_view, can_edit, can_media, can_export)
                  VALUES (%s,%s,'studio',TRUE,TRUE,TRUE,TRUE)""", (etichetta_del_vino, account["id"]))


@pytest.fixture
def etichetta(db, cantina, bozza):
    return db.execute(
        """INSERT INTO wine_labels (wine_id, winery_id, qr_item_id, label_type, created_at, updated_at)
           VALUES (%s,%s,%s,'front',1,1) RETURNING id""",
        (bozza, cantina["cantina_id"], vino(db, bozza)["qr_item_id"])).fetchone()["id"]


@pytest.mark.parametrize("elemento, arrivo, scheda", [
    ("Home", "home", False), ("Login", "accesso", False), ("Registrati come Cantina", "registra-cantina", False),
    ("Termini di servizio", "termini", True), ("informativa privacy", "privacy", True), ("Ho già un account", "accesso", False),
])
def prova_link_della_registrazione_studio(nav, elemento, arrivo, scheda):
    zona = ".topbar-actions" if elemento in ("Home", "Login", "Registrati come Cantina") else 'form[action="/register-studio"]'
    with nav.controllo("/register-studio", elemento, f"apre la pagina giusta: {nome(arrivo)}", "visitatore"):
        assert arrivato(segui(nav.page, "/register-studio", elemento, zona, scheda), arrivo)


def prova_link_dell_area_studio(nav, db, persona):
    entra(nav, persona)
    ruolo = persona["ruolo"]
    for elemento, arrivo, zona in (
        ("Menu", "menu", ".topbar-actions"), ("Crediti", "crediti", ".topbar-actions"),
        ("Profilo Studio", "profilo", ".topbar-actions"), ("Profilo Studio", "profilo", ".studioHero"),
        ("Crediti e piani", "crediti", "#studio-invite-form"),
    ):
        with nav.controllo("/studio", elemento, f"apre la pagina giusta: {nome(arrivo)}", ruolo):
            assert arrivato(segui(nav.page, "/studio", elemento, zona), arrivo)
    for elemento in ("Invita una cantina", "Nuovo invito"):
        with nav.controllo("/studio", elemento, "porta al modulo di invito nella stessa pagina", ruolo):
            assert in_vista(segui(nav.page, "/studio", elemento), "studio-invite-form")
    with nav.controllo("/studio", "Logout", "sessione chiusa: la pagina non si riapre, nemmeno con Indietro", ruolo):
        assert uscito(segui(nav.page, "/studio", "Logout", ".topbar-actions"), db, persona)


def prova_link_del_profilo_studio(nav, db, persona):
    entra(nav, persona)
    ruolo = persona["ruolo"]
    link = [("Area Studio", "studio", ".topbar-actions"), ("Crediti", "crediti", ".topbar-actions"), ("Menu", "menu", ".topbar-actions")]
    if ruolo == "admin":
        link += [("Vai ad Area Studio", "studio", "section"), ("Console admin", "admin", "section")]
    else:
        link += [("Apri Area Studio", "studio", "section"), ("Crediti e piani", "crediti", "section")]
    for elemento, arrivo, zona in link:
        with nav.controllo("/studio/settings", elemento, f"apre la pagina giusta: {nome(arrivo)}", ruolo):
            assert arrivato(segui(nav.page, "/studio/settings", elemento, zona), arrivo)
    with nav.controllo("/studio/settings", "Logout", "sessione chiusa: la pagina non si riapre, nemmeno con Indietro", ruolo):
        assert uscito(segui(nav.page, "/studio/settings", "Logout", ".topbar-actions"), db, persona)


def prova_link_storico_dell_invito(nav, db, persona):
    """Le righe con un codice leggibile sono solo quelle di prima della migrazione degli inviti."""
    page, codice, adesso = nav.page, secrets.token_urlsafe(24), int(time.time())
    invitata = f"storica-{persona['codice']}@example.test"
    db.execute("""INSERT INTO studio_invites (token, inviter_user_id, studio_email, can_view, can_edit, created_at, expires_at)
                  VALUES (%s,%s,%s,TRUE,TRUE,%s,%s)""", (codice, persona["id"], invitata, adesso, adesso + 86400))
    entra(nav, persona)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.goto("/studio")
    riga = page.get_by_role("row").filter(has_text=invitata)
    with nav.controllo("/studio", "Copia link invito", "il link giusto si incolla in un campo", persona["ruolo"]):
        riga.get_by_role("button", name="Copia link invito").click()
        expect(riga.get_by_role("button", name="Copiato")).to_be_visible()
        campo = page.get_by_label("Email della cantina da invitare")
        campo.focus()
        page.keyboard.press("Control+V")
        expect(campo).to_have_value(re.compile(rf"/register-winery\?invite={codice}$"))
    with nav.controllo("/studio", "Apri registrazione", "si apre la registrazione con l'invito riconosciuto", persona["ruolo"]):
        with page.context.expect_page() as attesa:
            riga.get_by_role("link", name="Apri registrazione").click()
        arrivato(attesa.value, "registra-cantina")
        expect(attesa.value.get_by_text("Invito Studio rilevato")).to_be_visible()
        expect(attesa.value.locator("main, body").first).to_contain_text(invitata)


def prova_invita_una_cantina(nav, db, posta, grafico):
    page, email = nav.page, f"cantina-{grafico['codice']}@example.test"
    entra(nav, grafico)
    page.goto("/studio")

    def inviti():
        return db.execute("SELECT * FROM invites WHERE inviter_user_id=%s ORDER BY id", (grafico["id"],)).fetchall()

    def premi(testo):
        page.get_by_label("Email della cantina da invitare").fill(testo)
        page.get_by_role("button", name="Invita una cantina").click()

    with nav.controllo("/studio", "Invita una cantina", "campo vuoto e indirizzo sbagliato: nessun invito", grafico["ruolo"]):
        premi("")
        assert page.get_by_label("Email della cantina da invitare").evaluate("e => e.validity.valueMissing")
        premi("senza chiocciola")
        expect(page.get_by_role("alert")).to_contain_text("Email non valida")
        assert inviti() == []
    with nav.controllo("/studio", "Invita una cantina", "invito salvato con i permessi scelti ed email spedita", grafico["ruolo"]):
        page.get_by_label("Permessi richiesti alla cantina").select_option("view")
        premi(email)
        expect(page.get_by_text("Invito creato ed email inviata alla cantina")).to_be_visible()
        invito, = inviti()
        assert (invito["invitee_email"], invito["status"], invito["permissions_json"]["can_edit"]) == (email, "pending", False)
        assert "/app/invite/winery/accept/" in posta.attendi(email)[0].get_content()
    with nav.controllo("/studio", "Profilo Studio", "il profilo conta l'invito in attesa", grafico["ruolo"]):
        page.locator(".topbar-actions").get_by_role("link", name="Profilo Studio").click()
        riquadro = page.locator("section .card .card", has_text="Inviti in attesa")
        expect(riquadro.locator(".h1")).to_have_text("1")


def prova_link_del_workspace(nav, db, persona, cantina, bozza, etichetta):
    collega(db, persona, cantina, etichetta)
    if persona["ruolo"] == "admin":
        db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], persona["id"]))
    entra(nav, persona)
    ruolo, da, pagina = persona["ruolo"], f"/studio/winery/{cantina['cantina_id']}", "/studio/winery/…"
    immagini = (f"/app/wine/{bozza}/images", "QRFACILE · Immagini", VINO)
    export = (f"/app/wine/{bozza}/export", re.compile("QRFacile"), VINO)
    for elemento, arrivo, zona in (
        ("← Studio", "studio", ".topbar-actions"), ("Dashboard", "bacheca-vini", ".topbar-actions"),
        ("Dashboard lotti", "bacheca-vini", ".studioWineryHero"), ("Immagini", immagini, ".studioLabelActions"),
        ("Export QR", export, ".studioLabelActions"),
        ("Apri etichetta", (f"/app/label/{etichetta}", re.compile("QRFACILE"), VINO), ".studioLabelActions"),
    ):
        with nav.controllo(pagina, elemento, f"apre la pagina giusta: {nome(arrivo)}", ruolo):
            assert arrivato(segui(nav.page, da, elemento, zona), arrivo)
    with nav.controllo(pagina, "Apri etichette", "porta alle etichette nella stessa pagina", ruolo):
        assert in_vista(segui(nav.page, da, "Apri etichette"), "studio-labels")
    with nav.controllo("/studio", "Apri workspace", "apre la cantina giusta", ruolo):
        arrivo = segui(nav.page, "/studio", "Apri workspace", f'.studioClientCard:has-text("{cantina["nome"]}")')
        assert arrivato(arrivo, (da, "QRFACILE · Studio · Cantina", cantina["nome"]))
    with nav.controllo(pagina, "Logout", "sessione chiusa: la pagina non si riapre, nemmeno con Indietro", ruolo):
        assert uscito(segui(nav.page, da, "Logout", ".topbar-actions"), db, persona)


def prova_suggerimento_del_pacchetto(nav, db, persona, cantina, etichetta):
    page, pagina = nav.page, "/studio/winery/…"
    collega(db, persona, cantina, etichetta)
    entra(nav, persona)
    page.goto(f"/studio/winery/{cantina['cantina_id']}")
    scelta = page.get_by_label("Pacchetto consigliato per la cantina")
    salva = page.get_by_role("button", name="Salva suggerimento")
    valore = scelta.locator("option").nth(1).get_attribute("value")

    def salvato():
        return [r["recommended_pack"] for r in db.execute("SELECT recommended_pack FROM studio_clients WHERE winery_id=%s", (cantina["cantina_id"],))]

    if persona["ruolo"] == "admin":
        with nav.controllo(pagina, "Salva suggerimento", "all'amministratore dice che lo salva lo studio e non cambia nulla", "admin"):
            scelta.select_option(valore)
            salva.click()
            expect(page.get_by_role("alert")).to_contain_text("va salvato dallo Studio collegato")
            assert salvato() == []
        return
    with nav.controllo(pagina, "Salva suggerimento", "scelta salvata e mostrata dopo la ricarica, anche premendo due volte", persona["ruolo"]):
        scelta.select_option(valore)
        due_clic(page, salva)
        expect(page.get_by_text("Piano suggerito aggiornato")).to_be_visible()
        assert salvato() == [valore]
        page.reload()
        expect(scelta).to_have_value(valore)
    with nav.controllo(pagina, "Salva suggerimento", "«Da valutare» toglie il suggerimento", persona["ruolo"]):
        scelta.select_option("")
        salva.click()
        expect(page.get_by_text("Piano suggerito aggiornato")).to_be_visible()
        assert salvato() == [None]
    with nav.controllo(pagina, "Salva suggerimento", "con la sessione scaduta torna all'accesso e non salva", persona["ruolo"]):
        scelta.select_option(valore)
        scade_la_sessione(db, persona)
        salva.click()
        expect(page).to_have_url(re.compile("/login"))
        assert salvato() == [None]
    with nav.controllo(pagina, "Salva suggerimento", "dopo la revoca della cantina l'accesso è negato", persona["ruolo"]):
        entra(nav, persona)
        page.goto(f"/studio/winery/{cantina['cantina_id']}")
        db.execute("DELETE FROM studio_clients WHERE studio_user_id=%s", (persona["id"],))
        salva.click()
        expect(page).to_have_url(re.compile(r"/studio\?err="))
        expect(page.get_by_role("alert")).to_contain_text("Accesso negato")
        expect(page.get_by_text("Nessuna cantina collegata.")).to_be_visible()


def prova_link_delle_commissioni(nav, db, grafico):
    entra(nav, grafico)
    with nav.controllo("/studio/commissions", "Menu", "apre il Centro Moduli", grafico["ruolo"]):
        assert arrivato(segui(nav.page, "/studio/commissions", "Menu", ".topbar-actions"), "menu")
    with nav.controllo("/studio/commissions", "Logout", "sessione chiusa: la pagina non si riapre, nemmeno con Indietro", grafico["ruolo"]):
        assert uscito(segui(nav.page, "/studio/commissions", "Logout", ".topbar-actions"), db, grafico)


def prova_richiesta_di_pagamento(nav, db, grafico):
    page, pagina = nav.page, "/studio/commissions"

    def commissione(importo, stato="available"):
        db.execute("INSERT INTO commission_ledger (studio_user_id, amount_eur, status) VALUES (%s,%s,%s)", (grafico["id"], importo, stato))

    def stato():
        richieste = db.execute("SELECT amount_eur, iban, beneficiary, status FROM payout_requests WHERE studio_user_id=%s", (grafico["id"],)).fetchall()
        voci = db.execute("SELECT status FROM commission_ledger WHERE studio_user_id=%s ORDER BY id", (grafico["id"],)).fetchall()
        return [(float(r["amount_eur"]), r["iban"], r["beneficiary"], r["status"]) for r in richieste], [v["status"] for v in voci]

    commissione("150.50")
    commissione("30", "maturing")
    entra(nav, grafico)
    page.goto(pagina)
    expect(page.get_by_text("Soglia non raggiunta")).to_be_visible()
    richiedi = page.get_by_role("button", name="Richiedi Payout")
    expect(richiedi).to_have_count(0)
    commissione("60")
    page.reload()
    with nav.controllo(pagina, "Richiedi Payout", "con i campi vuoti o di soli spazi non parte nulla", grafico["ruolo"]):
        richiedi.click()
        assert page.get_by_label("IBAN", exact=True).evaluate("e => e.validity.valueMissing")
        page.get_by_label("IBAN", exact=True).fill("   ")
        page.get_by_label("Beneficiario", exact=True).fill("   ")
        richiedi.click()
        expect(page.get_by_role("alert")).to_contain_text("Dati non validi")
        assert stato() == ([], ["available", "maturing", "available"])
    with nav.controllo(pagina, "Richiedi Payout", "richiesta salvata con l'importo disponibile, saldi aggiornati", grafico["ruolo"]):
        page.get_by_label("IBAN", exact=True).fill("IBAN-DI-PROVA")
        page.get_by_label("Beneficiario", exact=True).fill("Studio Prova")
        richiedi.click()
        expect(page.get_by_text("Richiesta inviata")).to_be_visible()
        assert stato() == ([(210.5, "IBAN-DI-PROVA", "Studio Prova", "requested")], ["requested", "maturing", "requested"])
        expect(page.locator(".card .card", has_text="Richiesto")).to_contain_text("210.50€")
        expect(richiedi).to_have_count(0)
    page.go_back()
    expect(page.get_by_text("Soglia non raggiunta")).to_be_visible()
    expect(richiedi).to_have_count(0)
    commissione("250")
    page.reload()
    vecchia = page.context.new_page()
    vecchia.goto(pagina)
    with nav.controllo(pagina, "Richiedi Payout", "da una pagina vecchia la stessa somma non si chiede due volte", grafico["ruolo"]):
        for scheda, messaggio in ((page, "Richiesta inviata"), (vecchia, "Soglia non raggiunta")):
            scheda.get_by_label("IBAN", exact=True).fill("IBAN-DI-PROVA")
            scheda.get_by_label("Beneficiario", exact=True).fill("Studio Prova")
            scheda.get_by_role("button", name="Richiedi Payout").click()
            expect(scheda.locator(".note", has_text=messaggio).first).to_be_visible()
        assert [r[0] for r in stato()[0]] == [210.5, 250.0]


def prova_percorsi_chiusi_a_chi_non_e_studio(nav, cantina):
    page = nav.page
    nav.ammetti("403")
    entra(nav, cantina)
    with nav.controllo("/studio", "apertura della pagina", "la cantina non entra nelle pagine dello studio"):
        for indirizzo in ("/studio", "/studio/settings", "/studio/commissions", f"/studio/winery/{cantina['cantina_id']}"):
            assert page.goto(indirizzo).status == 403, indirizzo
            expect(page.get_by_role("heading", name="Accesso non consentito")).to_be_visible()
