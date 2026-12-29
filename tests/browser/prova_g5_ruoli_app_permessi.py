"""Studio, collaboratore e amministratore: uscita, crediti, comandi non previsti per il ruolo e studi collegati."""
from __future__ import annotations

import json
import os
import re
import secrets

import prova_collaboratore
import prova_g4_vino_percorso
import pytest
from aiuti_collaboratore import aperta, rifiutata
from aiuti_cantina import al_passo  # noqa: F401 - fixture
from aiuti_etichette import collega, collegamento_a, crea_vino, entra
from aiuti_etichette import prepara as prepara_di_base  # noqa: F401 - fixture
from ambiente import BASE, VINO, crea_account
from area_g5_ruoli_app import cantina, collaboratore, db, incarico, nav, persona, prepara, ruoli, solo  # noqa: F401 - fixture comprese
from passi_comuni2 import persona as nuova_persona
from playwright.sync_api import expect
from prova_etichette import tabella_storico  # noqa: F401 - fixture automatica
from strumenti import crediti, scarica

pytestmark = pytest.mark.area("g5_ruoli_app_permessi")
chi = ruoli("studio", "collaboratore", "admin")
S, L = "/app/wine/{w}", "/app/label/{l}"
IMPOSTAZIONI = "/app/winery/settings"


# ------------------------------------------------------------------ uscita e crediti

USCITE = {
    "/app/start": "/app/start", "/app/dashboard": "/app/dashboard?view=full", "/app/billing": "/app/billing",
    "/app/new-wine-master": "/app/new-wine-master", "/app/new-wine": "/app/new-wine", "/app/new-label": "/app/new-label",
    "/app/labels/search": "/app/labels/search", "/app/wine/…": S, "/app/wine/…/compliance": S + "/compliance", "/app/wine/…/images": S + "/images",
    "/app/wine/…/export": S + "/export", "/app/label/…": L, "/app/label/…/acl": L + "/acl", "/app/label/…/compliance": L + "/compliance",
    "/app/label/…/history": L + "/history", "/app/label/…/image": L + "/image",
}
SOLO_ADMIN = {"/app/winery/logo": "/app/winery/logo", IMPOSTAZIONI: IMPOSTAZIONI}

prova_uscita = solo(prova_collaboratore.prova_uscita, "chi, pagina, partenza", [
    *(("studio", *voce) for voce in USCITE.items()), *(("admin", *voce) for voce in {**USCITE, **SOLO_ADMIN}.items())])
prova_link_dei_crediti = solo(prova_collaboratore.prova_link_dei_crediti, "chi, elemento, href, testo", [
    (ruolo, *voce) for ruolo in ("studio", "admin")
    for voce in (("Menu", "/app/start", "Centro Moduli"), ("Dashboard", "/app/dashboard", "Etichette e lotti"), ("Prezzi pubblici", "/pricing", "QR"))])
prova_menu_senza_strumenti_altrui = solo(prova_collaboratore.prova_menu_senza_strumenti_altrui, "chi", ["studio"])


# ------------------------------------------------------------------ comandi non previsti per il ruolo

# Ogni comando e' riconosciuto da dove porta o da che cosa invia, non dal testo: un pulsante rinominato non sfugge.
IMPOSTA = f'a[href^="{IMPOSTAZIONI}"]'
ASSEGNA, TOGLI, GESTISCI = 'form[action$="/acl/assign"]', 'form[action$="/acl/clear"]', 'form[action$="/management/set"]'
PUBBLICA, GUIDA = 'form[action$="/publish"]', 'a[href="/app/dashboard?view=full"]'
ALTRI_INVITI = ('form[action^="/app/invitations/"][action$="/resend"]', 'form[action^="/app/invitations/"][action$="/revoke"]')

# pagina nel registro, indirizzo, stato del vino, comandi che chi ne ha diritto trova in quella pagina
DI_CHI_COLLABORA = [
    ("/app/dashboard", "/app/dashboard?view=full", "foto", (GESTISCI, PUBBLICA)),
    ("/app/dashboard", "/app/dashboard", "bozza", (GUIDA,)),
    ("/app/wine/…", S, "foto", (GESTISCI, PUBBLICA)),
    ("/app/wine/…", S, "pubblicato", (GESTISCI, 'form[action$="/unpublish"]')),
    ("/app/wine/…/review", S + "/review", "foto", (PUBBLICA,)),
    ("/app/wine/…/complete", S + "/complete", "pubblicato", ('a[href$="/export"]',)),
    ("/app/wine/…/compliance", S + "/compliance", "bozza", ('form[action$="/request-publish-override"]',)),
    ("/app/wine/…/export", S + "/export", "completo", ('a[href="#invio-tipografia"]', 'form[action*="/export/send"]')),
    ("/app/wine/…/access-center", S + "/access-center", "bozza", (IMPOSTA, ASSEGNA, TOGLI)),
    ("/app/label/…", L, "bozza", ('a[href$="/acl"]',)),
    ("/app/label/…/acl", L + "/acl", "bozza", (ASSEGNA, TOGLI)),
    ("/app/labels/search", "/app/labels/search", "bozza", ('a[href$="/acl"]',)),
    ("/app/invitations", "/app/invitations", "bozza", ('form[action="/app/invitations"]',)),
    ("/app/new-wine", "/app/new-wine", "bozza", (IMPOSTA,)),
    ("/app/start", "/app/start", "bozza", ('form a[href="/app/billing"]',)),
]
DELL_AMMINISTRATORE = [
    ("/app/dashboard", "/app/dashboard", "bozza", (GUIDA,)),
    ("/app/wine/…/compliance", S + "/compliance", "bozza", ('form[action$="/request-publish-override"]',)),
    ("/app/invitations", "/app/invitations", "bozza", ('form[action="/app/invitations"]', *ALTRI_INVITI)),
    (IMPOSTAZIONI, IMPOSTAZIONI, "bozza", (
        'form[action="/app/winery/settings/fiscal"]', 'a[href="#profilo-fiscale"]', 'a[href="#studi-grafici"]',
        'form[action="/app/settings/studios/invite"]', *ALTRI_INVITI)),
    ("/app/new-wine", "/app/new-wine", "bozza", (IMPOSTA,)),
    ("/app/start", "/app/start", "bozza", ('form a[href="/app/billing"]',)),
    ("/studio", "/studio", "bozza", ('a[href="#studio-invite-form"]', 'form[action="/studio/invite"]', ALTRI_INVITI[0])),
    ("/studio/settings", "/studio/settings", "bozza", ('section a[href="/app/billing"]',)),
]
NON_PREVISTI = [(ruolo, *voce) for ruolo in ("studio", "collaboratore") for voce in DI_CHI_COLLABORA] + [("admin", *voce) for voce in DELL_AMMINISTRATORE]


@pytest.mark.parametrize("chi, pagina, indirizzo, stato, comandi", NON_PREVISTI)
def prova_g5_comandi_non_previsti(nav, dsn, db, cantina, prepara, chi, pagina, indirizzo, stato, comandi):  # noqa: F811
    """Nessun comando che il server rifiuterebbe, nemmeno in un riquadro chiuso. Chi ne ha diritto, sulla stessa pagina, li trova."""
    dati, page, titolare = prepara(stato), nav.page, cantina["titolare"]
    indirizzo = indirizzo.format(**dati)
    if pagina == "/app/start":
        db.execute("DELETE FROM credit_ledger WHERE user_id=%s", (titolare["id"],))  # l'avviso compare solo senza QR
    if pagina.startswith("/studio"):
        titolare = nuova_persona(db, "studio")
        invita(dsn, titolare, "winery")
    elif set(ALTRI_INVITI) & set(comandi):
        invita(dsn, {**titolare, "role": "winery"}, "studio", winery_id=cantina["cantina_id"])
    altra = nav.altro_accesso(titolare)
    entra(nav, cantina)
    with nav.controllo(pagina, "comandi non previsti per il ruolo", f"non ci sono, mentre chi ne ha diritto li trova: {', '.join(comandi)}"):
        aperta(page.goto(indirizzo))
        aperta(altra.goto(indirizzo))
        for comando in comandi:
            expect(altra.locator("main").locator(comando), f"{comando}: riscontro mancante, la prova non direbbe nulla").not_to_have_count(0)
            expect(page.locator("main").locator(comando)).to_have_count(0)


def invita(dsn, mittente, tipo, **dove):
    """Invito in attesa creato con la funzione dell'app, a un indirizzo inventato."""
    os.environ["DATABASE_URL"] = dsn
    from qrfacile_app.services.invitations import create_invitation

    destinatario = f"invitata-{secrets.token_hex(5)}@example.test"
    creato = create_invitation(invite_type=tipo, inviter={"id": mittente["id"], "role": "winery" if tipo != "winery" else "studio"},
                               recipient_email=destinatario, permissions={"can_view": True, "can_edit": True}, **{"winery_id": None, **dove})
    return {**creato, "email": destinatario}


def gettone(page) -> str:
    return page.locator("input[name=csrf_token]").first.input_value()


@pytest.mark.parametrize("chi", ["admin"])
def prova_g5_invii_riservati_alla_cantina(nav, db, cantina, prepara, chi):  # noqa: F811
    """Inviti, dati fiscali e richiesta di sblocco sono della cantina anche per il server."""
    dati, page, email = prepara("bozza"), nav.page, f"nessuno-{cantina['codice']}@example.test"
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/compliance")
    codice = gettone(page)
    nav.ammetti("403")
    with nav.controllo("/app/wine/…/compliance", "invii riservati alla cantina", "tutti rifiutati, nessun invito e nessun dato cambiato"):
        rifiutata(page, f"/app/wine/{dati['w']}/request-publish-override", {"reason": "prova"})
        rifiutata(page, "/app/invitations", {"recipient_email": email, "invite_type": "studio", "csrf_token": codice})
        rifiutata(page, "/app/settings/studios/invite", {"studio_email": email})
        rifiutata(page, "/app/winery/settings/fiscal", {"name": "Altro nome", "csrf_token": codice})
        assert db.execute("SELECT count(*) AS n FROM invites WHERE invitee_email=%s", (email,)).fetchone()["n"] == 0
        assert db.execute("SELECT name FROM wineries WHERE id=%s", (cantina["cantina_id"],)).fetchone()["name"] == cantina["nome"]


# ------------------------------------------------------------------ amministratore: studi collegati e inviti in attesa


@pytest.mark.parametrize("chi", ["admin"])
def prova_g5_admin_studi_collegati(nav, db, cantina, nuovo_studio, chi):  # noqa: F811
    page, studio, altro = nav.page, nuovo_studio(), nuovo_studio()
    for uno in (studio, altro):
        collega(db, cantina, uno)

    def permessi(uno):
        riga = db.execute("SELECT can_view, can_edit, can_create FROM studio_clients WHERE winery_id=%s AND studio_user_id=%s",
                          (cantina["cantina_id"], uno["id"])).fetchone()
        return riga and tuple(riga.values())

    entra(nav, cantina)
    page.goto(IMPOSTAZIONI)
    scheda = page.locator("article.wineryStudioCard", has_text=studio["nome"])
    with nav.controllo(IMPOSTAZIONI, "salto agli studi collegati", "scorre fino agli studi collegati"):
        page.locator('main a[href="#studios-collegati"]').click()
        expect(page).to_have_url(re.compile("#studios-collegati$"))
        expect(page.locator("#studios-collegati")).to_be_in_viewport()
    for scelta, attesi in (("view", (True, False, False)), ("full", (True, True, True))):
        with nav.controllo(IMPOSTAZIONI, "Salva permessi", f"profilo «{scelta}» salvato solo per lo studio scelto"):
            scheda.get_by_label("Gestisci permessi").select_option(scelta)
            scheda.get_by_role("button", name="Salva permessi", exact=True).click()
            expect(page.get_by_text("Permessi aggiornati e sincronizzati sulle etichette")).to_be_visible()
            assert permessi(studio) == attesi and permessi(altro) == (True, True, False)
    with nav.controllo(IMPOSTAZIONI, "Revoca accesso", "chiede conferma e scollega solo lo studio scelto"):
        nav.finestre.clear()
        scheda.get_by_role("button", name="Revoca accesso", exact=True).click()
        expect(page.get_by_text("Accesso revocato su cantina ed etichette")).to_be_visible()
        assert [f[0] for f in nav.finestre] == ["confirm"]
        assert permessi(studio) is None and permessi(altro) == (True, True, False)


@pytest.mark.parametrize("chi", ["admin"])
def prova_g5_admin_invito_in_attesa(nav, dsn, cantina, prepara, chi):  # noqa: F811
    """La cantina ha invitato uno studio per una sola etichetta: l'amministratore lo vede e arriva ai collegamenti."""
    dati, page = prepara("bozza"), nav.page
    invita(dsn, cantina["titolare"], "label", winery_id=cantina["cantina_id"], label_id=dati["l"])
    entra(nav, cantina)
    for elemento, href, arrivo in (("Inviti e studi", IMPOSTAZIONI, "#studi-grafici"), ("Cambia Studio", f"/app/label/{dati['l']}/acl", TOGLI)):
        page.goto(f"/app/label/{dati['l']}")
        expect(page.get_by_text("Invito in attesa")).to_be_visible()
        with nav.controllo("/app/label/…", elemento, f"dal riquadro dell'invito si apre {href}"):
            page.locator("main .card", has_text="Invito in attesa").locator(f'a[href="{href}"]').click()
            expect(page).to_have_url(re.compile(re.escape(href) + "$"))
            expect(page.locator(arrivo).first).to_be_visible()


# ------------------------------------------------------------------ studio e collaboratore: i propri inviti alle cantine


@pytest.mark.parametrize("chi", ["studio", "collaboratore"])
def prova_g5_inviti_di_chi_collabora(nav, dsn, db, posta, persona, chi):  # noqa: F811
    page, centro = nav.page, "/app/invitations"
    primo, ospite = invita(dsn, persona, "winery"), crea_account(db, "winery")
    ospite["cantina_id"] = db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,1) RETURNING id",
                                      (ospite["id"], f"Cantina Ospite {ospite['codice']}")).fetchone()["id"]

    def stato(numero):
        return db.execute("SELECT status FROM invites WHERE id=%s", (numero,)).fetchone()["status"]

    entra(nav, persona)
    page.goto(centro)
    with nav.controllo(centro, "Reinvia", "la cantina riceve un collegamento nuovo e quello di prima non vale più"):
        page.get_by_role("button", name="Reinvia", exact=True).click()
        nuovo = page.get_by_label("Link di invito").input_value()
        assert nuovo in posta.attendi(primo["email"])[0].get_content() and stato(primo["id"]) == "revoked"
    with nav.controllo("/app/invitations/…/resend", "Centro inviti", "si torna all'elenco, con l'invito nuovo in attesa"):
        page.locator("main").get_by_role("link", name="Centro inviti", exact=True).click()
        expect(page).to_have_url(re.compile(centro + "$"))
        expect(page.locator("article.card", has_text=primo["email"])).to_have_count(2)
    with nav.controllo(centro, "Revoca", "invito annullato: nessuno resta in attesa"):
        page.get_by_role("button", name="Revoca", exact=True).click()
        expect(page.get_by_text("Invito revocato")).to_be_visible()
        attesa = db.execute("SELECT count(*) AS n FROM invites WHERE inviter_user_id=%s AND status='pending'", (persona["id"],)).fetchone()["n"]
        assert attesa == 0
    os.environ["DATABASE_URL"] = dsn
    from qrfacile_app.services.invitations import create_invitation

    accettato = create_invitation(invite_type="winery", inviter={"id": persona["id"], "role": "studio"}, recipient_email=ospite["email"],
                                  winery_id=None, permissions={"can_view": True})
    altra = nav.altro_accesso(ospite)
    altra.goto(f"/app/invite/winery/accept/{accettato['raw_token']}")
    altra.get_by_role("button", name="Accetta invito", exact=True).click()
    expect(altra.get_by_text("Invito accettato correttamente")).to_be_visible()
    collegati = "SELECT count(*) AS n FROM studio_clients WHERE studio_user_id=%s AND winery_id=%s"
    assert db.execute(collegati, (persona["id"], ospite["cantina_id"])).fetchone()["n"] == 1
    page.goto(centro)
    with nav.controllo(centro, "Revoca accesso", "chi ha invitato può chiudere da sé il collegamento, e il pulsante sparisce"):
        page.get_by_role("button", name="Revoca accesso", exact=True).click()
        expect(page.get_by_text("Accesso revocato").first).to_be_visible()
        expect(page.get_by_role("button", name="Revoca accesso", exact=True)).to_have_count(0)
        assert db.execute(collegati, (persona["id"], ospite["cantina_id"])).fetchone()["n"] == 0


# ------------------------------------------------------------------ pezzi del percorso rimasti scoperti


prova_pulsante_nella_scheda_del_cruscotto = solo(
    prova_g4_vino_percorso.prova_pulsante_nella_scheda_del_cruscotto, "chi, passo, pulsante, pagina", [
        (ruolo, *voce) for ruolo in ("studio", "collaboratore")
        for voce in (("ingredienti", "Completa i dati obbligatori", "compliance"), ("foto", "Carica la foto dell’etichetta", "images"))])


@pytest.mark.parametrize("chi", ["studio", "collaboratore"])
def prova_g5_pagina_pubblica_dalla_scheda_del_cruscotto(nav, cantina, prepara, chi):  # noqa: F811
    dati, page = prepara("pubblicato"), nav.page
    entra(nav, cantina)
    page.goto("/app/dashboard")
    with nav.controllo("/app/dashboard", "Apri pagina pubblica", "dalla scheda del vino si apre la pagina che vede chi inquadra il QR"):
        with page.expect_popup() as attesa:
            page.locator(f"#wine-{dati['w']}").get_by_role("link", name="Apri pagina pubblica", exact=True).click()
        expect(attesa.value).to_have_url(f"{BASE}/e/{dati['slug']}")
        expect(attesa.value.get_by_role("heading", level=1)).to_have_text(VINO)


def prova_g5_lotto_di_25_anni(nav, db, cantina):  # noqa: F811
    page = nav.page
    crea_vino(db, cantina)
    entra(nav, cantina)
    page.goto("/app/new-wine")
    with nav.controllo("/app/new-wine", "Crea il lotto (usa 2 QR)", "lotto da 25 anni e due QR della cantina usati"):
        page.get_by_label("Codice lotto").fill("L25")
        page.get_by_label("Durata QR vino").select_option("25")
        page.get_by_role("button", name="Crea il lotto (usa 2 QR)").click()
        expect(page).to_have_url(re.compile(r"/app/wine/\d+/compliance#ingredienti$"))
        riga = db.execute("SELECT lot, qr_duration_years FROM qr_wines WHERE winery_id=%s", (cantina["cantina_id"],)).fetchall()
        assert [tuple(r.values()) for r in riga] == [("L25", 25)] and crediti(db, cantina) == 1


@pytest.mark.parametrize("chi", ["admin"])
def prova_g5_admin_esporta_una_verifica(nav, db, cantina, prepara, chi):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/compliance-replays")
    page.get_by_role("button", name="Salva verifica corrente nello storico").click()
    expect(page.get_by_text("Verifica salvata nello storico")).to_be_visible()
    codice = db.execute("SELECT replay_id::text AS id FROM wine_compliance_replays WHERE wine_id=%s", (dati["w"],)).fetchone()["id"]
    page.goto(f"/app/compliance-replays/{codice}")
    with nav.controllo("/app/compliance-replays/…", "Esporta JSON", "dal dettaglio si scarica il file di questa verifica"):
        nome, contenuto = scarica(page, collegamento_a(page, "Esporta JSON", f"/api/compliance-replays/{codice}/download"))
        assert nome == f"compliance-replay-{codice}.json" and json.loads(contenuto)["wine_id"] == dati["w"]


def prova_g5_preventivo_dai_crediti(nav, cantina):  # noqa: F811
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/billing")
    with nav.controllo("/app/billing", "richiedi un preventivo", "si apre la pagina dell'assistenza"):
        page.locator("main").get_by_role("link", name="richiedi un preventivo", exact=True).first.click()
        expect(page).to_have_url(f"{BASE}/support")
        expect(page.get_by_role("heading", level=1)).to_have_text("Supporto e assistenza")


# ------------------------------------------------------------------ comandi tolti a chi riceveva sempre un rifiuto


@pytest.mark.parametrize("chi", ["studio", "collaboratore"])
def prova_g5_studi_nella_ricerca(nav, cantina, prepara, chi):  # noqa: F811
    prepara("bozza")
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/labels/search")
    with nav.controllo("/app/labels/search", "Studi", "nessun collegamento verso una pagina che risponde sempre di no"):
        expect(page.locator(f'main a[href="{IMPOSTAZIONI}"]')).to_have_count(0, timeout=2_000)


@pytest.mark.parametrize("chi", ["studio", "collaboratore"])
def prova_g5_rollback_in_sola_vista(nav, db, cantina, prepara, persona, chi):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    db.execute("UPDATE studio_clients SET can_edit=FALSE, can_create=FALSE WHERE studio_user_id=%s", (persona["id"],))
    db.execute("""INSERT INTO wine_label_history (wine_label_id, actor_user_id, action, snapshot, created_at)
                  VALUES (%s,%s,'update','{"title_override": "Titolo storico"}',1)""", (dati["l"], cantina["id"]))
    entra(nav, cantina)
    aperta(page.goto(f"/app/label/{dati['l']}/history"))
    with nav.controllo("/app/label/…/history", "Ripristina in sola vista", "nessun pulsante che il server rifiuta"):
        expect(page.get_by_text("per ripristinare una versione chiedi alla cantina il permesso di modifica.")).to_be_visible()
        expect(page.locator('form[action*="/rollback/"] button')).to_have_count(0, timeout=2_000)


@pytest.mark.parametrize("chi", ["admin"])
@pytest.mark.parametrize("da", ["accessi", "cruscotto", "scheda", "impostazioni"])
def prova_g5_admin_senza_inviti_a_uno_studio(nav, db, cantina, prepara, chi, da):  # noqa: F811
    """L'invito lo manda la cantina: solo lei trova il comando, senza studi collegati, cioe' quando serve."""
    dati, page = prepara("bozza"), nav.page
    db.execute("DELETE FROM studio_clients")
    pagina, indirizzo, comando, spiegazione = {
        "accessi": ("/app/wine/…/access-center", S + "/access-center", 'a[href$="#invite-studio"]', True),
        "cruscotto": ("/app/dashboard", "/app/dashboard", GESTISCI + ' option[value="invite"]', False),
        "scheda": ("/app/wine/…", S, GESTISCI + ' option[value="invite"]', False),
        "impostazioni": (IMPOSTAZIONI, IMPOSTAZIONI, 'a[href="#invite-studio"]', True)}[da]
    indirizzo = indirizzo.format(**dati)
    altra = nav.altro_accesso(cantina["titolare"])
    entra(nav, cantina)
    aperta(page.goto(indirizzo))
    aperta(altra.goto(indirizzo))
    with nav.controllo(pagina, "inviti a uno studio", "li trova solo la cantina, che e' l'unica a poterli mandare"):
        expect(altra.locator("main").locator(comando), "riscontro mancante, la prova non direbbe nulla").not_to_have_count(0)
        expect(page.locator("main").locator(comando)).to_have_count(0, timeout=2_000)
        if spiegazione:
            expect(page.locator("main").get_by_text("’invito lo manda la cantina")).to_be_visible()
        else:  # la scelta di chi lavora sulla grafica resta
            expect(page.locator(GESTISCI + ' option[value="self"]')).to_have_count(1)


# ------------------------------------------------------------------ creare con il permesso e la cantina giusti


@pytest.mark.parametrize("chi", ["studio", "collaboratore"])
@pytest.mark.parametrize("pagina", ["/app/new-wine-master", "/app/new-label"], ids=["vino", "etichetta"])
def prova_g5_crea_senza_permesso(nav, db, cantina, prepara, persona, chi, pagina):  # noqa: F811
    prepara("bozza")
    page = nav.page
    db.execute("UPDATE studio_clients SET can_create=FALSE WHERE studio_user_id=%s", (persona["id"],))
    entra(nav, cantina)
    aperta(page.goto(pagina))
    with nav.controllo(pagina, "Crea etichetta senza permesso", "pulsante assente o spento, come nel nuovo lotto"):
        expect(page.locator('main form:is([action="/app/new-wine-master"], [action="/app/new-label/create"]) button[type=submit]:enabled')).to_have_count(0, timeout=2_000)


@pytest.mark.parametrize("chi", ["admin"])
def prova_g5_admin_etichetta_senza_invito(nav, db, cantina, prepara, nuovo_studio, chi):  # noqa: F811
    """L'amministratore non può consegnare un invito: la pagina non lo propone e il server non lo crea."""
    dati, page, studio, titolare = prepara("bozza"), nav.page, nuovo_studio(), nav.altro_accesso(cantina["titolare"])
    indirizzo, invito = f"/app/new-label?wine_id={dati['w']}", "input[name=studio_work_mode][value=invite]"

    def quanti():
        return (db.execute("SELECT count(*) AS n FROM invites WHERE invitee_email=%s", (studio["email"],)).fetchone()["n"],
                db.execute("SELECT count(*) AS n FROM wine_labels WHERE wine_id=%s", (dati["w"],)).fetchone()["n"])

    entra(nav, cantina)
    titolare.goto(indirizzo)
    expect(titolare.locator(invito)).to_have_count(1)
    page.goto(indirizzo)
    nav.ammetti("403")
    with nav.controllo("/app/new-label", "invito a un nuovo studio", "non è proposto: si legge che lo manda la cantina, e il server lo rifiuta"):
        page.locator("details.newWineStudioDetails > summary").click()
        expect(page.get_by_text("l’invito lo manda la cantina dal suo Centro inviti")).to_be_visible()
        expect(page.locator(f"{invito}, input[name=invite_studio_email]")).to_have_count(0)
        rifiutata(page, "/app/new-label/create", {"wine_id": str(dati["w"]), "studio_work_mode": "invite", "invite_studio_email": studio["email"]})
        assert quanti() == (0, 1)
    with nav.controllo("/app/new-label", "Crea etichetta", "senza invito l'etichetta si crea come prima"):
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        expect(page).to_have_url(re.compile(r"/app/label/\d+$"))
        assert quanti() == (0, 2)


@pytest.mark.parametrize("chi", ["admin"])
def prova_g5_admin_cantina_del_nuovo_vino(nav, db, cantina, chi):  # noqa: F811
    page, altra = nav.page, crea_account(db, "winery")
    db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,'0 Prima in elenco',1)", (altra["id"],))
    entra(nav, cantina)
    page.goto("/app/dashboard")
    page.locator('.dashboardHeroActions a[href^="/app/new-wine-master"]').click()
    page.wait_for_url(re.compile("/app/new-wine-master"))
    with nav.controllo("/app/new-wine-master", "Cantina proposta", "è quella su cui l'amministratore sta lavorando"):
        expect(page.get_by_label("Cantina", exact=True)).to_have_value(str(cantina["cantina_id"]), timeout=2_000)
