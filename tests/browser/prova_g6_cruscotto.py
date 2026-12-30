"""Cruscotto con un filtro attivo, «Nuovo vino» e la scheda che apre il vino, per chi lavora nell'area vino."""
from __future__ import annotations

import re

import pytest
from aiuti_collaboratore import affida, collega_persona, crea_lotto
from aiuti_etichette import CRUSCOTTO, NUOVO_VINO, SCHEDA, crea_etichetta, entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from passi_comuni2 import persona
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g6_cruscotto")
CASA = "/app/dashboard"
RUOLI = ("cantina", "studio", "collaboratore", "admin")
TROVATI = "(solo lotti trovati)"


@pytest.fixture
def scena(nav, db, cantina, prepara):  # noqa: F811
    """Un vino online e una bozza, visti da chi ha il ruolo scelto, gia' sul cruscotto."""
    def fai(ruolo: str) -> dict:
        dati = prepara("pubblicato")
        bozza = crea_lotto(db, cantina, "Fiano Bozza", "F1")
        etichetta = crea_etichetta(db, cantina, bozza)
        account = cantina if ruolo == "cantina" else persona(db, ruolo)
        if ruolo == "admin":
            db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], account["id"]))
        elif ruolo != "cantina":
            collega_persona(db, cantina, account, crea=True)
            for numero in (dati["l"], etichetta):
                affida(db, numero, account)
        entra(nav, account)
        nav.page.goto(CASA)
        schede(nav.page, 2)
        return {**dati, "bozza": bozza}
    return fai


def schede(page, quante):
    expect(page.locator("article.dashboardWineCard")).to_have_count(quante)


def numeri(page, completi, incompleti, pubblicati, *, filtrati):
    riquadri = page.locator(".dashboardStat")
    expect(riquadri).to_have_count(3)
    for riquadro, numero in zip(riquadri.all(), (completi, incompleti, pubblicati)):
        expect(riquadro.locator("b")).to_have_text(str(numero))
        scritta = expect(riquadro.locator("span"))
        scritta.to_contain_text(TROVATI) if filtrati else scritta.not_to_contain_text("trovati")
        expect(riquadro).to_be_visible()
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    larga, visibile = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    assert larga <= visibile, (larga, visibile)


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g6_numeri_con_la_ricerca(nav, scena, ruolo):
    page = nav.page
    scena(ruolo)
    numeri(page, 1, 1, 1, filtrati=False)
    with nav.controllo(CASA, "Cerca", "i numeri dicono che contano solo i lotti trovati", ruolo):
        page.get_by_label("Cerca per nome del vino").fill("fiano")
        page.get_by_role("button", name="Cerca", exact=True).click()
        expect(page).to_have_url(re.compile("q=fiano"))
        schede(page, 1)
        numeri(page, 0, 1, 0, filtrati=True)
        expect(page.get_by_text("I numeri contano solo i lotti trovati con questa ricerca.")).to_be_visible()
    with nav.controllo(CASA, "Azzera", "senza ricerca i numeri tornano a contare tutti i lotti", ruolo):
        page.get_by_role("link", name="Azzera", exact=True).click()
        expect(page).to_have_url(re.compile("/app/dashboard$"))
        schede(page, 2)
        numeri(page, 1, 1, 1, filtrati=False)


@pytest.mark.parametrize("ruolo", ("cantina", "admin"))
def prova_g6_togli_il_filtro(nav, scena, ruolo):
    page = nav.page
    scena(ruolo)
    page.get_by_label("Chi lavora").select_option("pending")
    page.get_by_role("button", name="Cerca", exact=True).click()
    expect(page).to_have_url(re.compile("work=pending"))
    schede(page, 0)
    with nav.controllo(CASA, "Togli il filtro", "tornano tutti i lotti, il filtro e' su «Tutte» e i numeri contano tutto", ruolo):
        numeri(page, 0, 0, 0, filtrati=True)
        expect(page.get_by_text("I numeri contano solo i lotti trovati con questo filtro.")).to_be_visible()
        page.get_by_role("link", name="Togli il filtro", exact=True).click()
        expect(page).to_have_url(re.compile("/app/dashboard$"))
        schede(page, 2)
        expect(page.get_by_label("Chi lavora")).to_have_value("all")
        numeri(page, 1, 1, 1, filtrati=False)


@pytest.mark.parametrize("ruolo", ("studio", "collaboratore"))
def prova_g6_chi_non_ha_il_filtro(nav, scena, ruolo):
    """A studio e collaboratore «Chi lavora» non e' offerto: «Togli il filtro» non puo' comparire, nemmeno dall'indirizzo."""
    page = nav.page
    scena(ruolo)
    with nav.controllo(CASA, "filtro scritto nell'indirizzo", "non filtra e «Togli il filtro» non compare", ruolo):
        page.goto(f"{CASA}?work=pending")
        schede(page, 2)
        numeri(page, 1, 1, 1, filtrati=False)
        expect(page.get_by_label("Chi lavora")).to_have_count(0)
        expect(page.get_by_text("Togli il filtro")).to_have_count(0)
    page.get_by_label("Cerca per nome del vino").fill("inesistente")
    page.get_by_role("button", name="Cerca", exact=True).click()
    with nav.controllo(CASA, "Azzera ricerca", "nello stesso punto si toglie la ricerca e tornano i vini", ruolo):
        schede(page, 0)
        expect(page.get_by_text("Togli il filtro")).to_have_count(0)
        page.get_by_role("link", name="Azzera ricerca", exact=True).click()
        expect(page).to_have_url(re.compile("/app/dashboard$"))
        schede(page, 2)


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g6_nuova_etichetta_e_scheda(nav, scena, ruolo):
    page, dati = nav.page, scena(ruolo)
    with nav.controllo(CASA, "Nuovo vino", "si apre il modulo per un nuovo vino, pronto da compilare", ruolo):
        page.locator(".dashboardHeroActions").get_by_role("link", name="Nuovo vino", exact=True).click()
        expect(page).to_have_url(re.compile("/app/new-wine-master$"))
        expect(testo_pagina(page)).to_contain_text(NUOVO_VINO)
        expect(page.get_by_label("Nome del vino", exact=True)).to_be_editable()
        expect(page.get_by_role("button", name="Crea il vino", exact=True)).to_be_enabled()
    for numero, punto in ((dati["w"], "h2"), (dati["bozza"], ".dashboardThumbBox img")):
        page.goto(CASA)
        expect(testo_pagina(page)).to_contain_text(CRUSCOTTO)
        with nav.controllo(CASA, "location", "premendo la scheda si apre proprio quel vino", ruolo, "/app/wine/{wine_id}"):
            page.locator(f"#wine-{numero} {punto}").first.click()
            expect(page).to_have_url(re.compile(f"/app/wine/{numero}$"))
            expect(testo_pagina(page)).to_contain_text(SCHEDA, use_inner_text=True, ignore_case=True)
