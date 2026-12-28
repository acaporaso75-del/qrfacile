"""Area vino: ogni link del percorso, dal menu al vino pubblicato, apre la pagina che promette."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import (  # noqa: F401 - prepara e amministratore sono fixture condivise
    ANTEPRIMA, CONTROLLO, CREDITI, CRUSCOTTO, DATI, EXPORT, FINE, FOTO, MENU, NUOVA_ETICHETTA, NUOVO_LINK, NUOVO_LOTTO,
    NUOVO_VINO, PIANO, PRIMO_VINO, REPORT, RICERCA, SCHEDA, STORICO_VERIFICHE, Errori, amministratore, arrivo, assegna,
    collega, collegamento_a, crea_etichetta, entra, prepara, segui, testo_pagina,
)
from ambiente import BASE, VINO
from playwright.sync_api import expect

pytestmark = pytest.mark.area("vino_collegamenti")
S = "/app/wine/{w}"

# caso: (stato di partenza, indirizzo, pagina nel registro, [(testo del link, destinazione, testo atteso, arrivo se diverso)])
CASI = {
    "cruscotto-vuoto": ("vuoto", "/app/dashboard", "/app/dashboard", [
        ("Dai un nome al tuo vino", "/app/new-wine-master", NUOVO_VINO, ""),
        ("Continua: Dai un nome al tuo vino", "/app/new-wine-master", NUOVO_VINO, ""),
    ]),
    "cruscotto-senza-risultati": ("vuoto", "/app/dashboard?q=inesistente", "/app/dashboard", [
        ("Crea nuova etichetta", "/app/new-wine-master", NUOVO_VINO, ""),
        ("Azzera ricerca", "/app/dashboard", PRIMO_VINO, ""),
    ]),
    "cruscotto-guidato": ("bozza", "/app/dashboard", "/app/dashboard", [
        ("Ingredienti e allergeni", S + "/compliance#ingredienti", DATI, ""),
        ("Continua: Ingredienti e allergeni", S + "/compliance#ingredienti", DATI, ""),
        ("Vedi la dashboard completa", "/app/dashboard?view=full", CRUSCOTTO, ""),
    ]),
    "cruscotto-intero": ("bozza", "/app/dashboard?view=full", "/app/dashboard", [
        ("Completa i dati obbligatori", S + "/compliance", DATI, ""),
        ("Immagini", S + "?tab=images", FOTO, S + "/images"),
        ("Preview tecnica", "/preview/{slug}", ANTEPRIMA, ""),
        ("Dati obbligatori", S + "/compliance", DATI, ""),
        ("Esportazione QR", S + "?tab=export", EXPORT, S + "/export"),
        ("Pubblicazione e QR", S, SCHEDA, ""),
        ("Nuova etichetta", "/app/new-wine-master", NUOVO_VINO, ""),
        ("Nuovo lotto", "/app/new-wine", NUOVO_LOTTO, ""),
        ("QR Link", "/app/new-external", NUOVO_LINK, ""),
        ("Crediti", "/app/billing", CREDITI, ""),
        ("Menu", "/app/start", MENU, ""),
        ("Ricerca avanzata", "/app/labels/search", RICERCA, ""),
        ("Azzera", "/app/dashboard", PRIMO_VINO, ""),
    ]),
    "cruscotto-senza-foto": ("completo", "/app/dashboard?view=full", "/app/dashboard", [
        ("Carica la foto dell’etichetta", S + "/images", FOTO, ""),
    ]),
    "cruscotto-da-pubblicare": ("foto", "/app/dashboard?view=full", "/app/dashboard", [
        ("Pubblica pagina ufficiale", S + "/review", "puoi pubblicare", ""),
    ]),
    "cruscotto-pubblicato": ("pubblicato", "/app/dashboard", "/app/dashboard", [
        ("Apri pagina pubblica", "/e/{slug}", VINO, ""),
        ("Tutto pronto", "/app/new-wine", NUOVO_LOTTO, ""),
    ]),
    "nuova-etichetta": ("bozza", "/app/new-label", "/app/new-label", [
        ("Menu", "/app/start", MENU, ""),
        ("Dashboard", "/app/dashboard", PRIMO_VINO, ""),
        ("Ricerca avanzata", "/app/labels/search", RICERCA, ""),
        ("Vai alla ricerca", "/app/labels/search", RICERCA, ""),
    ]),
    "nuovo-lotto": ("bozza", "/app/new-wine", "/app/new-wine", [
        ("Menu", "/app/start", MENU, ""),
        ("Dashboard", "/app/dashboard", PRIMO_VINO, ""),
        ("Nuovo vino", "/app/new-wine-master", NUOVO_VINO, ""),
        ("Acquisti", "/app/billing", CREDITI, ""),
        ("Aggiungilo qui", "/app/new-wine-master", NUOVO_VINO, ""),
        ("Torna alla dashboard", "/app/dashboard", PRIMO_VINO, ""),
    ]),
    "nuovo-lotto-senza-vini": ("vuoto", "/app/new-wine", "/app/new-wine", [
        ("Crea il vino", "/app/new-wine-master", NUOVO_VINO, ""),
    ]),
    "nuovo-vino": ("bozza", "/app/new-wine-master", "/app/new-wine-master", [
        ("Menu", "/app/start", MENU, ""),
        ("Dashboard", "/app/dashboard", PRIMO_VINO, ""),
        ("Crea subito un lotto", "/app/new-wine", NUOVO_LOTTO, ""),
    ]),
    "menu": ("vuoto", "/app/start", "/app/start", [("Crediti", "/app/billing", CREDITI, "")]),
    "scheda-bozza": ("bozza", S, "/app/wine/…", [
        ("Piano di correzione", S + "/compliance-advisor", PIANO, ""),
        ("Storico verifiche", S + "/compliance-replays", STORICO_VERIFICHE, ""),
        ("Report di conformità", S + "/compliance-report", REPORT, ""),
        ("Gestisci", S + "/images", FOTO, ""),
        ("Menu", "/app/start", MENU, ""),
        ("Dashboard", "/app/dashboard", PRIMO_VINO, ""),
        ("Ricerca avanzata", "/app/labels/search", RICERCA, ""),
        ("Continua compilazione", S + "/compliance#ingredienti", DATI, ""),
        ("Apri anteprima", "/preview/{slug}", ANTEPRIMA, ""),
        ("Scarica QR", S + "/export", EXPORT, ""),
        ("+ Etichetta", "/app/new-label?wine_id={w}", NUOVA_ETICHETTA, ""),
        ("Apri", "/app/label/{l}", "Etichetta #{l}", ""),
    ]),
    "scheda-pubblicata": ("pubblicato", S, "/app/wine/…", [
        ("Scarica QR", S + "/export", EXPORT, ""),
        ("Apri pagina pubblica", BASE + "/e/{slug}", VINO, ""),
        ("Apri pubblica", "/e/{slug}", VINO, ""),
    ]),
    "dati": ("bozza", S + "/compliance", "/app/wine/…/compliance", [
        ("Scheda vino", S, SCHEDA, ""),
        ("Dashboard", "/app/dashboard", PRIMO_VINO, ""),
        ("Indietro", S + "/images", FOTO, ""),
    ]),
    "foto": ("bozza", S + "/images", "/app/wine/…/images", [
        ("Scheda vino", S, SCHEDA, ""),
        ("Dashboard", "/app/dashboard", PRIMO_VINO, ""),
        ("Immagini", S + "/images", FOTO, ""),
        ("Dati obbligatori", S + "/compliance", DATI, ""),
        ("Scarica il QR", S + "/export", EXPORT, ""),
        ("1 Immagini Carica fronte e retro", S + "/images", FOTO, ""),
        ("2 Dati obbligatori Compila dati obbligatori", S + "/compliance", DATI, ""),
        ("3 Scarica il QR File pronti per la stampa", S + "/export", EXPORT, ""),
        ("Indietro", S, SCHEDA, ""),
    ]),
    "piano": ("bozza", S + "/compliance-advisor", "/app/wine/…/compliance-advisor", [
        ("Report di conformità", S + "/compliance-report", REPORT, ""),
        ("Storico verifiche", S + "/compliance-replays", STORICO_VERIFICHE, ""),
    ]),
    "controllo-bozza": ("bozza", S + "/review", "/app/wine/…/review", [
        ("Ingredienti", S + "/compliance#ingredienti", DATI, ""),
        ("Allergeni", S + "/compliance#ingredienti", DATI, ""),
        ("Energia kJ", S + "/compliance#nutrizione", "Valori riferiti a 100 ml", ""),
        ("Imballaggi", S + "/compliance#riciclabilita", "Parti dell’imballaggio", ""),
        ("Completa i dati", S + "/compliance#ingredienti", DATI, ""),
        ("Torna a correggere", S + "/compliance", DATI, ""),
        ("Anteprima", S + "/preview", ANTEPRIMA, ""),
        ("Apri anteprima in nuova scheda", S + "/preview", ANTEPRIMA, ""),
    ]),
    "controllo-pubblicato": ("pubblicato", S + "/review", "/app/wine/…/review", [
        ("Continua", S + "/complete", FINE, ""),
    ]),
    "fine-bozza": ("bozza", S + "/complete", "/app/wine/…/complete", [
        ("Vai al controllo finale", S + "/review", CONTROLLO, ""),
    ]),
    "fine-pubblicato": ("pubblicato", S + "/complete", "/app/wine/…/complete", [
        ("Invialo per email", S + "/export", EXPORT, ""),
        ("Apri anteprima", "/preview/{slug}", ANTEPRIMA, ""),
        ("Torna alla scheda del vino", S, SCHEDA, ""),
    ]),
}


@pytest.mark.parametrize("caso", list(CASI))
def prova_link_della_cantina(nav, cantina, prepara, caso):  # noqa: F811
    stato, partenza, pagina, voci = CASI[caso]
    dati, page = prepara(stato), nav.page
    entra(nav, cantina)
    with Errori() as errori:
        for elemento, href, testo, verso in voci:
            href, testo, verso = (x.format(**dati) for x in (href, testo, verso))
            with errori.voce(elemento), nav.controllo(pagina, elemento, f"si apre {verso or href} con «{testo}»"):
                page.goto(partenza.format(**dati))
                scheda = segui(page, collegamento_a(page, elemento, href))
                expect(scheda).to_have_url(arrivo(href, verso))
                expect(testo_pagina(scheda)).to_contain_text(testo, use_inner_text=True, ignore_case=True)
                if scheda is not page:
                    scheda.close()


def prova_uscita_da_ogni_pagina(nav, db, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    with Errori() as errori:
        for pagina, partenza, elemento in (
            ("/app/dashboard", "/app/dashboard", "Esci"), ("/app/dashboard", "/app/dashboard?view=full", "Logout"),
            ("/app/new-label", "/app/new-label", "Logout"), ("/app/new-wine", "/app/new-wine", "Logout"),
            ("/app/new-wine-master", "/app/new-wine-master", "Logout"), ("/app/start", "/app/start", "Logout"),
            ("/app/wine/…", S, "Logout"), ("/app/wine/…/compliance", S + "/compliance", "Logout"),
            ("/app/wine/…/images", S + "/images", "Logout"),
        ):
            with errori.voce(f"{elemento} su {partenza}"), nav.controllo(pagina, elemento, "sessione chiusa: la pagina torna a chiedere l'accesso"):
                entra(nav, cantina)
                page.goto(partenza.format(**dati))
                collegamento_a(page, elemento, "/logout").click()
                expect(page).to_have_url(re.compile("/login$"))
                assert db.execute("SELECT count(*) AS n FROM sessions WHERE user_id=%s", (cantina["id"],)).fetchone()["n"] == 0
                page.goto(partenza.format(**dati))
                expect(page).to_have_url(re.compile("/login"))


def prova_cruscotto_dello_studio_senza_cantine(nav, nuovo_studio):
    page = nav.page
    entra(nav, nuovo_studio())
    with Errori() as errori:
        for elemento, href, testo in (
            ("Vai ad Area Studio", "/studio", "Gestisci cantine, inviti e workspace"), ("Area Studio", "/studio", "Gestisci cantine, inviti e workspace"),
            ("Crediti e piani", "/app/billing", CREDITI), ("Impostazioni Studio", "/studio/settings", "Profilo Studio"),
            ("Torna al menu", "/app/start", MENU),
        ):
            with errori.voce(elemento), nav.controllo("/app/dashboard", elemento, f"si apre {href} con «{testo}»", "studio"):
                page.goto("/app/dashboard")
                collegamento_a(page, elemento, href).click()
                expect(page).to_have_url(arrivo(href))
                expect(testo_pagina(page)).to_contain_text(testo, use_inner_text=True, ignore_case=True)


def prova_cruscotto_admin_senza_cantina_scelta(nav, amministratore):  # noqa: F811
    page = nav.page
    entra(nav, amministratore)
    with Errori() as errori:
        for elemento in ("Admin", "Vai su Admin"):
            with errori.voce(elemento), nav.controllo("/app/dashboard", elemento, "si apre la pagina dove scegliere la cantina", "admin"):
                page.goto("/app/dashboard")
                collegamento_a(page, elemento, "/admin").click()
                expect(page).to_have_url(re.compile("/admin$"))
                expect(page.get_by_role("heading", name="Admin Console")).to_be_visible()


@pytest.mark.parametrize("export", [False, True], ids=["senza-export", "con-export"])
def prova_lo_studio_non_vede_pubblica(nav, db, app, cantina, nuovo_studio, prepara, export):  # noqa: F811
    dati, studio, page = prepara("foto"), nuovo_studio(), nav.page
    collega(db, cantina, studio)
    assegna(db, dati["l"], studio, export=export)
    entra(nav, studio)
    with nav.controllo("/app/dashboard", "Controllo finale", "lo studio va al controllo: nessun pulsante promette di pubblicare", "studio"):
        page.goto("/app/dashboard")
        expect(page.get_by_text("Pubblica pagina ufficiale")).to_have_count(0)
        collegamento_a(page, "Controllo finale", f"/app/wine/{dati['w']}/review").click()
        expect(page.get_by_text("Solo la cantina proprietaria può pubblicare.").first).to_be_visible()
    with nav.controllo("/app/wine/…", "Vai al controllo finale", "anche dalla scheda del vino", "studio"):
        page.goto(f"/app/wine/{dati['w']}")
        collegamento_a(page, "Vai al controllo finale", f"/app/wine/{dati['w']}/review").click()
        expect(page).to_have_url(re.compile("/review$"))
        expect(page.get_by_role("heading", name="Controllo finale dell’etichetta")).to_be_visible()


def prova_senza_codice_pagina_nessun_pulsante_vuoto(nav, db, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    db.execute("UPDATE qr_items SET slug=NULL WHERE slug=%s", (dati["slug"],))
    db.execute("UPDATE wine_labels SET public_enabled=TRUE WHERE id=%s", (dati["l"],))
    entra(nav, cantina)
    for pagina, indirizzo in (("/app/dashboard", "/app/dashboard?view=full"), ("/app/label/…", f"/app/label/{dati['l']}")):
        with nav.controllo(pagina, "pulsanti senza destinazione", "nessun pulsante che non porta da nessuna parte"):
            page.goto(indirizzo)
            expect(testo_pagina(page)).to_contain_text(VINO)
            assert page.locator('main a[href="#"]').count() == 0


def prova_link_del_controllo_finale(nav, db, cantina, prepara):  # noqa: F811
    """Ogni riga dell'elenco porta alla sezione che la corregge."""
    dati, page = prepara("completo"), nav.page
    db.execute("DELETE FROM wine_ingredients WHERE wine_id=%s", (dati["w"],))
    db.execute("INSERT INTO wine_ingredients (wine_id, ingredient_id) SELECT %s, id FROM ingredients_master WHERE name='Anidride solforosa'", (dati["w"],))
    db.execute("DELETE FROM wine_allergens WHERE wine_id=%s", (dati["w"],))
    db.execute("INSERT INTO wine_allergens (wine_id, custom_text) VALUES (%s,'Latte')", (dati["w"],))
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/review")
    righe = page.locator("main .card ul a")
    voci = [(r.inner_text(), r.get_attribute("href")) for r in righe.all()]
    assert any(" — " in testo for testo, _ in voci), f"nessuna riga con spiegazione: {voci}"
    with Errori() as errori:
        for elemento, href in voci:
            with errori.voce(elemento), nav.controllo("/app/wine/…/review", elemento, f"si apre {href}"):
                page.goto(f"/app/wine/{dati['w']}/review")
                page.locator("main .card ul a", has_text=elemento).first.click()
                expect(page).to_have_url(arrivo(href))
                if "#" in href:
                    expect(page.locator("#" + href.split("#")[1])).to_be_visible()


def prova_senza_javascript_continua_va_al_controllo(nav, cantina, prepara):  # noqa: F811
    dati = prepara("bozza")
    entra(nav, cantina)
    contesto = nav.browser.new_context(java_script_enabled=False, base_url=BASE)
    try:
        contesto.add_cookies(nav.contesto.cookies())
        page = contesto.new_page()
        with nav.controllo("/app/wine/…/images", "Continua", "senza JavaScript il link porta al controllo finale"):
            page.goto(f"/app/wine/{dati['w']}/images")
            collegamento_a(page, "Continua", f"/app/wine/{dati['w']}/review").click()
            expect(page.get_by_role("heading", name=CONTROLLO)).to_be_visible()
    finally:
        contesto.close()


def prova_secondo_vino_visibile_solo_nella_sua_etichetta(nav, db, cantina, prepara):  # noqa: F811
    """Due etichette sullo stesso vino: ogni «Apri» apre la sua."""
    dati, page = prepara("bozza"), nav.page
    seconda = crea_etichetta(db, cantina, dati["w"], "back")
    entra(nav, cantina)
    with nav.controllo("/app/wine/…", "Apri", "si apre l'etichetta scelta e non l'altra"):
        page.goto(f"/app/wine/{dati['w']}")
        collegamento_a(page, "Apri", f"/app/label/{seconda}").click()
        expect(page).to_have_url(re.compile(f"/app/label/{seconda}$"))
        expect(testo_pagina(page)).to_contain_text(f"Etichetta #{seconda}")
