"""Studio, collaboratore e amministratore: uscita, crediti, comandi non previsti per il ruolo e studi collegati.

I difetti ancora aperti sono prove che devono fallire (xfail): quando l'app viene corretta il segno va tolto.
"""
from __future__ import annotations

import os
import re

import prova_collaboratore
import pytest
from aiuti_collaboratore import aperta, rifiutata
from aiuti_etichette import ASSEGNA, collega, collegamento_a, entra, testo_pagina
from aiuti_etichette import prepara as prepara_di_base  # noqa: F401 - fixture
from ambiente import crea_account
from area_g5_ruoli_app import cantina, collaboratore, db, incarico, nav, persona, prepara, ruoli, solo  # noqa: F401 - fixture comprese
from playwright.sync_api import expect
from prova_etichette import tabella_storico  # noqa: F401 - fixture automatica

pytestmark = pytest.mark.area("g5_ruoli_app_permessi")
chi = ruoli("studio", "collaboratore", "admin")
S, L = "/app/wine/{w}", "/app/label/{l}"
IMPOSTAZIONI = "/app/winery/settings"


def difetto(motivo):
    return pytest.mark.xfail(strict=True, raises=AssertionError, reason=motivo)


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

DI_CHI_COLLABORA = [
    ("/app/dashboard", "/app/dashboard", "foto", ("Salva", "Pubblica pagina ufficiale", "Vedi la dashboard completa", "Esci")),
    ("/app/wine/…", S, "foto", ("Salva", "Pubblica")),
    ("/app/wine/…", S, "pubblicato", ("Salva", "Togli dalla pubblicazione")),
    ("/app/wine/…/review", S + "/review", "foto", ("Pubblica etichetta",)),
    ("/app/wine/…/complete", S + "/complete", "pubblicato", ("Invialo per email",)),
    ("/app/wine/…/compliance", S + "/compliance", "bozza", ("Invia richiesta all’assistenza",)),
    ("/app/wine/…/export", S + "/export", "completo", ("Invia alla tipografia", "Invialo per email alla tipografia")),
    ("/app/wine/…/access-center", S + "/access-center", "bozza", (
        "1. Studi autorizzati", "Assegna uno studio", "Cambia studio", "Rimuovi studio assegnato · Gestisco io", "Invita prima uno studio")),
    ("/app/label/…", L, "bozza", ("Assegna Studio", "Cambia Studio", "Inviti e studi", "Studi grafici autorizzati", "Studio assegnato")),
    ("/app/label/…/acl", L + "/acl", "bozza", ("Gestisco io", "Assegna a questo studio", "Gestisci studi grafici autorizzati")),
    ("/app/labels/search", "/app/labels/search", "bozza", ("Cambia gestione",)),
    ("/app/invitations", "/app/invitations", "bozza", ("Crea invito",)),
    ("/app/new-wine", "/app/new-wine", "bozza", ("impostazioni della cantina",)),
    ("/app/start", "/app/start", "bozza", ("Crediti e acquisti",)),
]
DELL_AMMINISTRATORE = [
    ("/app/dashboard", "/app/dashboard", "bozza", ("Vedi la dashboard completa", "Esci")),
    ("/app/wine/…/compliance", S + "/compliance", "bozza", ("Invia richiesta all’assistenza",)),
    ("/app/invitations", "/app/invitations", "bozza", ("Crea invito", "Reinvia", "Revoca", "Revoca accesso")),
    (IMPOSTAZIONI, IMPOSTAZIONI, "bozza", (
        "Salva profilo fiscale", "Dati e fatturazione", "Studi grafici", "Invia altro invito", "Reinvia", "Revoca")),
    ("/app/new-wine", "/app/new-wine", "bozza", ("impostazioni della cantina",)),
    ("/app/start", "/app/start", "bozza", ("Crediti e acquisti",)),
    ("/studio", "/studio", "bozza", ("Invita una cantina", "Reinvia")),
    ("/studio/settings", "/studio/settings", "bozza", ("Apri Area Studio", "Crediti e piani")),
]
NON_PREVISTI = [(ruolo, *voce) for ruolo in ("studio", "collaboratore") for voce in DI_CHI_COLLABORA] + [("admin", *voce) for voce in DELL_AMMINISTRATORE]


@pytest.mark.parametrize("chi, pagina, indirizzo, stato, comandi", NON_PREVISTI)
def prova_g5_comandi_non_previsti(nav, cantina, prepara, chi, pagina, indirizzo, stato, comandi):  # noqa: F811
    """Nessun pulsante che il server rifiuterebbe, nemmeno dentro un riquadro chiuso."""
    dati, page = prepara(stato), nav.page
    entra(nav, cantina)
    with nav.controllo(pagina, "comandi non previsti per il ruolo", f"non ci sono: {', '.join(comandi)}"):
        aperta(page.goto(indirizzo.format(**dati)))
        expect(page.locator("main")).to_be_visible()
        for nome in comandi:
            for tipo in ("button", "link"):
                expect(page.locator("main").get_by_role(tipo, name=nome, exact=True, include_hidden=True)).to_have_count(0)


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
    with nav.controllo(IMPOSTAZIONI, "Gestisci studio collegato", "scorre fino agli studi collegati"):
        collegamento_a(page, "Gestisci studio collegato", "#studios-collegati").click()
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
def prova_g5_admin_invito_in_attesa(nav, dsn, db, cantina, nuovo_studio, prepara, chi):  # noqa: F811
    """La cantina ha invitato uno studio per una sola etichetta: l'amministratore lo vede e arriva ai collegamenti."""
    os.environ["DATABASE_URL"] = dsn
    from qrfacile_app.services.invitations import create_invitation

    dati, page = prepara("bozza"), nav.page
    create_invitation(invite_type="label", inviter={"id": cantina["id"], "role": "winery"}, recipient_email=nuovo_studio()["email"],
                      winery_id=cantina["cantina_id"], label_id=dati["l"], permissions={"can_view": True, "can_edit": True})
    entra(nav, cantina)
    for elemento, href, testo in (("Inviti e studi", IMPOSTAZIONI, "Studi grafici autorizzati"), ("Cambia Studio", f"/app/label/{dati['l']}/acl", ASSEGNA)):
        page.goto(f"/app/label/{dati['l']}")
        expect(page.get_by_text("Invito in attesa")).to_be_visible()
        with nav.controllo("/app/label/…", elemento, f"si apre {href} con «{testo}»"):
            collegamento_a(page, elemento, href).click()
            expect(page).to_have_url(re.compile(re.escape(href) + "$"))
            expect(testo_pagina(page)).to_contain_text(testo, use_inner_text=True, ignore_case=True)


# ------------------------------------------------------------------ difetti ancora aperti


@pytest.mark.parametrize("chi", ["studio", "collaboratore"])
@difetto("labels_search.py: «Studi» porta alle impostazioni della cantina, chiuse a chi collabora")
def prova_g5_difetto_studi_nella_ricerca(nav, cantina, prepara, chi):  # noqa: F811
    prepara("bozza")
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/labels/search")
    with nav.controllo("/app/labels/search", "Studi", "nessun collegamento verso una pagina che risponde sempre di no"):
        expect(page.locator(f'main a[href="{IMPOSTAZIONI}"]')).to_have_count(0, timeout=2_000)


@pytest.mark.parametrize("chi", ["studio", "collaboratore"])
@difetto("label_history_ui.py: «Rollback» compare anche a chi puo' solo guardare")
def prova_g5_difetto_rollback_in_sola_vista(nav, db, cantina, prepara, persona, chi):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    db.execute("UPDATE studio_clients SET can_edit=FALSE, can_create=FALSE WHERE studio_user_id=%s", (persona["id"],))
    db.execute("""INSERT INTO wine_label_history (wine_label_id, actor_user_id, action, snapshot, created_at)
                  VALUES (%s,%s,'update','{"title_override": "Titolo storico"}',1)""", (dati["l"], cantina["id"]))
    entra(nav, cantina)
    aperta(page.goto(f"/app/label/{dati['l']}/history"))
    with nav.controllo("/app/label/…/history", "Rollback in sola vista", "nessun pulsante che il server rifiuta"):
        expect(page.get_by_role("button", name="Rollback")).to_have_count(0, timeout=2_000)


@pytest.mark.parametrize("chi", ["studio", "collaboratore"])
@pytest.mark.parametrize("pagina", ["/app/new-wine-master", "/app/new-label"], ids=["vino", "etichetta"])
@difetto("wine_master_ui.py e premium_ui.py: «Crea etichetta» resta acceso senza il permesso di creare")
def prova_g5_difetto_crea_senza_permesso(nav, db, cantina, prepara, persona, chi, pagina):  # noqa: F811
    prepara("bozza")
    page = nav.page
    db.execute("UPDATE studio_clients SET can_create=FALSE WHERE studio_user_id=%s", (persona["id"],))
    entra(nav, cantina)
    aperta(page.goto(pagina))
    with nav.controllo(pagina, "Crea etichetta senza permesso", "pulsante assente o spento, come nel nuovo lotto"):
        expect(page.locator("main").get_by_role("button", name="Crea etichetta", exact=True, disabled=False)).to_have_count(0, timeout=2_000)


@pytest.mark.parametrize("chi", ["admin"])
@pytest.mark.parametrize("da", ["accessi", "cruscotto", "impostazioni"])
@difetto("per l'amministratore gli inviti a uno studio portano a un modulo che nella pagina non c'e'")
def prova_g5_difetto_admin_invita_uno_studio(nav, db, cantina, prepara, chi, da):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    db.execute("DELETE FROM studio_clients")  # senza studi collegati: e' lo stato in cui compaiono questi pulsanti
    pagina, partenza, elemento = {
        "accessi": ("/app/wine/…/access-center", f"/app/wine/{dati['w']}/access-center", "Invita prima uno studio"),
        "cruscotto": ("/app/dashboard", "/app/dashboard", "Salva"),
        "impostazioni": (IMPOSTAZIONI, IMPOSTAZIONI, "Invita studio")}[da]
    entra(nav, cantina)
    page.goto(partenza)
    if da == "cruscotto":
        page.get_by_label("Gestione grafica").select_option("invite")
    pulsante = page.locator("main").get_by_role("button" if da == "cruscotto" else "link", name=elemento, exact=True)
    assert pulsante.count() == 1 or pytest.fail(f"manca «{elemento}»")
    with nav.controllo(pagina, elemento, "si arriva al modulo per invitare lo studio"):
        pulsante.click()
        expect(page).to_have_url(re.compile("#invite-studio$"))
        expect(page.locator("#invite-studio")).to_be_visible(timeout=2_000)


@pytest.mark.parametrize("chi", ["admin"])
@difetto("premium_ui.py: l'invito creato dall'amministratore con l'etichetta non si puo' ne' vedere come link ne' reinviare")
def prova_g5_difetto_admin_invito_con_l_etichetta(nav, db, cantina, prepara, nuovo_studio, chi):  # noqa: F811
    dati, page, studio = prepara("bozza"), nav.page, nuovo_studio()
    entra(nav, cantina)
    page.goto(f"/app/new-label?wine_id={dati['w']}")
    page.locator("details.newWineStudioDetails > summary").click()
    page.locator("input[name=studio_work_mode][value=invite]").check()
    page.get_by_label("Email Studio Grafico").fill(studio["email"])
    page.get_by_role("button", name="Crea etichetta", exact=True).click()
    page.wait_for_url(re.compile(r"/app/label/\d+$"))
    page.goto("/app/invitations")
    riga = page.locator("article.card", has_text=studio["email"])
    riga.wait_for()
    with nav.controllo("/app/invitations", "Reinvia l'invito dell'amministratore", "l'invito promesso dalla pagina si puo' consegnare"):
        expect(riga.get_by_role("button", name="Reinvia", exact=True)).to_be_visible(timeout=2_000)


@pytest.mark.parametrize("chi", ["admin"])
@difetto("wine_master_ui.py: il nuovo vino propone la prima cantina dell'elenco, non quella scelta dall'amministratore")
def prova_g5_difetto_admin_cantina_del_nuovo_vino(nav, db, cantina, chi):  # noqa: F811
    page, altra = nav.page, crea_account(db, "winery")
    db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,'0 Prima in elenco',1)", (altra["id"],))
    entra(nav, cantina)
    page.goto("/app/dashboard")
    collegamento_a(page, "Nuova etichetta", "/app/new-wine-master").click()
    page.wait_for_url(re.compile("/app/new-wine-master$"))
    with nav.controllo("/app/new-wine-master", "Cantina proposta", "è quella su cui l'amministratore sta lavorando"):
        expect(page.get_by_label("Cantina", exact=True)).to_have_value(str(cantina["cantina_id"]), timeout=2_000)
