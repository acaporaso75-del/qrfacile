"""«Apri QRFacile Wine» e «Ho già un account»: per ogni ruolo si arriva in una pagina valida, senza creare nulla e senza perdere un invito."""
from __future__ import annotations

import secrets

import pytest
from ambiente import BASE
from area_g8_allinea import APRI, ATTIVA, arrivo_wine, conti, nulla_di_nuovo
from passi_admin_studio import entra
from passi_comuni2 import RUOLI, persona, rientra, sessioni
from playwright.sync_api import expect
from prova_g6_sito_accesso import in_testata
from prova_g8_invito import INVITO, invito_per, stato_invito
from sito import controlla_contenuto
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("g8_allinea")
RIQUADRI = {"/": [".chooserCard.active"], "/wine": [".moduleHeroActions", ".winePlanActions", ".moduleFinalActions"]}
CREDITI = "/app/billing"
ENTRA = {"in-testata": ("Accedi", ".topbar-actions"), "nel-modulo": ("Ho già un account", 'form[action="/register-winery"]')}


@pytest.fixture(params=["visitatore", *RUOLI])
def ruolo(request, nav, db):
    if request.param != "visitatore":
        entra(nav, persona(db, request.param))
    return request.param


def prova_g8_apri_wine(nav, db, ruolo):
    page = nav.page
    page.goto("/wine")
    assert larghezza_in_piu(nav, page) == 0
    expect(page.locator('a[href="/login"]')).to_have_count(0)
    with nav.controllo("/wine", APRI, "in testata: si aprono i propri vini, senza creare nulla", ruolo, ATTIVA), nulla_di_nuovo(db):
        in_testata(page, APRI).click()
        arrivo_wine(page, ruolo)
    for pagina, zone in RIQUADRI.items():
        for zona in zone:
            page.goto(pagina)
            with nav.controllo(pagina, APRI, f"{zona}: si aprono i propri vini, senza creare nulla", ruolo, ATTIVA), nulla_di_nuovo(db):
                page.locator(zona).get_by_role("link", name=APRI, exact=True).click()
                arrivo_wine(page, ruolo)


@pytest.mark.parametrize("tipo", list(RUOLI))
def prova_g8_il_visitatore_entra_e_trova_i_vini(nav, db, tipo):
    page, account = nav.page, persona(db, tipo)
    prima = conti(db)
    page.goto("/wine")
    in_testata(page, APRI).click()
    arrivo_wine(page, "visitatore")
    rientra(page, account)
    with nav.controllo("/login", "dopo l'accesso", "si arriva ai propri vini, o alla pagina che li attiva", tipo):
        arrivo_wine(page, tipo)
        assert sessioni(db, account) == 1 and conti(db) == prima


@pytest.mark.parametrize("dove", ENTRA)
def prova_g8_dalla_registrazione(nav, db, ruolo, dove):
    """Chi apre la registrazione ma ha gia' un account: va ai vini, o alla pagina che voleva aprire."""
    page, (nome, zona) = nav.page, ENTRA[dove]
    page.goto("/register-winery")
    with nav.controllo("/register-winery", nome, "si aprono i propri vini, senza creare nulla", ruolo, ATTIVA), nulla_di_nuovo(db):
        page.locator(zona).get_by_role("link", name=nome, exact=True).click()
        arrivo_wine(page, ruolo)
    page.goto(f"/register-winery?next={CREDITI}")
    with nav.controllo("/register-winery", nome, "si apre la pagina chiesta all'inizio", ruolo, "/login?next={form.login_next}"), nulla_di_nuovo(db):
        page.locator(zona).get_by_role("link", name=nome, exact=True).click()
        if ruolo == "visitatore":
            expect(page).to_have_url(f"{BASE}/login?next={CREDITI}")
            controlla_contenuto(page, "/login")
        else:
            expect(page).to_have_url(BASE + CREDITI)
            expect(page.get_by_role("heading", name="Crediti e acquisti", exact=True).first).to_be_visible()


@pytest.mark.parametrize("dove", ENTRA)
def prova_g8_chi_ha_un_invito_lo_ritrova(nav, dsn, db, cantina, nuovo_studio, dove):
    """La cantina invitata ha gia' un account: dalla registrazione entra e ritrova l'invito, mai con il codice nell'indirizzo."""
    page, invitata, (nome, zona) = nav.page, persona(db, "cantina"), ENTRA[dove]
    db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,1)", (invitata["id"], f"Cantina Invitata {secrets.token_hex(3)}"))
    numero, link = invito_per(dsn, "cantina", invitata["email"], cantina, nuovo_studio)
    codice = link.rsplit("/", 1)[1]
    page.goto(link)
    for prossima in (INVITO, link):  # anche se l'indirizzo della registrazione contiene il link ricevuto
        page.goto(f"/register-winery?next={prossima}")
        assert not [x for x in page.locator("a[href]").evaluate_all("e => e.map(x => x.getAttribute('href'))") if codice in x]
        expect(page.locator('a[href^="/register-studio"]')).to_have_count(0)
    with nav.controllo("/register-winery", nome, "si entra e si ritrova l'invito, ancora da accettare", "visitatore", "/login?next={form.login_next}"):
        page.locator(zona).get_by_role("link", name=nome, exact=True).click()
        expect(page).to_have_url(f"{BASE}/login?next={INVITO}")
        rientra(page, invitata)
        expect(page).to_have_url(BASE + INVITO)
        expect(page.get_by_role("button", name="Accetta invito", exact=True)).to_be_visible()
        assert stato_invito(db, numero) == "pending"
