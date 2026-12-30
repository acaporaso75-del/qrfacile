"""Rifiniture del giro 9: il passo segue la scheda, codice obbligatorio, cerchietti, assistenza, codice sbagliato, registro AI, invito."""
from __future__ import annotations

import re
import secrets

import pytest
from aiuti_etichette import entra, prepara  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from area_g9_aspetto_scatti import CAMPI
from passi_comuni2 import persona
from playwright.sync_api import expect
from prova_admin_shield import PAGINA, admin, esegui, incidente  # noqa: F401 - sono fixture
from prova_amministrazione import output_ai  # noqa: F401 - e' una fixture
from prova_g8_invito import invito_per, stato_invito
from prova_g8_vista_vino import CONTRASTO
from strumenti import vino
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("g9_rifiniture")
RUOLO, DATI = "cantina", "/app/wine/…/compliance"
SCHEDE = (("Ingredienti e allergeni", 2, "Ingredienti e allergeni"), ("Valori nutrizionali", 3, "Valori nutrizionali"),
          ("Bottiglia e imballaggi", 4, "Riciclabilità"), ("Altre opzioni", 6, "Controllo finale"))


def passo_aperto(nav, numero, nome):
    page = nav.page
    attivi = page.locator('.qrfWizard [aria-current="step"]')
    expect(attivi).to_have_count(1)
    expect(attivi.locator("span")).to_have_text(str(numero))
    expect(attivi).to_have_class(re.compile(r"\bactive\b"))
    expect(attivi.locator("small")).to_have_text("Passaggio attuale")
    expect(page.locator(".qrfWizardStep.active")).to_have_count(1)
    expect(page.locator(".qrfWizardStep small", has_text="Passaggio attuale")).to_have_count(1)
    adesso = page.locator(".qrfWizardNow")
    expect(adesso).to_have_text(f"Passo {numero} di 7: {nome}")
    expect(adesso).to_be_visible(visible=nav.vista != "desktop")


@pytest.mark.parametrize("stato", ["bozza", "completo"])
def prova_g9_il_passo_segue_la_scheda(nav, cantina, prepara, stato):  # noqa: F811
    page, dati = nav.page, prepara(stato)
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/compliance")
    passo_aperto(nav, 2, "Ingredienti e allergeni")
    for scheda, numero, nome in (*SCHEDE[1:], SCHEDE[0]):
        with nav.controllo(DATI, scheda, f"in alto si legge il passo {numero}", RUOLO):
            page.get_by_role("tab", name=scheda).click()
            passo_aperto(nav, numero, nome)
    # Il passo lasciato dice di nuovo se e' completo, come prima di aprirlo.
    lasciato = page.locator(".qrfWizardStep").nth(2)
    expect(lasciato.locator("small")).to_have_text("Completato" if "complete" in lasciato.get_attribute("class") else "Da completare")
    for scheda, numero, nome in SCHEDE[1:]:
        with nav.controllo(DATI, f"Avanti: {scheda}", f"in alto si legge il passo {numero}", RUOLO):
            page.get_by_role("button", name=f"Avanti: {scheda}", exact=True).click()
            passo_aperto(nav, numero, nome)
    page.goto("about:blank")
    page.goto(f"/app/wine/{dati['w']}/compliance#nutrizione")
    passo_aperto(nav, 3, "Valori nutrizionali")
    with nav.controllo(DATI, "Riciclabilità", "dal percorso in alto si apre la scheda e il passo cambia", RUOLO):
        page.locator(".qrfWizard").get_by_role("link", name="Riciclabilità").click()
        passo_aperto(nav, 4, "Riciclabilità")
    assert larghezza_in_piu(nav, page) == 0


def prova_g9_nota_e_codice_obbligatorio(nav, cantina, prepara):  # noqa: F811
    page, dati = nav.page, prepara("bozza")
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/compliance#riciclabilita")
    richiesti = page.locator(".complianceRecycleCard").get_by_text("Codice obbligatorio", exact=True)

    def quanti(attesi):
        expect(richiesti).to_have_count(6)
        assert [r.is_visible() for r in richiesti.all()] == attesi

    quanti([False] * 6)
    scatola = page.locator('[name="rec_box_note"]')
    scatola.fill("cartone del fornitore")
    quanti([False] * 4 + [True, False])
    scatola.fill("")
    quanti([False] * 6)
    preimpostato = "Bottiglia verde + tappo a vite in alluminio + etichetta di carta"
    with nav.controllo(DATI, preimpostato, "il codice e' chiesto solo per le parti compilate", RUOLO):
        page.get_by_role("button", name=preimpostato, exact=True).click()
        quanti([True, True, False, True, False, False])
    page.get_by_role("tab", name="Altre opzioni").click()
    nota = page.get_by_text("Lo stile modifica solo la presentazione. La pagina resta senza pubblicità.", exact=True)
    expect(nota).to_be_visible()
    assert nota.evaluate("e => e.scrollWidth <= e.clientWidth && !e.matches('input, textarea')")


def prova_g9_cerchietti_dell_anteprima(nav, cantina, prepara):  # noqa: F811
    page, dati = nav.page, prepara("bozza")
    entra(nav, cantina)
    page.goto(f"/preview/{dati['slug']}")
    cerchi = page.locator(".warningIcon")
    expect(cerchi).to_have_text(["i", "!"])
    for cerchio in cerchi.all():
        assert cerchio.evaluate(CONTRASTO) >= 4.5


@pytest.mark.parametrize("tipo", ["private", "horeca"])
def prova_g9_si_scrive_all_assistenza(nav, tipo):
    page = nav.page
    page.goto(f"/register-interest?type={tipo}")
    assert larghezza_in_piu(nav, page) == 0
    with nav.controllo("/register-interest", "Scrivi all’assistenza", "si apre la pagina con cui scrivere", "visitatore", "/support"):
        page.get_by_role("link", name="Scrivi all’assistenza", exact=True).click()
        expect(page).to_have_url(f"{BASE}/support")
        expect(page.get_by_role("heading", level=1)).to_have_text("Supporto e assistenza")


def prova_g9_codice_sbagliato_nel_pannello(nav, db, admin, incidente):  # noqa: F811
    page, numero = nav.page, incidente()
    nav.ammetti("403")
    entra(nav, admin)
    page.goto(PAGINA)
    with nav.controllo(PAGINA, "Esegui", "con un codice sbagliato la pagina lo dice e l'incidente resta aperto", "admin"):
        esegui(page, numero, "close", "abcdef")
        expect(page.get_by_text("Codice sbagliato, scaduto o già usato.")).to_be_visible()
        expect(page.get_by_text("Non hai accesso a questa pagina")).to_have_count(0)
        assert db.execute("SELECT closed_at FROM shield_events WHERE id=%s", (numero,)).fetchone()["closed_at"] is None


def prova_g9_codice_per_approvare_l_etichetta(nav, db, admin, vino_completo):  # noqa: F811
    page, riga = nav.page, vino(db, vino_completo)
    db.execute("UPDATE qr_items SET status='attiva' WHERE id=%s", (riga["qr_item_id"],))
    nav.ammetti("Blocked script execution in 'about:srcdoc'")
    nav.ammetti("403")
    entra(nav, admin)
    page.goto(PAGINA)
    page.locator("input[name=slug]").fill(riga["slug"])
    page.get_by_role("button", name="Esamina").click()
    approva = "Approva e fissa le due versioni per questo lotto"
    misura = page.locator('main form:has(input[name="otp"])').evaluate(CAMPI)
    assert misura == {"senza_titolo": [], "attaccati": 0}, misura
    with nav.controllo("/admin/shield/wine", approva, "con un codice sbagliato la pagina lo dice e non approva nulla", "admin"):
        page.get_by_label("Codice del secondo fattore").fill("abcdef")
        page.get_by_role("button", name=approva).click()
        expect(page.get_by_text("Codice sbagliato, scaduto o già usato.")).to_be_visible()
        assert not db.execute("SELECT 1 FROM shield_wine_labels WHERE qr=%s", (riga["qr_item_id"],)).fetchone()


# Il testo scelto, i margini interni e la freccia (20 px) devono stare nel campo: un select taglia senza dirlo.
SCELTA_INTERA = """e => {
  const s = getComputedStyle(e), c = document.createElement('canvas').getContext('2d'), t = e.selectedOptions[0].text;
  c.font = s.font;
  return e.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight) - 20
    - c.measureText(t).width - t.length * (parseFloat(s.letterSpacing) || 0);
}"""


def prova_g9_chi_riceve_la_fattura_si_legge(nav, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/billing-profile")
    scelta = page.get_by_label("Chi riceve la fattura")
    expect(scelta).to_have_value("company")
    assert scelta.evaluate(SCELTA_INTERA) >= 0
    assert larghezza_in_piu(nav, page) == 0


def prova_g9_registro_ai_leggibile(nav, db, admin, output_ai):  # noqa: F811
    page, pagina, chiave = nav.page, "/admin/compliance/ai-systems", f"prova_{admin['codice']}"
    entra(nav, admin)
    page.goto(pagina)
    for campo, valore in {"system_key": chiave, "name": "Aiuto per gli ingredienti", "provider": "fornitore finto", "model": "modello-1",
                          "description": "Propone", "intended_purpose": "Compilazione", "human_oversight_procedure": "Controlla una persona"}.items():
        page.locator(f'[name="{campo}"]').fill(valore)
    page.locator("[name=risk_classification]").select_option(label="Alto")
    page.locator("[name=status]").select_option(label="In valutazione")
    with nav.controllo(pagina, "Salva nel registro", "salva gli stessi valori di prima e mostra parole italiane", "admin"):
        page.get_by_role("button", name="Salva nel registro").click()
        riga = page.get_by_role("row").filter(has_text=chiave)
        celle = riga.get_by_role("cell")
        expect(celle).to_have_text([chiave, "Aiuto per gli ingredienti", "fornitore finto / modello-1", "Alto", "In valutazione", "Sì", "No", "No"])
        salvato = db.execute("SELECT risk_classification AS r, status AS s FROM ai_system_registry WHERE system_key=%s", (chiave,)).fetchone()
        assert (salvato["r"], salvato["s"]) == ("high", "assessment")
    # Niente fuori dallo schermo e niente da scorrere di lato dentro la tabella.
    larga = page.evaluate("document.documentElement.clientWidth")
    for cella in celle.all():
        r = cella.bounding_box()
        assert r["x"] >= 0 and r["x"] + r["width"] <= larga + 1, r
    assert larghezza_in_piu(nav, page) == 0
    _, caso = output_ai()
    with nav.controllo(pagina, "Coda revisione output AI", "la coda mostra data e rischio leggibili", "admin"):
        page.get_by_role("link", name="Coda revisione output AI", exact=True).click()
        riga = page.get_by_role("row").filter(has_text=caso)
        expect(riga.get_by_role("cell").nth(1)).to_have_text(re.compile(r"^\d\d/\d\d/\d{4} alle \d\d:\d\d$"))
        expect(riga.get_by_role("cell").nth(4)).to_have_text("Limitato")


@pytest.mark.parametrize("nome, zona", [("Accedi", ".topbar-actions"), ("Ho già un account", 'form[action="/register-winery"]')],
                         ids=["testata", "modulo"])
def prova_g9_invito_mai_aperto_in_questo_browser(nav, dsn, db, cantina, nuovo_studio, nome, zona):
    """La pagina di registrazione ricevuta da un altro browser: chi ha gia' un account entra e trova l'invito."""
    page, invitata = nav.page, persona(db, "cantina")
    db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,1)", (invitata["id"], f"Cantina Invitata {secrets.token_hex(3)}"))
    numero, link = invito_per(dsn, "cantina", invitata["email"], cantina, nuovo_studio)
    page.goto(f"/register-winery?next={link}")
    with nav.controllo("/register-winery", nome, "si entra e si apre l'invito, ancora da accettare", "visitatore", "/login?next={form.login_next}"):
        page.locator(zona).get_by_role("link", name=nome, exact=True).click()
        page.get_by_label("Email", exact=True).fill(invitata["email"])
        page.get_by_label("Password", exact=True).fill(invitata["parola"])
        page.get_by_role("button", name="Entra", exact=True).click()
        expect(page.get_by_role("button", name="Accetta invito", exact=True)).to_be_visible()
        assert stato_invito(db, numero) == "pending"
        expect(page).to_have_url(re.compile(re.escape(BASE) + "/app/invite/"))
