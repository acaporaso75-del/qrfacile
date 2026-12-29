"""Area collaboratore: accesso, menu, invito, cruscotto, e tutto cio' che gli deve essere negato."""
from __future__ import annotations

import re

import pytest
from aiuti_collaboratore import (  # noqa: F401 - fixture comprese
    RUOLO, VINO_ALTRUI, affida, altra_cantina, aperta, collaboratore, collega_persona, comando_logout, crea_lotto, incarico, negata,
    nuovo_collaboratore, rifiutata, scade, sessioni,
)
from aiuti_etichette import (  # noqa: F401 - prepara e' una fixture condivisa
    AREA_STUDIO, CREDITI, CRUSCOTTO, MENU, NUOVO_LINK, NUOVO_LOTTO, RICERCA, SCHEDA, Errori, arrivo, collegamento_a, crea_etichetta,
    crea_vino, entra, prepara, testo_pagina,
)
from ambiente import BASE, VINO
from biglietti_comuni import doppio_invio
from passi_admin_studio import COMMISSIONI
from playwright.sync_api import expect
from prova_etichette import tabella_storico  # noqa: F401 - fixture automatica
from prova_ruoli import link_invito
from strumenti import vino

pytestmark = pytest.mark.area("collaboratore")
CENTRO = "Inviti inviati e ricevuti"


# ------------------------------------------------------------------ senza cantina


def prova_senza_cantine(nav, collaboratore):  # noqa: F811
    page = nav.page
    entra(nav, collaboratore)
    with Errori() as errori:
        for elemento, href, testo in (
            ("Vai ad Area Studio", "/studio", AREA_STUDIO), ("Area Studio", "/studio", AREA_STUDIO),
            ("Crediti e piani", "/app/billing", CREDITI), ("Impostazioni Studio", "/studio/settings", "Profilo Studio"),
            ("Torna al menu", "/app/start", MENU),
        ):
            with errori.voce(elemento), nav.controllo("/app/dashboard", elemento, f"senza cantine: si apre {href} con «{testo}»", RUOLO):
                page.goto("/app/dashboard")
                collegamento_a(page, elemento, href).click()
                expect(page).to_have_url(arrivo(href))
                expect(testo_pagina(page)).to_contain_text(testo, use_inner_text=True, ignore_case=True)
        for indirizzo in ("/app/new-wine", "/app/new-label", "/app/new-wine-master", "/app/labels/search"):
            with errori.voce(indirizzo), nav.controllo(indirizzo, "pagina senza cantine", "spiega che manca la cantina e non offre moduli", RUOLO):
                aperta(page.goto(indirizzo))
                expect(page.get_by_text("Nessuna cantina disponibile")).to_be_visible()
                expect(page.locator("main select, main input:not([type=hidden])")).to_have_count(0)


# ------------------------------------------------------------------ menu e moduli


CHIEDI = "chiedi alla cantina il permesso di creare"  # questo collaboratore non puo' creare
BARRA = {
    "/app/start": MENU, "/app/dashboard": CRUSCOTTO, "/app/new-wine-master": CHIEDI, "/app/new-wine": NUOVO_LOTTO,
    "/app/new-external": NUOVO_LINK, "/app/billing": CREDITI, "/studio": AREA_STUDIO, "/studio/settings": "Profilo Studio",
    "/studio/commissions": "Riepilogo Commissioni",
}


def prova_menu_laterale(nav, db, incarico, collaboratore):  # noqa: F811
    page = nav.page
    db.execute(COMMISSIONI)
    incarico("bozza")
    entra(nav, collaboratore)
    page.goto("/app/start")
    senza = {v.get_attribute("href") for v in page.locator(".sidebar .navItem").all()}
    assert senza == set(BARRA) - {"/app/new-wine-master", "/app/new-wine"}, "chi non può creare non vede le voci per creare"
    db.execute("UPDATE studio_clients SET can_create=TRUE WHERE studio_user_id=%s", (collaboratore["id"],))
    page.goto("/app/start")
    voci = {v.get_attribute("href"): " ".join(v.inner_text().split()) for v in page.locator(".sidebar .navItem").all()}
    assert set(voci) == set(BARRA), f"menu diverso: {set(voci) ^ set(BARRA)}"
    with Errori() as errori:
        for href, elemento in voci.items():
            with errori.voce(elemento), nav.controllo("/app/start", elemento, f"si apre {href} con «{BARRA[href]}»", RUOLO, destinazione=href):
                page.goto("/app/start")
                page.locator(f'.sidebar .navItem[href="{href}"]').click()
                expect(page).to_have_url(BASE + href)
                expect(testo_pagina(page)).to_contain_text(BARRA[href], use_inner_text=True, ignore_case=True)


@pytest.mark.parametrize("modulo, href, testo", [
    ("dashboard", "/app/dashboard", CRUSCOTTO), ("qr_link", "/app/new-external", NUOVO_LINK),
    ("studio_area", "/studio", AREA_STUDIO), ("studio_comm", "/studio/commissions", "Riepilogo Commissioni"),
])
def prova_scelta_del_modulo(nav, db, incarico, collaboratore, modulo, href, testo):  # noqa: F811
    page = nav.page
    db.execute(COMMISSIONI)
    incarico("bozza")
    entra(nav, collaboratore)
    page.goto("/app/start")
    riquadro = page.locator(f"button[name=mode][value={modulo}]")
    elemento = " ".join(riquadro.inner_text().split())
    with nav.controllo("/app/start", elemento, f"si apre {href}", RUOLO):
        riquadro.click()
        expect(page).to_have_url(BASE + href)
        expect(testo_pagina(page)).to_contain_text(testo, use_inner_text=True, ignore_case=True)
    with nav.controllo("/app/start", "Indietro del browser", "si torna al Centro Moduli", RUOLO):
        page.go_back()
        expect(page.get_by_role("heading", name=MENU, exact=True)).to_be_visible()


def prova_menu_senza_strumenti_altrui(nav, collaboratore):  # noqa: F811
    page = nav.page
    entra(nav, collaboratore)
    page.goto("/app/start")
    with nav.controllo("/app/start", "Crediti", "si apre la pagina dei crediti", RUOLO):
        collegamento_a(page, "Crediti", "/app/billing").click()
        expect(page).to_have_url(arrivo("/app/billing"))
        expect(testo_pagina(page)).to_contain_text(CREDITI, use_inner_text=True, ignore_case=True)
    with nav.controllo("/app/start", "strumenti di cantina e amministrazione", "non compaiono nel menu del collaboratore", RUOLO):
        page.goto("/app/start")
        expect(page.locator('a[href="/app/winery/settings"], a[href="/app/winery/logo"], a[href^="/admin"]')).to_have_count(0)
        expect(page.locator("button[value=admin_stats], button[value=admin_payouts]")).to_have_count(0)


@pytest.mark.parametrize("elemento, href, testo", [
    ("Menu", "/app/start", MENU), ("Dashboard", "/app/dashboard", CRUSCOTTO), ("Prezzi pubblici", "/pricing", "QR"),
])
def prova_link_dei_crediti(nav, incarico, collaboratore, elemento, href, testo):  # noqa: F811
    page = nav.page
    incarico("bozza")
    entra(nav, collaboratore)
    page.goto("/app/billing")
    with nav.controllo("/app/billing", elemento, f"si apre {href}", RUOLO):
        collegamento_a(page, elemento, href).click()
        expect(page).to_have_url(arrivo(href))
        expect(testo_pagina(page)).to_contain_text(testo, use_inner_text=True, ignore_case=True)


S, L = "/app/wine/{w}", "/app/label/{l}"


@pytest.mark.parametrize("pagina, partenza", [
    ("/app/start", "/app/start"), ("/app/dashboard", "/app/dashboard"), ("/app/billing", "/app/billing"),
    ("/app/new-wine-master", "/app/new-wine-master"), ("/app/new-wine", "/app/new-wine"), ("/app/new-label", "/app/new-label"),
    ("/app/labels/search", "/app/labels/search"), ("/app/wine/…", S), ("/app/wine/…/compliance", S + "/compliance"),
    ("/app/wine/…/images", S + "/images"), ("/app/wine/…/export", S + "/export"), ("/app/label/…", L), ("/app/label/…/acl", L + "/acl"),
    ("/app/label/…/compliance", L + "/compliance"), ("/app/label/…/history", L + "/history"), ("/app/label/…/image", L + "/image"),
], ids=lambda v: v.strip("/").replace("/", "-").replace("…", "n") if "{" not in v else "x")
def prova_uscita(nav, db, incarico, collaboratore, pagina, partenza):  # noqa: F811
    page, dati = nav.page, incarico("bozza")
    entra(nav, collaboratore)
    page.goto(partenza.format(**dati))
    with nav.controllo(pagina, "Logout", "sessione chiusa: né Indietro né l'indirizzo riaprono la pagina", RUOLO):
        comando_logout(page, "main" if page.locator("main").count() else "body").click()
        expect(page).to_have_url(re.compile("/login"))
        assert sessioni(db, collaboratore) == 0
        page.go_back()
        expect(page).to_have_url(re.compile("/login"))
        page.goto(partenza.format(**dati))
        expect(page).to_have_url(re.compile("/login"))


# ------------------------------------------------------------------ invito


def invita(nav, cantina, email, permessi="graphic"):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/invitations")
    page.get_by_label("Email del destinatario").fill(email)
    page.get_by_label("Tipo di invito").select_option("collaborator")
    page.get_by_label("Permessi", exact=True).select_option(permessi)
    page.get_by_role("button", name="Crea invito").click()
    expect(page.locator("main .h1")).to_have_text("Invito creato")
    return link_invito(page.get_by_label("Link di invito").input_value(), "collaborator")


def stato_invito(db, email):
    return db.execute("SELECT status FROM invites WHERE invitee_email=%s ORDER BY id DESC LIMIT 1", (email,)).fetchone()["status"]


def prova_invito_da_collaboratore(nav, db, posta, cantina, collaboratore):  # noqa: F811
    estraneo = nuovo_collaboratore(db)
    with nav.controllo("/app/invitations", "Crea invito", "«Collaboratore interno»: invito salvato ed email con lo stesso collegamento"):
        link = invita(nav, cantina, collaboratore["email"])
        assert link in posta.attendi(collaboratore["email"])[0].get_content()
        riga = db.execute("SELECT invite_type, target_role, status FROM invites WHERE invitee_email=%s", (collaboratore["email"],)).fetchone()
        assert tuple(riga.values()) == ("collaborator", "collaborator", "pending")
    with nav.controllo("/app/invite/…/accept/…", "invito di un altro", "un altro collaboratore non può accettarlo", RUOLO):
        fuori = nav.altro_accesso(estraneo)
        fuori.goto(link)
        expect(fuori.get_by_text("Questo invito è destinato a un altro indirizzo email.")).to_be_visible()
        expect(fuori.get_by_role("button", name="Accetta invito")).to_have_count(0)
    ospite = nav.nuovo_contesto().new_page()
    with nav.controllo("/app/invite/…/accept/…", "Accedi per accettare", "si accede e si torna all'invito", RUOLO):
        ospite.goto(link)
        expect(ospite.get_by_text(cantina["nome"])).to_be_visible()
        ospite.get_by_role("link", name="Accedi per accettare", exact=True).click()
        ospite.get_by_label("Email", exact=True).fill(collaboratore["email"])
        ospite.get_by_label("Password", exact=True).fill(collaboratore["parola"])
        ospite.get_by_role("button", name="Entra", exact=True).click()
        expect(ospite).to_have_url(re.compile("/app/invite/resume"))
        expect(ospite.get_by_role("button", name="Accetta invito")).to_be_visible()
    with nav.controllo("/app/invitations", "Apri", "dal Centro inviti si riapre l'invito in attesa", RUOLO):
        ospite.goto("/app/invitations")
        expect(testo_pagina(ospite)).to_contain_text(CENTRO)
        ospite.get_by_role("link", name="Apri", exact=True).click()
        expect(ospite).to_have_url(re.compile("/app/invite/resume$"))
        expect(ospite.get_by_text(cantina["nome"])).to_be_visible()
    with nav.controllo("/app/invite/resume", "Rifiuta", "invito rifiutato: nessun accesso e collegamento non più utile", RUOLO):
        ospite.get_by_role("button", name="Rifiuta", exact=True).click()
        expect(ospite.get_by_text("Invito rifiutato")).to_be_visible()
        assert stato_invito(db, collaboratore["email"]) == "rejected"
        assert db.execute("SELECT count(*) AS n FROM invitation_grants WHERE user_id=%s", (collaboratore["id"],)).fetchone()["n"] == 0
        ospite.goto(link)
        expect(ospite.get_by_role("button", name="Accetta invito")).to_have_count(0)


def diritti(db, cantina, persona):
    riga = db.execute("SELECT can_view, can_edit, can_create FROM studio_clients WHERE winery_id=%s AND studio_user_id=%s",
                      (cantina["cantina_id"], persona["id"])).fetchone()
    return tuple(riga.values()) if riga else None


@pytest.mark.parametrize("permessi, attesi, scritta", [
    ("view", (True, False, False), "Può vedere"), ("graphic", (True, True, False), "Può vedere e modificare"),
    ("full", (True, True, True), "Può vedere, modificare e creare"),
], ids=["vista", "modifica", "completo"])
def prova_invito_accettato_e_revocato(nav, db, cantina, altra_cantina, collaboratore, permessi, attesi, scritta):  # noqa: F811
    page = nav.page
    link = invita(nav, cantina, collaboratore["email"], permessi)
    interno = nav.altro_accesso(collaboratore)
    interno.goto(link)
    with nav.controllo("/app/invite/…/accept/…", "Accetta invito", f"doppio clic con la rete lenta: collegato una volta sola, «{scritta}»", RUOLO,
                       destinazione="/app/invite/decide"):
        doppio_invio(interno, interno.get_by_role("button", name="Accetta invito", exact=True), "/app/invite/decide")
        expect(interno.get_by_text("Invito accettato correttamente")).to_be_visible()
        assert stato_invito(db, collaboratore["email"]) == "accepted" and diritti(db, cantina, collaboratore) == attesi
    with nav.controllo("/studio", "cantina dell'invito", "la cantina c'è, con i soli permessi dell'invito; le altre no", RUOLO):
        interno.goto("/studio")
        expect(testo_pagina(interno)).to_contain_text(cantina["nome"])
        expect(interno.get_by_text(scritta, exact=True)).to_be_visible()
        expect(testo_pagina(interno)).not_to_contain_text(altra_cantina["nome"])
    if not attesi[2]:
        nav.ammetti("403")
    with nav.controllo("/app/new-wine-master", "Crea etichetta", "creata" if attesi[2] else "senza il permesso di creare: rifiutata e niente salvato", RUOLO):
        interno.goto("/app/new-wine-master")
        if attesi[2]:
            interno.get_by_label("Cantina", exact=True).select_option(str(cantina["cantina_id"]))
            interno.get_by_label("Nome etichetta/prodotto", exact=True).fill("Fiano di Prova")
            interno.get_by_role("button", name="Crea etichetta", exact=True).click()
            expect(interno).not_to_have_url(re.compile("/app/new-wine-master"))
        else:
            # Niente modulo, e il server rifiuta comunque un invio completo.
            expect(interno.get_by_text(CHIEDI)).to_be_visible()
            expect(interno.get_by_role("button", name="Crea etichetta", exact=True)).to_have_count(0)
            rifiutata(interno, "/app/new-wine-master", {"winery_id": str(cantina["cantina_id"]), "name": "Fiano di Prova"})
        creati = db.execute("SELECT count(*) AS n FROM wines_master WHERE winery_id=%s", (cantina["cantina_id"],)).fetchone()["n"]
        assert creati == int(attesi[2])
    page.goto("/app/invitations")
    with nav.controllo("/app/invitations", "Revoca accesso", "il collaboratore perde la cantina, anche con la sessione aperta"):
        page.get_by_role("button", name="Revoca accesso", exact=True).click()
        expect(page.get_by_text("Accesso revocato").first).to_be_visible()
        expect(page.get_by_role("button", name="Revoca accesso")).to_have_count(0)
        assert diritti(db, cantina, collaboratore) is None
        interno.goto("/studio")
        expect(interno.get_by_text("Nessuna cantina collegata.")).to_be_visible()


def prova_revoca_lascia_i_diritti_dati_a_mano(nav, db, cantina, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("bozza", modifica=False)
    link = invita(nav, cantina, collaboratore["email"], "full")
    interno = nav.altro_accesso(collaboratore)
    interno.goto(link)
    interno.get_by_role("button", name="Accetta invito", exact=True).click()
    expect(interno.get_by_text("Invito accettato correttamente")).to_be_visible()
    assert diritti(db, cantina, collaboratore) == (True, True, True)
    page.goto("/app/invitations")
    with nav.controllo("/app/invitations", "Revoca accesso", "tolto solo ciò che dava l'invito: resta la vista data a mano, e la pagina lo dice"):
        page.get_by_role("button", name="Revoca accesso", exact=True).click()
        expect(testo_pagina(page)).to_contain_text("una tua assegnazione lo concede ancora")
        assert diritti(db, cantina, collaboratore) == (True, False, False)
    with nav.controllo("/app/wine/…", "vino affidato a mano", "si apre ancora", RUOLO):
        aperta(interno.goto(f"/app/wine/{dati['w']}"))


# ------------------------------------------------------------------ ricerca nel cruscotto e nelle etichette


def prova_ricerca_nel_cruscotto(nav, db, cantina, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("completo")
    nascosto = crea_lotto(db, cantina, "Aglianico Non Affidato", "N1")
    crea_etichetta(db, cantina, nascosto)
    entra(nav, collaboratore)
    page.goto("/app/dashboard")
    for cercato, trovati in (("falanghina", 1), ("L01", 1), ("Aglianico", 0), ("nome che non esiste", 0), ("", 1)):
        with nav.controllo("/app/dashboard", "Cerca", f"«{cercato or 'tutto'}»: vini affidati trovati {trovati}", RUOLO):
            page.get_by_label("Cerca per nome del vino, lotto o codice pagina").fill(cercato)
            page.get_by_role("button", name="Cerca", exact=True).click()
            expect(page).to_have_url(re.compile(r"/app/dashboard\?q="))
            expect(page.locator("article.dashboardWineCard")).to_have_count(trovati)
            expect(page.locator(f"#wine-{nascosto}")).to_have_count(0)
    with nav.controllo("/app/dashboard", "scheda del vino", "un clic sul nome apre la scheda di quel vino", RUOLO):
        page.locator(f"#wine-{dati['w']} h2").click()
        expect(page).to_have_url(re.compile(f"/app/wine/{dati['w']}$"))
        expect(testo_pagina(page)).to_contain_text(SCHEDA)


def prova_ricerca_etichette(nav, db, cantina, altra_cantina, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("bozza")
    collega_persona(db, altra_cantina, collaboratore)
    seconda = crea_lotto(db, altra_cantina, "Fiano Affidato", "F1")
    affida(db, crea_etichetta(db, altra_cantina, seconda), collaboratore)
    entra(nav, collaboratore)
    page.goto("/app/labels/search")
    aperte = page.get_by_role("link", name="Apri etichetta", exact=True)

    def cerca(testo="", cantina_scelta="0", stato="all"):
        page.get_by_label("Cerca", exact=True).fill(testo)
        page.get_by_label("Cantina", exact=True).select_option(cantina_scelta)
        page.get_by_label("Stato", exact=True).select_option(stato)
        page.get_by_role("button", name="Cerca", exact=True).click()
        expect(page).to_have_url(re.compile(r"/app/labels/search\?q="))

    for caso, scelta, attese in (
        ("tutte le cantine", {}, 2), ("una sola cantina", {"cantina_scelta": str(altra_cantina["cantina_id"])}, 1),
        ("per nome", {"testo": "falanghina"}, 1), ("solo pubblicate", {"stato": "active"}, 0), ("solo bozze", {"stato": "draft"}, 2),
        ("vino non affidato", {"testo": "Greco"}, 0),
    ):
        with nav.controllo("/app/labels/search", "Cerca", f"{caso}: etichette {attese}, mai quelle non affidate", RUOLO):
            cerca(**scelta)
            expect(aperte).to_have_count(attese)
            expect(testo_pagina(page)).not_to_contain_text(VINO_ALTRUI)
            expect(page.get_by_text("Nessun risultato", exact=True)).to_have_count(0 if attese else 1)
    with nav.controllo("/app/labels/search", "filtro «Chi lavora»", "non c'è: direbbe del lavoro di altri", RUOLO):
        expect(page.get_by_label("Chi lavora")).to_have_count(0)
    db.execute("DELETE FROM studio_clients WHERE studio_user_id=%s AND winery_id=%s", (collaboratore["id"], altra_cantina["cantina_id"]))
    nav.ammetti("403")
    negata(page, f"/app/labels/search?winery_id={altra_cantina['cantina_id']}")
    expect(page.get_by_role("heading", name="Cantina non attiva")).to_be_visible()
    with nav.controllo("/app/labels/search", "Apri", "tolta una cantina, si sceglie quella ancora attiva", RUOLO):
        expect(page.get_by_label("Scegli un'altra cantina").locator("option")).to_have_text([cantina["nome"]])
        page.get_by_role("button", name="Apri", exact=True).click()
        expect(page).to_have_url(re.compile(f"winery_id={cantina['cantina_id']}"))
        expect(page.locator(f'main a[href="/app/label/{dati["l"]}"]')).to_be_visible()


# ------------------------------------------------------------------ cio' che va negato


def fotografia(db, dati):
    """Tutto cio' che un estraneo potrebbe cambiare nel vino, nell'etichetta e nella cantina."""
    return db.execute(
        """SELECT q.wine_name, i.status, i.slug, w.name, w.vat, w.logo_path, l.public_enabled, l.title_override, l.label_img_thumb,
                  (SELECT count(*) FROM wine_ingredients x WHERE x.wine_id=q.id) AS ingredienti,
                  (SELECT count(*) FROM wine_allergens x WHERE x.wine_id=q.id) AS allergeni,
                  (SELECT count(*) FROM wine_meta x WHERE x.wine_id=q.id) AS testi,
                  (SELECT count(*) FROM wine_assets x WHERE x.wine_id=q.id) AS foto,
                  (SELECT count(*) FROM wine_labels x WHERE x.winery_id=q.winery_id) AS etichette,
                  (SELECT count(*) FROM qr_wines x WHERE x.winery_id=q.winery_id) AS lotti,
                  (SELECT count(*) FROM wines_master x WHERE x.winery_id=q.winery_id) AS vini,
                  (SELECT count(*) FROM studio_clients x WHERE x.winery_id=q.winery_id) AS collegati,
                  (SELECT count(*) FROM label_collaborators x WHERE x.wine_label_id=l.id AND x.active) AS assegnati
           FROM qr_wines q JOIN qr_items i ON i.id=q.qr_item_id JOIN wineries w ON w.id=q.winery_id JOIN wine_labels l ON l.wine_id=q.id
           WHERE q.id=%s AND l.id=%s""", (dati["w"], dati["l"])).fetchone()


LETTURE = [S, S + "/compliance", S + "/images", S + "/review", S + "/complete", S + "/preview", S + "/export", S + "/export/preview.png",
           S + "/export/file?preset=a4_pdf", S + "/export/zip", S + "/access-center", S + "/compliance-report", S + "/compliance-advisor",
           S + "/compliance-replays", "/preview/{slug}", L, L + "/acl", L + "/compliance", L + "/history", L + "/image",
           "/app/new-label?wine_id={w}", "/app/new-wine?winery_id={cantina_id}", "/app/new-wine-master?winery_id={cantina_id}",
           "/app/labels/search?winery_id={cantina_id}"]


def scritture(dati):
    """(indirizzo, campi, nome del campo della foto) dei pulsanti che cambiano dati."""
    w, e = f"/app/wine/{dati['w']}", f"/app/label/{dati['l']}"
    return [
        (w + "/compliance/add-ingredient", {"name": "Uva"}, ""), (w + "/compliance/add-allergen", {"name": "Latte"}, ""),
        (w + "/compliance/save", {"extra_ingredients": "Intruso"}, ""), (w + "/images/upload", {"kind": "front"}, "image"),
        (w + "/images/delete", {"kind": "front"}, ""), (e + "/image", {}, "image"),
        ("/app/new-label/create", {"wine_id": str(dati["w"])}, ""),
        ("/app/new-wine-master", {"winery_id": str(dati["cantina_id"]), "name": "Vino intruso"}, ""),
        ("/app/new-wine", {"winery_id": str(dati["cantina_id"]), "wine_master_id": "1", "volume_ml": "750"}, ""),
    ]


SOLO_CANTINA = [("/publish", {}), ("/unpublish", {}), ("/request-publish-override", {"reason": "prova"}), ("/management/set", {"management_value": "self"})]


def prova_dati_di_un_altra_cantina(nav, db, altra_cantina, incarico, collaboratore):  # noqa: F811
    page = nav.page
    incarico("bozza", crea=True)
    entra(nav, collaboratore)
    nav.ammetti("403")
    prima = fotografia(db, altra_cantina)
    with nav.controllo("/app/wine/…", "pagine di un'altra cantina", "tutte rifiutate senza mostrare nulla", RUOLO), Errori() as errori:
        for indirizzo in LETTURE:
            with errori.voce(indirizzo):
                negata(page, indirizzo.format(**altra_cantina))
    with nav.controllo("/app/dashboard", "elenchi", "il vino dell'altra cantina non compare in nessun elenco", RUOLO), Errori() as errori:
        for indirizzo in ("/app/dashboard", "/app/labels/search", "/app/new-label", "/app/new-wine", "/app/new-wine-master", "/studio"):
            with errori.voce(indirizzo):
                aperta(page.goto(indirizzo))
                expect(testo_pagina(page)).not_to_contain_text(VINO_ALTRUI)
                expect(testo_pagina(page)).not_to_contain_text(altra_cantina["nome"])
    page.goto("/app/dashboard")
    with nav.controllo("/app/wine/…", "invii a un'altra cantina", "tutti rifiutati e nessun dato cambiato", RUOLO), Errori() as errori:
        for indirizzo, campi, foto in scritture(altra_cantina):
            with errori.voce(indirizzo):
                rifiutata(page, indirizzo, campi, foto=foto)
        for azione, campi in SOLO_CANTINA:
            with errori.voce(azione):
                rifiutata(page, f"/app/wine/{altra_cantina['w']}{azione}", campi)
        assert fotografia(db, altra_cantina) == prima


def prova_vino_non_affidato_della_stessa_cantina(nav, db, cantina, incarico, collaboratore):  # noqa: F811
    page = nav.page
    incarico("bozza")
    wine_id = crea_lotto(db, cantina, VINO_ALTRUI, "N1")
    altro = {"w": wine_id, "l": crea_etichetta(db, cantina, wine_id), "slug": vino(db, wine_id)["slug"], "cantina_id": cantina["cantina_id"]}
    entra(nav, collaboratore)
    nav.ammetti("403")
    prima = fotografia(db, altro)
    with nav.controllo("/app/wine/…", "vino non affidato", "collegato alla cantina ma senza incarico: pagine rifiutate", RUOLO), Errori() as errori:
        for indirizzo in LETTURE[:-3]:
            with errori.voce(indirizzo):
                negata(page, indirizzo.format(**altro))
    page.goto("/app/dashboard")
    expect(testo_pagina(page)).not_to_contain_text(VINO_ALTRUI)
    with nav.controllo("/app/wine/…", "invii sul vino non affidato", "rifiutati e nessun dato cambiato", RUOLO), Errori() as errori:
        for indirizzo, campi, foto in scritture(altro):
            with errori.voce(indirizzo):
                rifiutata(page, indirizzo, campi, foto=foto)
        assert fotografia(db, altro) == prima


def prova_pagine_riservate(nav, db, cantina, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("foto")
    dati["cantina_id"] = cantina["cantina_id"]
    entra(nav, collaboratore)
    nav.ammetti("403")
    prima = fotografia(db, dati)
    with nav.controllo("/app/winery/settings", "pagine di cantina e amministrazione", "rifiutate con la spiegazione", RUOLO), Errori() as errori:
        for indirizzo in ("/app/winery/settings", "/app/winery/logo", "/admin", "/admin/credits", "/admin/payouts", "/admin/legacy",
                          "/admin/override-requests", "/admin/invoices", "/admin/modules"):
            with errori.voce(indirizzo):
                assert page.goto(indirizzo).status == 403, indirizzo
                expect(page.get_by_role("heading", name="Accesso non consentito")).to_be_visible()
    page.goto(f"/app/wine/{dati['w']}")
    with nav.controllo("/app/wine/…", "comandi riservati alla cantina", "sul vino affidato: pubblicare, ritirare e assegnare sono rifiutati", RUOLO), Errori() as errori:
        for azione, campi in SOLO_CANTINA:
            with errori.voce(azione):
                rifiutata(page, f"/app/wine/{dati['w']}{azione}", campi)
        for azione, campi in (("assign", {"studio_user_id": str(collaboratore["id"])}), ("clear", {})):
            with errori.voce(azione):
                rifiutata(page, f"/app/label/{dati['l']}/acl/{azione}", campi)
        with errori.voce("invito"):
            page.goto(f"/app/wine/{dati['w']}/compliance")
            gettone = page.locator("input[name=csrf_token]").first.input_value()
            rifiutata(page, "/app/invitations", {"recipient_email": "altro@example.test", "invite_type": "studio", "csrf_token": gettone})
        assert db.execute("SELECT count(*) AS n FROM invites WHERE inviter_user_id=%s", (collaboratore["id"],)).fetchone()["n"] == 0
        assert fotografia(db, dati) == prima


def prova_accesso_tolto_a_pagina_aperta(nav, db, cantina, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("bozza")
    entra(nav, collaboratore)
    page.goto(f"/app/wine/{dati['w']}/compliance")
    nav.ammetti("403")
    db.execute("DELETE FROM studio_clients WHERE studio_user_id=%s", (collaboratore["id"],))
    with nav.controllo("/app/wine/…/compliance", "Aggiungi allergene", "accesso appena tolto: rifiutato e niente salvato", RUOLO):
        page.get_by_role("textbox", name="Aggiungi allergene").fill("Latte")
        page.get_by_role("button", name="Aggiungi allergene").click()
        expect(page.get_by_role("heading", name="Accesso non consentito")).to_be_visible()
        assert db.execute("SELECT count(*) AS n FROM wine_allergens WHERE wine_id=%s", (dati["w"],)).fetchone()["n"] == 0
    with nav.controllo("/app/dashboard", "vino di prima", "non si vede e non si apre più, con la sessione ancora aperta", RUOLO):
        for indirizzo in (S, S + "/compliance", S + "/images", S + "/export", L, "/preview/{slug}"):
            assert page.goto(indirizzo.format(**dati)).status == 403, indirizzo
        page.goto("/app/dashboard")
        expect(page.get_by_text("Inizia collegando una cantina")).to_be_visible()
        expect(testo_pagina(page)).not_to_contain_text(VINO)


def prova_file_privati(nav, db, app, altra_cantina, incarico, collaboratore):  # noqa: F811
    from aiuti_etichette import foto

    page, dati = nav.page, incarico("foto")
    foto(app, db, altra_cantina["w"])
    entra(nav, collaboratore)
    page.goto("/app/start")
    with nav.controllo("/uploads/…", "foto", "si vede quella del vino affidato, non quella dell'altra cantina", RUOLO):
        for nome in ("original.png", "optimized.jpg", "thumb.webp"):
            assert page.request.get(f"/uploads/wine_assets/{dati['w']}/front/{nome}").status == 200, nome
            assert page.request.get(f"/uploads/wine_assets/{altra_cantina['w']}/front/{nome}").status == 403, nome
        scade(db, collaboratore)
        assert page.request.get(f"/uploads/wine_assets/{dati['w']}/front/thumb.webp").status == 403
