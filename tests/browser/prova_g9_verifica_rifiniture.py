"""Verifica indipendente delle rifiniture: passo in alto e scheda aperta, codice degli imballaggi, Shield, schermate."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import Errori, entra, prepara  # noqa: F401 - prepara e' una fixture
from ambiente import BASE, crea_account
from area_g9_aspetto_scatti import foto
from passi_comuni2 import da_lavoro, persona
from playwright.sync_api import expect
from prova_admin_shield import admin, incidente  # noqa: F401 - sono fixture

pytestmark = pytest.mark.area("g9_verifica_rifiniture")
RUOLO, DATI = "cantina", "/app/wine/…/compliance"
PASSO = {"ingredients": "2", "nutrition": "3", "recycling": "4", "more": "6"}
ZONE = {"ingredients": "#ingredienti", "nutrition": "#nutrizione", "recycling": "#riciclabilita", "more": "#altre-opzioni"}


def aperta(page, scheda):
    """Scheda scelta, unica zona visibile e passo in alto dicono la stessa cosa."""
    expect(page.locator('.qrfSectionTabs [aria-selected="true"]')).to_have_attribute("data-tab", scheda)
    for nome, zona in ZONE.items():
        expect(page.locator(zona)).to_be_visible(visible=nome == scheda)
    attivo = page.locator('.qrfWizard [aria-current="step"]')
    expect(attivo).to_have_count(1)
    expect(attivo.locator("span")).to_have_text(PASSO[scheda])
    expect(page.locator(".qrfWizardNow")).to_have_text(re.compile(f"^Passo {PASSO[scheda]} di 7: "))


def passo(page, nome):
    return page.locator(".qrfWizard").get_by_role("link", name=nome)


@pytest.fixture
def pagina(nav, cantina, prepara):  # noqa: F811
    entra(nav, cantina)
    return f"/app/wine/{prepara('completo')['w']}/compliance"


def prova_g9_indirizzo_diretto(nav, pagina):
    page = nav.page
    for ancora, scheda in {"": "ingredients", "#ingredienti-testo": "ingredients", "#nutrizione": "nutrition", "#riciclabilita": "recycling",
                           "#altre-opzioni": "more", "#controllo-finale": "more", "#pubblicazione": "more", "#public-theme-note": "more",
                           "#non-esiste": "ingredients"}.items():
        page.goto("about:blank")
        page.goto(pagina + ancora)
        aperta(page, scheda)
        page.reload()
        aperta(page, scheda)


def prova_g9_indietro_e_avanti(nav, pagina):
    page = nav.page
    page.goto(pagina)
    passo(page, "Riciclabilità").click()
    aperta(page, "recycling")
    passo(page, "Valori nutrizionali").click()
    aperta(page, "nutrition")
    page.go_back()
    aperta(page, "recycling")
    page.go_forward()
    aperta(page, "nutrition")
    page.get_by_role("tab", name="Altre opzioni").click()
    aperta(page, "more")
    page.go_back()
    aperta(page, "recycling")
    page.go_back()
    aperta(page, "ingredients")
    passo(page, "Valori nutrizionali").click()
    passo(page, "Immagini").click()
    expect(page).to_have_url(re.compile("/images"))
    page.go_back()
    aperta(page, "nutrition")


def prova_g9_tastiera_sulle_schede(nav, pagina):
    page = nav.page
    page.goto(pagina)
    page.get_by_role("tab", name="Ingredienti e allergeni").focus()
    for tasto, scheda in (("ArrowRight", "nutrition"), ("End", "more"), ("ArrowRight", "ingredients"), ("ArrowLeft", "more"), ("Home", "ingredients")):
        page.keyboard.press(tasto)
        aperta(page, scheda)


@pytest.mark.xfail(strict=True, reason="Il passo dell'indirizzo gia' aperto non riapre la sua scheda se nel frattempo se ne e' scelta un'altra")
def prova_g9_stesso_passo_premuto_di_nuovo(nav, pagina):
    page = nav.page
    page.goto(pagina)
    passo(page, "Riciclabilità").click()
    aperta(page, "recycling")
    page.get_by_role("tab", name="Altre opzioni").click()
    aperta(page, "more")
    passo(page, "Riciclabilità").click()
    page.wait_for_timeout(500)
    aperta(page, "recycling")


def prova_g9_rimedi_quando_il_passo_non_risponde(nav, pagina):
    """Dopo quel clic nulla si perde: i dati scritti restano, la scheda si apre dal suo pulsante, un altro passo funziona."""
    page = nav.page
    page.goto(pagina)
    passo(page, "Riciclabilità").click()
    nota = page.locator('[name="rec_box_note"]')
    nota.fill("scritto adesso")
    page.get_by_role("tab", name="Altre opzioni").click()
    passo(page, "Riciclabilità").click()
    page.get_by_role("tab", name="Bottiglia e imballaggi").click()
    aperta(page, "recycling")
    expect(nota).to_have_value("scritto adesso")
    page.get_by_role("tab", name="Altre opzioni").click()
    passo(page, "Valori nutrizionali").click()
    aperta(page, "nutrition")


def prova_g9_la_scritta_segue_la_regola_del_server(nav, cantina, prepara):  # noqa: F811
    """Dove la pagina chiede il codice il salvataggio senza codice e' rifiutato, dove non lo chiede no."""
    page, dati = nav.page, prepara("bozza")
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/compliance#riciclabilita")
    righe = page.locator(".complianceRecycleCard")
    assert righe.count() == 6
    for campo in ("product", "code", "extra", "note"):
        zona = page.locator(f'[name="rec_box_{campo}"]')
        riga = righe.filter(has=zona)
        if campo == "extra":
            riga.locator("summary").click()
        zona.fill("x")
        expect(riga.get_by_text("Codice obbligatorio", exact=True)).to_be_visible()
        expect(page.locator(".recycleCodeNeeded:visible")).to_have_count(1)
        zona.fill("")
        expect(page.locator(".recycleCodeNeeded:visible")).to_have_count(0)
    page.locator('[name="rec_box_note"]').fill("cartone")
    page.get_by_role("tab", name="Altre opzioni").click()
    with nav.controllo(DATI, "Salva e vai al controllo", "manca il codice proprio della parte segnata", RUOLO):
        page.locator(".complianceSaveBtn").click()
        expect(page.get_by_text(re.compile(r"Manca il codice di riciclo per: [^,.]+\."))).to_be_visible()


@pytest.mark.parametrize("ruolo", ["visitatore", "cantina", "studio", "collaboratore", "business"])
def prova_g9_shield_non_dice_nulla_agli_altri(nav, db, incidente, ruolo):  # noqa: F811
    """Con Shield acceso, chi non e' amministratore non deve leggere nulla del codice ne' dell'incidente."""
    page, numero = nav.page, incidente()
    nav.ammetti("status of 4")
    if ruolo == "visitatore":
        page.goto("/login")
    else:
        entra(nav, crea_account(db, "business") if ruolo == "business" else persona(db, ruolo))
    campi = {"csrf_token": "x", "otp": "123456"}
    for indirizzo, altri in (("/admin/shield/action", {"event": numero, "action": "close"}),
                             ("/admin/shield/action", {"event": "00000000-0000-0000-0000-000000000000", "action": "close"}),
                             ("/admin/shield/wine", {"slug": "QA", "fingerprint": "x"})):
        risposta = page.request.post(f"{BASE}{indirizzo}", form=campi | altri, headers={"Origin": BASE, "Accept": "text/html"}, max_redirects=0)
        assert risposta.status == (303 if ruolo == "visitatore" else 403), (indirizzo, risposta.status)
        testo = risposta.text()
        assert not re.search(r"codice|shield|app dei codici|" + numero, testo, re.I), testo[:300]
    assert db.execute("SELECT closed_at FROM shield_events WHERE id=%s", (numero,)).fetchone()["closed_at"] is None


def prova_g9_schermate_delle_pagine_cambiate(nav, db, cantina, prepara):  # noqa: F811
    dati = prepara("pubblicato")
    db.execute("""CREATE TABLE IF NOT EXISTS wine_label_history (
        id BIGSERIAL PRIMARY KEY, wine_label_id BIGINT NOT NULL REFERENCES wine_labels(id) ON DELETE CASCADE,
        actor_user_id BIGINT, action TEXT, snapshot JSONB, created_at BIGINT NOT NULL)""")
    db.execute("INSERT INTO wine_label_history (wine_label_id, actor_user_id, action, snapshot, created_at) VALUES (%s,%s,'prova','{}',1767000600)",
               (dati["l"], cantina["id"]))
    collaboratore = persona(db, "collaboratore")
    da_lavoro(db, collaboratore, cantina, dati["l"])
    with Errori() as errori:
        foto(nav, errori, "visitatore", "interesse-horeca", "/register-interest?type=horeca")
        foto(nav, errori, "visitatore", "invito-non-aperto", "/register-winery?next=/app/invite/winery/accept/codice-inventato")
        entra(nav, cantina)
        foto(nav, errori, RUOLO, "storico-ripristinato", f"/app/label/{dati['l']}/history?msg=Versione%20ripristinata")
        foto(nav, errori, RUOLO, "immagine", f"/app/label/{dati['l']}/image")
        foto(nav, errori, RUOLO, "dati-etichetta", f"/app/label/{dati['l']}/compliance")
        foto(nav, errori, RUOLO, "anteprima", f"/preview/{dati['slug']}")
        foto(nav, errori, RUOLO, "fattura", "/app/billing-profile")
        foto(nav, errori, RUOLO, "passo-3", f"/app/wine/{dati['w']}/compliance#nutrizione")
