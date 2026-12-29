"""Copia dei lotti, stato dei dati obbligatori, pulsanti in alto e pulsante spento, per chi lavora nell'area vino."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import DATI, NUOVO_LOTTO, collega, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from area_g7_matrice import guarda_spento, spedisci_lo_stesso
from passi_admin_studio import arrivato, entra, uscito
from passi_comuni2 import da_lavoro, menu_in_alto, persona
from playwright.sync_api import expect
from strumenti import pulsante_uscita

pytestmark = pytest.mark.area("g7_matrice")
RUOLI = ("cantina", "studio", "collaboratore", "admin")
COPIA, CASA, INIZIO = "/app/bulk/clone", "/app/dashboard", "/app/start"
VECCHIO = "Vecchio pacchetto non acquistabile online"


@pytest.fixture
def chi(nav, db, cantina, prepara):  # noqa: F811
    """Entra con il ruolo scelto, gia' al lavoro sul vino della cantina."""
    def fai(ruolo: str, stato: str = "bozza"):
        dati = prepara(stato)
        account = cantina if ruolo == "cantina" else persona(db, ruolo)
        if ruolo != "cantina":
            da_lavoro(db, account, cantina, dati["l"])
        entra(nav, account)
        return account, dati
    return fai


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g7_testata_della_copia(nav, db, chi, ruolo):
    page, (account, _) = nav.page, chi(ruolo)
    page.goto(COPIA)
    with nav.controllo(COPIA, "Menu", "si apre il Centro Moduli", ruolo):
        expect(page.get_by_role("heading", name="La copia dei lotti è sospesa")).to_be_visible()
        menu_in_alto(page).click()
        assert arrivato(page, "menu")
    page.goto(COPIA)
    with nav.controllo(COPIA, "Logout", "sessione chiusa: la pagina non si riapre nemmeno con Indietro", ruolo):
        pulsante_uscita(page, "Logout", ".topbar-actions").click()
        assert uscito(page, db, account)


@pytest.mark.parametrize("stato", ("bozza", "pubblicato"))
@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g7_stato_dei_dati_obbligatori(nav, chi, ruolo, stato):
    """Aprendo i dati obbligatori la pagina chiede da sola il rapporto e ne scrive il risultato."""
    page, (_, dati) = nav.page, chi(ruolo, stato)
    page.goto(f"/app/wine/{dati['w']}/images")
    with nav.controllo("/app/wine/…/images", "Dati obbligatori", "la pagina chiede il rapporto e scrive quanti dati mancano", ruolo,
                       "/api/wines/{wine_id}/compliance-report"):
        with page.expect_response(re.compile(rf"/api/wines/{dati['w']}/compliance-report$")) as attesa:
            page.locator(".imagesTabs").get_by_role("link", name="Dati obbligatori", exact=True).click()
        rapporto = attesa.value.json()
        assert rapporto["publishable"] is (stato == "pubblicato")
        expect(page).to_have_url(f"{BASE}/app/wine/{dati['w']}/compliance")
        expect(testo_pagina(page)).to_contain_text(DATI)
        riquadro, mancano = page.locator("#qrf-score-widget"), rapporto["counts"].get("ERROR", 0)
        assert (mancano > 0) is (stato == "bozza")
        scritto = "✓ Tutti i dati obbligatori sono presenti" if stato == "pubblicato" else f"Mancano {mancano} dat"
        expect(riquadro.locator(".qrfScoreBig")).to_contain_text(scritto)
        expect(riquadro.get_by_role("link", name="Vedi il dettaglio dei controlli")).to_be_visible()


@pytest.mark.parametrize("ruolo", ("cantina", "admin"))
def prova_g7_nuovo_lotto_nel_riquadro(nav, chi, ruolo):
    page = nav.page
    chi(ruolo, "pubblicato")
    for zona in (".dashboardHeroActions", ".dashboardToolbarActions"):
        page.goto(CASA)
        with nav.controllo(CASA, "Nuovo lotto", f"{zona}: si apre il modulo per un nuovo lotto", ruolo):
            page.locator(zona).get_by_role("link", name="Nuovo lotto", exact=True).click()
            expect(page).to_have_url(re.compile(r"/app/new-wine(\?.*)?$"))
            expect(testo_pagina(page)).to_contain_text(NUOVO_LOTTO)


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g7_dal_centro_moduli_ai_vini(nav, chi, ruolo):
    page = nav.page
    chi(ruolo, "pubblicato")
    page.goto(INIZIO)
    with nav.controllo(INIZIO, "Dashboard", "in alto: si aprono i vini su cui si lavora", ruolo):
        page.locator(".topbar-actions").get_by_role("link", name="Dashboard", exact=True).click()
        assert arrivato(page, "bacheca-vini")


@pytest.mark.parametrize("ruolo", ("studio", "collaboratore"))
def prova_g7_vecchio_pacchetto_spento(nav, db, cantina, ruolo):
    """Spento apposta: premerlo non fa nulla e il server rifiuta la stessa richiesta mandata senza il pulsante."""
    page, account = nav.page, persona(db, ruolo)
    collega(db, cantina, account)
    db.execute("UPDATE studio_clients SET recommended_pack='unlimited' WHERE studio_user_id=%s", (account["id"],))
    entra(nav, account)
    page.goto(f"/studio/winery/{cantina['cantina_id']}")
    nav.ammetti("400 (Bad Request)")
    with nav.controllo("/studio/winery/…", VECCHIO, "spento: premuto non parte nulla e il server rifiuta l'ordine", ruolo) as riga:
        pulsante = page.get_by_role("button", name=VECCHIO, exact=True)
        guarda_spento(riga, pulsante)
        pulsante.click(force=True)
        page.wait_for_timeout(300)
        assert not riga["premuti"] and page.url.endswith(f"/studio/winery/{cantina['cantina_id']}")
        stato, testo = spedisci_lo_stesso(pulsante)
        assert stato == 400 and "Pacchetto non acquistabile online" in testo
        assert db.execute("SELECT count(*) AS n FROM orders WHERE user_id=%s", (account["id"],)).fetchone()["n"] == 0
