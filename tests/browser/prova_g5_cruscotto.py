"""Cruscotto e percorso del vino visti da chi modifica, da chi guarda soltanto e da chi ha più di 200 lotti."""
from __future__ import annotations

import re

import pytest
from aiuti_collaboratore import affida, altra_cantina, collega_persona, crea_lotto  # noqa: F401 - altra_cantina e' una fixture
from aiuti_etichette import (  # noqa: F401 - prepara e' una fixture condivisa
    AREA_STUDIO, CONTROLLO, CRUSCOTTO, PRIMO_VINO, SCHEDA, Errori, arrivo, collegamento_a, crea_etichetta, entra, prepara, testo_pagina,
)
from passi_comuni2 import INTERNI, da_lavoro, persona
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g5_cruscotto")
CASA, VINO_, DATI, FOTO, FINALE, FINE = ("/app/dashboard", "/app/wine/…", "/app/wine/…/compliance", "/app/wine/…/images",
                                        "/app/wine/…/review", "/app/wine/…/complete")
ESTERNI = ("studio", "collaboratore")
SEZIONI = {"ingredients": "ingredienti", "nutrition": "nutrizione", "recycling": "riciclabilita", "more": "altre-opzioni"}


def nello_schermo(page):
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    larga, visibile = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    assert larga <= visibile, (larga, visibile)


def scheda_del_vino(page, nav, w, ruolo):
    """Preme il titolo, non un pulsante: e' la scheda intera che porta al vino."""
    with nav.controllo(CASA, "location", "premendo la scheda si apre il vino", ruolo, "/app/wine/{wine_id}"):
        page.locator(f"#wine-{w} h2").click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}$"))
        expect(testo_pagina(page)).to_contain_text(SCHEDA, use_inner_text=True, ignore_case=True)


@pytest.mark.parametrize("ruolo", INTERNI)
def prova_g5_chi_modifica(nav, db, cantina, prepara, ruolo):  # noqa: F811
    dati, page, account = prepara("completo"), nav.page, persona(db, ruolo)
    w = dati["w"]
    da_lavoro(db, account, cantina, dati["l"])
    db.execute("DELETE FROM wine_ingredients WHERE wine_id=%s", (w,))
    db.execute("UPDATE wine_recycle_items SET code='PAP 22' WHERE wine_id=%s", (w,))  # vetro con il codice della carta
    entra(nav, account)
    page.goto(CASA)
    expect(page.get_by_role("link", name="Guarda le foto", exact=True)).to_have_count(0)
    scheda_del_vino(page, nav, w, ruolo)
    page.goto(f"/app/wine/{w}/review")
    righe = [(" ".join(r.inner_text().split()), r.get_attribute("href")) for r in page.locator("main .card ul a").all()]
    assert {" — " in testo for testo, _ in righe} == {True, False}, righe
    with Errori() as errori:
        for elemento, href in righe:
            with errori.voce(elemento), nav.controllo(FINALE, elemento, f"si apre {href}, la sezione che lo corregge", ruolo):
                page.goto(f"/app/wine/{w}/review")
                page.locator(f'main .card ul a[href="{href}"]', has_text=elemento).first.click()
                expect(page).to_have_url(arrivo(href))
                expect(page.locator("#" + href.split("#")[1])).to_be_visible()
        page.goto(f"/app/wine/{w}/compliance")
        nomi = {}
        for chiave in ("nutrition", "recycling", "more", "ingredients"):
            scheda = page.locator(f"[data-tab={chiave}]")
            nomi[chiave] = " ".join(scheda.inner_text().split())
            with errori.voce(chiave), nav.controllo(DATI, nomi[chiave], "si vede solo la sezione scelta", ruolo):
                scheda.click()
                expect(scheda).to_have_attribute("aria-selected", "true")
                for altra, riquadro in SEZIONI.items():
                    visibile = expect(page.locator(f"#{riquadro}"))
                    visibile.to_be_visible() if altra == chiave else visibile.to_be_hidden()
        assert nomi["nutrition"].startswith("✓") and nomi["ingredients"].startswith("1"), nomi


@pytest.mark.parametrize("ruolo", ESTERNI)
def prova_g5_chi_guarda(nav, db, cantina, prepara, ruolo):  # noqa: F811
    dati, page, account = prepara("completo"), nav.page, persona(db, ruolo)
    w = dati["w"]
    collega_persona(db, cantina, account, modifica=False)
    affida(db, dati["l"], account, modifica=False)
    entra(nav, account)
    page.goto(CASA)
    with nav.controllo(CASA, "Nuovo vino", "chi non può creare non trova né «Nuovo vino» né il link «Nuovo lotto»", ruolo):
        for nome in ("Nuovo vino", "Nuova etichetta", "Nuovo lotto"):
            expect(page.locator("main").get_by_role("link", name=nome, exact=True)).to_have_count(0)
        nello_schermo(page)
    with nav.controllo(CASA, "Guarda le foto", "dalla scheda del vino si aprono le foto in sola vista", ruolo):
        page.locator(f"#wine-{w}").get_by_role("link", name="Guarda le foto", exact=True).click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/images$"))
        expect(page.get_by_text("Qui puoi solo guardare")).to_be_visible()
    with nav.controllo(FOTO, "Immagini Guarda fronte e retro", "le foto si riaprono, sempre in sola vista", ruolo):
        with page.expect_navigation():
            page.get_by_role("link", name="Immagini Guarda fronte e retro", exact=True).click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/images$"))
        expect(page.get_by_text("Qui puoi solo guardare")).to_be_visible()
    page.goto(CASA)
    scheda_del_vino(page, nav, w, ruolo)
    with nav.controllo(VINO_, "Guarda le foto", "nessun invito a compilare: si aprono le foto", ruolo):
        expect(page.get_by_text("Continua compilazione")).to_have_count(0)
        nello_schermo(page)
        page.locator("#stato-etichetta").get_by_role("link", name="Guarda le foto", exact=True).click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/images$"))
    db.execute("DELETE FROM wine_ingredients WHERE wine_id=%s", (w,))
    page.goto(f"/app/wine/{w}")
    with nav.controllo(VINO_, "Guarda i dati", "mancano dei dati: si aprono in sola vista", ruolo):
        page.locator("#stato-etichetta").get_by_role("link", name="Guarda i dati", exact=True).click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/compliance$"))
        expect(page.get_by_text("Qui puoi solo guardare")).to_be_visible()
    page.goto(f"/app/wine/{w}/review")
    with nav.controllo(FINALE, "Ingredienti", "si legge che cosa manca, senza link per correggerlo", ruolo):
        expect(page.locator("main .card li", has_text=re.compile("^Ingredienti$"))).to_be_visible()
        expect(page.locator("main .card ul a")).to_have_count(0)
    page.goto(f"/app/wine/{w}/complete")
    with nav.controllo(FINE, "Vai al controllo finale", "nessun invito a completare: si apre il controllo", ruolo):
        expect(page.locator("main").get_by_text(re.compile("Completa"))).to_have_count(0)
        nello_schermo(page)
        collegamento_a(page, "Vai al controllo finale", f"/app/wine/{w}/review").click()
        expect(testo_pagina(page)).to_contain_text(CONTROLLO, use_inner_text=True, ignore_case=True)


@pytest.mark.parametrize("ruolo", ESTERNI)
def prova_g5_nessun_vino_condiviso(nav, db, cantina, ruolo):
    page, account = nav.page, persona(db, ruolo)
    crea_lotto(db, cantina, "Fiano Non Condiviso", "G5")
    collega_persona(db, cantina, account)
    entra(nav, account)
    page.goto(CASA)
    with nav.controllo(CASA, "Vai ad Area Studio", "spiega che la cantina deve ancora condividere un vino", ruolo):
        expect(page.get_by_text("La cantina deve ancora condividere un vino con te").first).to_be_visible()
        expect(page.get_by_text("con questa ricerca")).to_have_count(0)
        expect(testo_pagina(page)).not_to_contain_text("Fiano Non Condiviso")
        nello_schermo(page)
        page.locator(".dashboardNextActions").get_by_role("link", name="Vai ad Area Studio", exact=True).click()
        expect(page).to_have_url(re.compile("/studio$"))
        expect(testo_pagina(page)).to_contain_text(AREA_STUDIO, use_inner_text=True, ignore_case=True)
    page.goto(CASA)
    with nav.controllo(CASA, "Vedi tutti i vini", "dopo una ricerca a vuoto lo dice e toglie la ricerca", ruolo):
        page.get_by_label("Cerca per nome del vino").fill("inesistente")
        page.get_by_role("button", name="Cerca", exact=True).click()
        expect(page.get_by_text("Nessun vino trovato con questa ricerca.")).to_be_visible()
        page.get_by_role("link", name="Vedi tutti i vini", exact=True).click()
        expect(page).to_have_url(re.compile("/app/dashboard$"))


def prova_g5_oltre_duecento_lotti(nav, db, cantina):
    page, vecchio = nav.page, crea_lotto(db, cantina, "Aglianico Antico", "G1")
    db.execute(
        """WITH qr AS (
             INSERT INTO qr_items (owner_user_id, winery_id, qr_type, status, slug, created_at, updated_at)
             SELECT %s,%s,'cantina','bozza',%s||n,1,1 FROM generate_series(1,203) n RETURNING id)
           INSERT INTO qr_wines (qr_item_id, winery_id, wine_name, lot, expires_at, created_at, updated_at)
           SELECT id,%s,'Greco Tanti','T'||id,4000000000,1,1 FROM qr ORDER BY id""",
        (cantina["id"], cantina["cantina_id"], f"TANTI{cantina['id']}N", cantina["cantina_id"]))
    entra(nav, cantina)
    page.goto(CASA)
    with nav.controllo(CASA, "Cerca", "l'avviso dice quanti lotti si vedono e la ricerca trova quello più vecchio"):
        expect(testo_pagina(page)).to_contain_text(CRUSCOTTO)
        expect(page.locator("article.dashboardWineCard")).to_have_count(200)
        expect(page.locator(f"#wine-{vecchio}")).to_have_count(0)
        expect(page.get_by_text("Qui vedi i 200 lotti più recenti")).to_be_visible()
        nello_schermo(page)
        page.get_by_label("Cerca per nome del vino").fill("aglianico")
        page.get_by_role("button", name="Cerca", exact=True).click()
        expect(page.locator("article.dashboardWineCard")).to_have_count(1)
        expect(page.get_by_text("Qui vedi i 200 lotti")).to_have_count(0)
    scheda_del_vino(page, nav, vecchio, "cantina")


def prova_g5_filtri_senza_guida(nav, db, cantina, prepara):  # noqa: F811
    """Con un vino online, un filtro vuoto o che trova solo bozze non riporta alla guida del primo vino."""
    prepara("pubblicato")
    page, studio, bozza = nav.page, persona(db, "studio"), crea_lotto(db, cantina, "Fiano Affidato", "F1")
    collega_persona(db, cantina, studio)
    affida(db, crea_etichetta(db, cantina, bozza), studio)
    entra(nav, cantina)
    for lavoro, trovati, atteso in (("assigned", 1, "trova solo la bozza"), ("pending", 0, "non trova nulla")):
        page.goto(CASA)
        with nav.controllo(CASA, "Cerca", f"il filtro {atteso}: niente guida e i filtri restano"):
            page.get_by_label("Chi lavora").select_option(lavoro)
            page.get_by_role("button", name="Cerca", exact=True).click()
            expect(page).to_have_url(re.compile(f"work={lavoro}"))
            expect(page.locator("article.dashboardWineCard")).to_have_count(trovati)
            expect(page.get_by_text(PRIMO_VINO)).to_have_count(0)
            expect(page.get_by_label("Chi lavora")).to_have_value(lavoro)
            nello_schermo(page)
    with nav.controllo(CASA, "Vedi tutti i vini", "dal filtro a vuoto si torna a tutti i vini"):
        page.locator(".dashboardNextActions").get_by_role("link", name="Vedi tutti i vini", exact=True).click()
        expect(page).to_have_url(re.compile("/app/dashboard$"))
        expect(page.locator("article.dashboardWineCard")).to_have_count(2)


@pytest.mark.parametrize("ruolo", ESTERNI)
def prova_g5_nuova_etichetta_con_piu_cantine(nav, db, cantina, altra_cantina, ruolo):  # noqa: F811
    """Due cantine collegate, una sola permette di creare."""
    page, account, nuova = nav.page, persona(db, ruolo), "/app/new-wine-master"
    collega_persona(db, cantina, account, crea=True)
    collega_persona(db, altra_cantina, account)
    entra(nav, account)
    page.goto(CASA)
    page.locator(".dashboardHeroActions").get_by_role("link", name="Nuovo vino", exact=True).click()
    expect(page).to_have_url(re.compile(f"{nuova}$"))
    with nav.controllo(nuova, "Crea il vino", "si sceglie solo la cantina che lo permette e il vino e' suo", ruolo):
        assert page.get_by_label("Cantina", exact=True).locator("option").all_inner_texts() == [cantina["nome"]]
        nello_schermo(page)
        page.get_by_label("Nome del vino", exact=True).fill("Fiano di Prova")
        page.get_by_role("button", name="Crea il vino", exact=True).click()
        expect(page).to_have_url(re.compile(r"/app/new-wine\?winery_id="))
        creati = db.execute("SELECT winery_id FROM wines_master WHERE winery_id = ANY(%s)",
                            ([cantina["cantina_id"], altra_cantina["cantina_id"]],)).fetchall()
        assert [r["winery_id"] for r in creati] == [cantina["cantina_id"]]
    db.execute("UPDATE studio_clients SET can_create=FALSE WHERE studio_user_id=%s", (account["id"],))
    page.goto(nuova)
    with nav.controllo(nuova, "pagina senza permesso", "nessun modulo: dice a chi chiedere il permesso", ruolo):
        expect(page.get_by_text("chiedi alla cantina il permesso di creare")).to_be_visible()
        expect(page.locator("main select, main input:not([type=hidden])")).to_have_count(0)
        expect(page.get_by_role("button", name="Crea il vino", exact=True)).to_have_count(0)
        nello_schermo(page)
