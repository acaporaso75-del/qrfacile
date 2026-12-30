"""Stampa senza EAN per chi non apre i formati, «Gestisco io» con un invito in attesa, riquadri dei formati, nuovo lotto e pulsanti spenti."""
from __future__ import annotations

import os

import pytest
from aiuti_etichette import SCHEDA, assegna, assegnato, collega, entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from area_g8_vista_altre import misura_vista, riquadri
from passi_comuni2 import da_lavoro, persona
from playwright.sync_api import expect
from prova_g5_admin_cantina import nello_schermo
from prova_stampa_gs1 import app  # noqa: F401 - app con la stampa GS1 accesa

pytestmark = pytest.mark.area("g10_lotto")
STAMPA, FORMATI = "/app/wine/…/stampa", "/app/wine-formats"


@pytest.fixture(autouse=True)
def misura(nav):
    misura_vista(nav)


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore"])
def prova_g10_stampa_senza_permesso_sui_formati(nav, db, cantina, prepara, ruolo):  # noqa: F811
    page, dati, account = nav.page, prepara("pubblicato"), persona(db, ruolo)
    da_lavoro(db, account, cantina, dati["l"])
    entra(nav, account)
    nav.ammetti("409")
    assert page.goto(f"/app/wine/{dati['w']}/stampa").status == 409
    with nav.controllo(STAMPA, "Apri Formati ed EAN", "senza il permesso il pulsante non c'è e si legge che cosa chiedere", ruolo):
        expect(page.locator('main a[href*="wine-formats"]')).to_have_count(0)
        expect(page.locator("main")).to_contain_text("Chiedi alla cantina di creare un nuovo lotto")
        expect(page.locator("main")).to_contain_text("permesso di creare lotti")
        nello_schermo(page)
    with nav.controllo(STAMPA, "Torna al lotto", "si riapre la scheda del lotto", ruolo):
        page.locator("main").get_by_role("link", name="Torna al lotto", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/wine/{dati['w']}")
        expect(testo_pagina(page)).to_contain_text(SCHEDA)


def prova_g10_gestisco_io_con_un_invito(nav, dsn, db, cantina, nuovo_studio, prepara):  # noqa: F811
    page, dati, primo, invitato = nav.page, prepara("bozza"), nuovo_studio(), nuovo_studio()
    collega(db, cantina, primo)
    assegna(db, dati["l"], primo)
    os.environ["DATABASE_URL"] = dsn
    from qrfacile_app.services.invitations import create_invitation

    invito = create_invitation(invite_type="wine", inviter={"id": cantina["id"], "role": "winery"}, recipient_email=invitato["email"],
                               winery_id=cantina["cantina_id"], wine_id=dati["w"], permissions={"can_view": True})
    entra(nav, cantina)

    def gestisco_io():
        page.goto(f"/app/wine/{dati['w']}#gestione-grafica")
        if not page.locator("#gestione-grafica").is_visible():
            page.locator("#altre-opzioni > summary").click()
        page.get_by_label("Gestione grafica").select_option("self")
        page.get_by_role("button", name="Salva", exact=True).click()
        expect(page.get_by_text("Fatto: ora se ne occupa direttamente la cantina.")).to_be_visible()
        assert assegnato(db, dati["l"]) is None

    avviso = page.get_by_text("un invito in attesa: chi lo accetta avrà accesso a questo lotto")
    with nav.controllo("/app/wine/…", "Salva", "«Gestisco io» toglie lo studio e avvisa dell'invito in attesa"):
        gestisco_io()
        expect(avviso).to_be_visible()
        nello_schermo(page)
    with nav.controllo("/app/invitations", "Revoca", "dal Centro inviti l'invito si revoca e l'avviso non torna"):
        page.goto("/app/invitations")
        page.locator(f'form[action="/app/invitations/{invito["id"]}/revoke"]').get_by_role("button", name="Revoca", exact=True).click()
        expect(page.locator(f'form[action="/app/invitations/{invito["id"]}/revoke"]')).to_have_count(0)
        gestisco_io()
        expect(avviso).to_have_count(0)


def prova_g10_formati_e_nuovo_lotto(nav, db, cantina, prepara):  # noqa: F811
    page, dati, studio = nav.page, prepara("bozza"), persona(db, "studio")
    da_lavoro(db, studio, cantina, dati["l"])
    db.execute("UPDATE studio_clients SET can_create=TRUE WHERE studio_user_id=%s", (studio["id"],))
    entra(nav, studio)
    page.goto(f"{FORMATI}?winery_id={cantina['cantina_id']}")
    with nav.controllo(FORMATI, "moduli", "riquadri, campi e pulsanti sono staccati", "studio"):
        # Il secondo riquadro contiene due moduli: il modello di un solo vino e il file da importare.
        moduli = riquadri(page.locator("main form.card, main section.card:has(form)"))
        assert len(moduli) == 2 and moduli[1]["y"] - moduli[0]["b"] >= 12, moduli
        assert page.locator("main section.card form").count() == 2
        modello, importa = riquadri(page.locator("main section.card form"))
        (primo_campo,) = riquadri(page.locator("#codifico"))
        (scarica,) = riquadri(page.get_by_role("button", name="Scarica per questo vino", exact=True))
        assert modello["b"] <= importa["y"] and primo_campo["y"] - scarica["b"] >= 8, (modello, importa, scarica, primo_campo)
        assert page.locator("main form.card, main section.card form").count() == 3
        for modulo in page.locator("main form.card, main section.card form").all():
            fondo = max(r["b"] for r in riquadri(modulo.locator("select, input:not([type=hidden])")))
            (pulsante,) = riquadri(modulo.locator("button"))
            assert pulsante["y"] - fondo >= 8, (fondo, pulsante)
        (crea,) = riquadri(page.get_by_role("link", name="Crea lotto", exact=True))
        assert crea["y"] - moduli[1]["b"] >= 8, (moduli, crea)
        nello_schermo(page)
    with nav.controllo(FORMATI, "Crea lotto", "si apre il nuovo lotto, che dice che cosa usa", "studio"):
        page.get_by_role("link", name="Crea lotto", exact=True).click()
        expect(page.locator(".newWineHeroCardText")).to_have_text("Questo lotto usa 1 QR vino (2 per la durata di 25 anni)")
        nello_schermo(page)


def luce(colore):
    parti = [v / 255 for v in colore[:3]]
    return sum(peso * (v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4) for peso, v in zip((.2126, .7152, .0722), parti))


def aspetto(elemento):
    """Colori veri di un pulsante fermo, contrasto del testo e opacita'."""
    fondo, testo, opaco, ombra = elemento.evaluate("""e => { e.style.transition = 'none'; const s = getComputedStyle(e);
        const n = c => c.match(/[\\d.]+/g).map(Number); return [n(s.backgroundColor), n(s.color), +s.opacity, s.boxShadow]; }""")
    chiaro, scuro = sorted((luce(fondo), luce(testo)), reverse=True)
    return {"fondo": fondo[:3], "contrasto": (chiaro + .05) / (scuro + .05), "opaco": opaco, "ombra": ombra}


VERDE = [15, 118, 110]


@pytest.mark.parametrize("pagina, spento, acceso, arrivo", [
    ("/app/new-wine", "Crea il lotto (usa 1 QR)", "Crea il vino", "/app/new-wine-master"),
    ("/app/new-label", "Crea etichetta", "Crea un lotto", "/app/new-wine"),
], ids=["lotto", "etichetta"])
def prova_g10_pulsante_spento_si_riconosce(nav, cantina, pagina, spento, acceso, arrivo):
    """La cantina non ha ancora vini: si può premere solo il passo che viene prima."""
    page = nav.page
    entra(nav, cantina)
    page.goto(pagina)
    fermo = page.locator("main").get_by_role("button", name=spento, exact=True)
    with nav.controllo(pagina, spento, "è spento, si vede e si legge; premuto non fa nulla"):
        expect(fermo).to_be_disabled()
        prima = aspetto(fermo)
        assert prima["fondo"] != VERDE and prima["ombra"] == "none", prima
        assert prima["contrasto"] >= 4.5 and prima["opaco"] == 1, prima
        fermo.hover(force=True)
        assert aspetto(fermo) == prima
        fermo.click(force=True)
        expect(page).to_have_url(f"{BASE}{pagina}")
        nello_schermo(page)
    with nav.controllo(pagina, acceso, "è l'unico pulsante verde, e apre il passo che manca"):
        verdi = [e.inner_text().strip() for e in page.locator("a.btn:visible, button.btn:visible").all() if aspetto(e)["fondo"] == VERDE]
        assert verdi == [acceso]
        page.locator("main").get_by_role("link", name=acceso, exact=True).click()
        expect(page).to_have_url(f"{BASE}{arrivo}")
