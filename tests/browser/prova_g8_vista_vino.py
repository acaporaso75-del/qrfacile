"""Pagine del vino a 390 e 1280 px: conteggio unico, passi sempre visibili, report leggibile, campo della foto largo."""
from __future__ import annotations

import re

import pytest
from aiuti_collaboratore import affida
from aiuti_etichette import CONTROLLO, DATI, EXPORT, FINE, FOTO, SCHEDA, Errori, collega, entra, prepara, testo_pagina  # noqa: F401
from ambiente import BASE
from area_g8_aspetto_scatti import LARGHEZZE, scatta
from passi_comuni2 import persona
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g8_vista_vino")
RUOLO = "cantina"
PASSI = (("Dati vino", "", SCHEDA), ("Ingredienti e allergeni", "/compliance#ingredienti", DATI),
         ("Valori nutrizionali", "/compliance#nutrizione", DATI), ("Riciclabilità", "/compliance#riciclabilita", DATI),
         ("Immagini", "/images", FOTO), ("Controllo finale", "/review", CONTROLLO), ("Anteprima e pubblicazione", "/complete", None))
CONTRASTO = """e => {
  const luce = c => { const [r, g, b] = c.match(/[\\d.]+/g).slice(0, 3).map(v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; });
    return .2126 * r + .7152 * g + .0722 * b; };
  const s = getComputedStyle(e), [a, b] = [luce(s.color), luce(s.backgroundColor)];
  return (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
}"""


@pytest.fixture
def vino_pronto(nav, cantina, prepara):  # noqa: F811
    def fai(stato: str) -> str:
        dati = prepara(stato)
        larghezza, altezza = LARGHEZZE[nav.vista]
        nav.page.set_viewport_size({"width": larghezza, "height": altezza})
        entra(nav, cantina)
        return f"/app/wine/{dati['w']}"
    return fai


def nello_schermo(page, elemento):
    r = elemento.bounding_box()
    assert r and r["x"] >= 0 and r["x"] + r["width"] <= page.evaluate("document.documentElement.clientWidth") + 1, r


def prova_g8_un_solo_conteggio(nav, db, vino_pronto):
    page, vino = nav.page, vino_pronto("bozza")
    grande, mancanti = page.locator(".qrfScoreBig"), page.locator(".complianceHero .complianceStatusChip.todo")
    with nav.controllo("/app/wine/…/compliance", "Stato dei dati obbligatori", "bozza: quattro dati a sinistra e a destra", RUOLO):
        page.goto(f"{vino}/compliance")
        expect(grande).to_have_text("Mancano 4 dati obbligatori")
        expect(mancanti).to_have_count(4)
        expect(page.get_by_text("Controlla anche")).to_have_count(0)
        for cerchio in page.locator(".complianceHero .complianceStatusChip b").all():
            assert cerchio.evaluate(CONTRASTO) >= 4.5


@pytest.mark.parametrize("tabella, voce", [("wine_allergens", "Allergeni"), ("wine_recycle_items", "Riciclabilità")])
def prova_g8_manca_un_dato(nav, db, vino_pronto, tabella, voce):
    """Per il motore e' solo un avviso, ma senza questo dato non si pubblica: conta come mancante ovunque."""
    page, vino = nav.page, vino_pronto("completo")
    db.execute(f"DELETE FROM {tabella} WHERE wine_id=%s", (int(vino.rsplit('/', 1)[1]),))
    with nav.controllo("/app/wine/…/compliance", "Vedi il dettaglio dei controlli →", f"manca {voce}: lo stesso numero nella pagina e nel report", RUOLO):
        page.goto(f"{vino}/compliance")
        expect(page.locator(".qrfScoreBig")).to_have_text("Manca 1 dato obbligatorio")
        expect(page.locator(".complianceHero .complianceStatusChip.todo")).to_have_count(1)
        expect(page.locator(".complianceHero .complianceStatusChip.todo")).to_contain_text(voce)
        page.get_by_role("link", name="Vedi il dettaglio dei controlli →", exact=True).click()
        expect(page.locator(".ceMetric").nth(0)).to_have_text(re.compile(r"Pubblicabile\s*No"))
        expect(page.locator(".ceMetric").nth(1)).to_have_text(re.compile(r"Dati da completare\s*1"))
        expect(page.locator(".ceBadge", has_text="Manca")).to_have_count(1)
    with nav.controllo("/app/wine/…/review", "Controllo finale", "il server non offre la pubblicazione", RUOLO):
        page.goto(f"{vino}/review")
        expect(page.get_by_role("button", name="Pubblica etichetta")).to_have_count(0)


@pytest.mark.parametrize("stato, testo", [("bozza", "Da completare"), ("completo", "Completati")])
def prova_g8_passo_dei_dati_nel_qr(nav, vino_pronto, stato, testo):
    page, vino = nav.page, vino_pronto(stato)
    with nav.controllo("/app/wine/…/export", "Dati del vino", f"{stato}: «{testo}»", RUOLO):
        page.goto(f"{vino}/export")
        expect(testo_pagina(page)).to_contain_text(EXPORT, use_inner_text=True, ignore_case=True)
        passo = page.locator(".exportStep").first
        expect(passo.locator("small")).to_have_text(testo)
        expect(page.locator(".exportStep.done")).to_have_count(1 if stato == "completo" else 0)
        if stato == "completo":
            assert passo.locator("span").evaluate(CONTRASTO) >= 4.5


def prova_g8_sette_passi_sempre_visibili(nav, vino_pronto):
    page, vino = nav.page, vino_pronto("pubblicato")
    with Errori() as errori:
        for numero, (nome, indirizzo, atteso) in enumerate(PASSI, 1):
            with errori.voce(nome), nav.controllo("/app/wine/…/review", nome, f"il passo {numero} si vede tutto e si apre", RUOLO):
                page.goto(f"{vino}/review")
                passi = page.locator(".qrfWizardStep")
                expect(passi).to_have_count(7)
                for passo in passi.all():
                    nello_schermo(page, passo)
                adesso = page.get_by_text("Passo 6 di 7: Controllo finale", exact=True)
                expect(adesso).to_be_visible(visible=nav.vista != "desktop")
                page.locator(".qrfWizard").get_by_role("link", name=nome).click()
                expect(page).to_have_url(f"{BASE}{vino}{indirizzo}")
                expect(testo_pagina(page)).to_contain_text(atteso or FINE)
                if nome == "Immagini":
                    nello_schermo(page, page.locator('.qrfWizard [aria-current="step"]'))
                    expect(page.get_by_text("Passo 5 di 7: Immagini", exact=True)).to_be_visible(visible=nav.vista != "desktop")


def prova_g8_report_leggibile(nav, vino_pronto):
    page, vino = nav.page, vino_pronto("bozza")
    page.goto(f"{vino}/compliance-report")
    with nav.controllo("/app/wine/…/compliance-report", "Esiti motivati", "parole semplici e tutto dentro lo schermo", RUOLO):
        testo = page.locator("main").inner_text()
        for parola in ("PASS", "WARNING", "ERROR", "Score", "Master count", "QRF-"):
            assert parola not in testo, parola
        expect(page.locator(".ceBadge", has_text="Manca")).to_have_count(5)
        for cella in page.locator(".ceTable tbody td").all():
            nello_schermo(page, cella)
        for riquadro in page.locator(".ceMetric").all():
            assert riquadro.evaluate("e => e.scrollWidth <= e.clientWidth"), riquadro.inner_text()
    chiuso = "Evidenza e dettagli tecnici (per l’assistenza)"
    with nav.controllo("/app/wine/…/compliance-report", chiuso, "le prove tecniche si aprono solo su richiesta", RUOLO):
        expect(page.get_by_text("QRF-ELABEL-ING-001")).not_to_be_visible()
        page.get_by_text(chiuso, exact=True).click()
        expect(page.get_by_text("QRF-ELABEL-ING-001")).to_be_visible()
    with Errori() as errori:
        scatta(nav, errori, RUOLO, "report-bozza-aperto")


def prova_g8_campo_della_foto(nav, vino_pronto):
    page, vino = nav.page, vino_pronto("bozza")
    page.goto(f"{vino}/images")
    with nav.controllo("/app/wine/…/images", "Scegli la foto (Fronte)", "il campo e' largo quanto la scheda e il nome del file si legge", RUOLO):
        campo = page.locator("#image-upload-front")
        campo.set_input_files({"name": "fronte-falanghina-2025.png", "mimeType": "image/png", "buffer": b"prova"})
        nello_schermo(page, campo)
        riquadro = page.locator("form.imagesUploadForm").first
        assert campo.bounding_box()["width"] >= riquadro.bounding_box()["width"] - 2 >= 250
    with Errori() as errori:
        scatta(nav, errori, RUOLO, "immagini-file-scelto")
    campo.set_input_files([])


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "collaboratore"])
def prova_g8_pubblicare_solo_chi_puo(nav, db, cantina, prepara, ruolo):  # noqa: F811
    page, dati = nav.page, prepara("completo")
    account = cantina if ruolo == "cantina" else persona(db, ruolo)
    if ruolo != "cantina":
        collega(db, cantina, account, modifica=True)
        affida(db, dati["l"], account, modifica=True)
    entra(nav, account)
    detto = "puoi pubblicare." if ruolo == "cantina" else "la pubblicazione spetta alla cantina."
    with nav.controllo("/app/wine/…/compliance", "Stato dei dati obbligatori", f"dati completi: «{detto}»", ruolo):
        page.goto(f"/app/wine/{dati['w']}/compliance")
        expect(page.locator(".qrfScoreState")).to_contain_text(detto)
        expect(page.locator(".qrfScoreState").get_by_text("puoi pubblicare")).to_have_count(0 if ruolo != "cantina" else 1)


def prova_g8_storico_senza_promesse(nav, db, vino_pronto):
    page, vino = nav.page, vino_pronto("completo")
    db.execute("DELETE FROM wine_allergens WHERE wine_id=%s", (int(vino.rsplit('/', 1)[1]),))
    page.goto(f"{vino}/compliance-replays")
    with nav.controllo("/app/wine/…/compliance-replays", "Salva verifica corrente nello storico", "l'elenco non dice che si può pubblicare", RUOLO):
        page.get_by_role("button", name="Salva verifica corrente nello storico").click()
        expect(page.locator(".rpTable tbody td").nth(2)).to_have_text("—")
    with nav.controllo("/app/wine/…/compliance-replays", "Apri dettaglio", "dove il dato non è conservato c'è «—» e si spiega perché", RUOLO):
        page.get_by_role("link", name="Apri dettaglio").click()
        expect(page.locator(".ceMetric").nth(0)).to_have_text(re.compile(r"Pubblicabile\s*—"))
        expect(page.locator(".ceMetric").nth(1)).to_have_text(re.compile(r"Dati da completare\s*—"))
        expect(page.get_by_text("Lo storico non conserva il controllo fatto al momento di pubblicare")).to_be_visible()
    with Errori() as errori:
        scatta(nav, errori, RUOLO, "storico-dettaglio")


def prova_g8_cruscotto_come_il_server(nav, db, vino_pronto):
    page, vino = nav.page, vino_pronto("foto")
    db.execute("UPDATE wine_recycle_items SET code='' WHERE wine_id=%s", (int(vino.rsplit('/', 1)[1]),))
    with nav.controllo("/app/dashboard", "Completa i dati obbligatori", "imballaggio senza codice: niente Pubblica, si aprono i dati", RUOLO):
        page.goto("/app/dashboard?view=full")
        expect(page.get_by_text("Dati obbligatori completi")).to_have_count(0)
        expect(page.get_by_text("Pubblica pagina ufficiale")).to_have_count(0)
        page.get_by_role("link", name="Completa i dati obbligatori", exact=True).first.click()
        expect(page.locator(".qrfScoreBig")).to_have_text("Manca 1 dato obbligatorio")
    with nav.controllo("/app/wine/…", "Dati obbligatori", "la scheda conta un dato come la pagina dati", RUOLO):
        page.goto(vino)
        expect(page.locator(".wineComplianceDecision")).to_contain_text("1 errori")
