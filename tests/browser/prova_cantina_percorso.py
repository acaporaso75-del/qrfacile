"""Cantina, dal menu al vino pubblicato: i passi consigliati, il controllo finale e gli errori lungo la strada."""
from __future__ import annotations

import re

import pytest
from aiuti_cantina import al_passo, chiudi_sessioni, rientra, sessione_scaduta  # noqa: F401 - al_passo e' una fixture
from aiuti_etichette import (  # noqa: F401 - prepara e' una fixture condivisa
    CONTROLLO, CREDITI, CRUSCOTTO, DATI, FOTO, NUOVO_LOTTO, NUOVO_VINO, PRIMO_VINO, SCHEDA, Errori, arrivo, collegamento_a, entra,
    prepara, segui, testo_pagina,
)
from ambiente import BASE, VINO
from biglietti_comuni import doppio_invio
from playwright.sync_api import expect
from prova_primo_qr import compila_nutrizione
from strumenti import vino

pytestmark = pytest.mark.area("cantina_percorso")
S = "/app/wine/{w}"
SEZIONI = ("ingredienti", "nutrizione", "riciclabilita", "altre-opzioni")

# passo: (testo del collegamento, destinazione, testo della pagina di arrivo)
PASSI = {
    "nome": ("Dai un nome al tuo vino", "/app/new-wine-master", NUOVO_VINO),
    "lotto": ("Crea il lotto: ottieni il QR", "/app/new-wine", NUOVO_LOTTO),
    "ingredienti": ("Ingredienti e allergeni", S + "/compliance#ingredienti", DATI),
    "nutrizione": ("Valori nutrizionali", S + "/compliance#nutrizione", DATI),
    "imballaggi": ("Bottiglia, tappo e imballaggi", S + "/compliance#riciclabilita", DATI),
    "foto": ("Foto dell’etichetta", S + "/images", FOTO),
    "pubblica": ("Controlla e pubblica", S + "/review", "puoi pubblicare"),
}


def aperta(page, href: str, testo: str) -> None:
    """Il testo della pagina e, se l'indirizzo porta a una sezione, solo quella sezione in vista."""
    expect(testo_pagina(page)).to_contain_text(testo, use_inner_text=True, ignore_case=True)
    sezione = href.partition("#")[2]
    if sezione:
        expect(page.locator(f"#{sezione}")).to_be_visible()
        for altra in set(SEZIONI) - {sezione}:
            expect(page.locator(f"#{altra}")).to_be_hidden()


# ------------------------------------------------------------------ cruscotto


@pytest.mark.parametrize("passo", list(PASSI))
def prova_passo_del_primo_vino(nav, cantina, al_passo, passo):  # noqa: F811
    dati, page = al_passo(passo), nav.page
    etichetta, href, testo = PASSI[passo]
    href, fatti = href.format(**dati), list(PASSI).index(passo)
    entra(nav, cantina)
    page.goto("/app/dashboard")
    expect(page.locator(".firstWineStep.done")).to_have_count(fatti)
    expect(page.locator(".firstWineStep.current")).to_contain_text("Da fare adesso")
    with nav.controllo("/app/dashboard", etichetta, f"passo da fare: si apre {href}", destinazione="{href}"):
        page.locator(".firstWineStep.current").get_by_role("link", name=etichetta, exact=True).click()
        expect(page).to_have_url(arrivo(href))
        aperta(page, href, testo)
    page.go_back()
    expect(testo_pagina(page)).to_contain_text(PRIMO_VINO)
    with nav.controllo("/app/dashboard", f"Continua: {etichetta}", f"il pulsante grande porta allo stesso passo: {href}", destinazione="{cta_href}"):
        page.get_by_role("link", name=f"Continua: {etichetta}", exact=True).click()
        expect(page).to_have_url(arrivo(href))
        aperta(page, href, testo)


def prova_passo_con_sessione_scaduta(nav, db, cantina, al_passo):  # noqa: F811
    dati, page = al_passo("nutrizione"), nav.page
    entra(nav, cantina)
    page.goto("/app/dashboard")
    with nav.controllo("/app/dashboard", "Continua: Valori nutrizionali", "sessione scaduta: lo spiega e dopo l'accesso si torna a quel vino"):
        chiudi_sessioni(db, cantina)
        page.get_by_role("link", name="Continua: Valori nutrizionali", exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        sessione_scaduta(page)
        rientra(page, cantina)
        expect(page).to_have_url(re.compile(f"/app/wine/{dati['w']}/compliance"))
        expect(testo_pagina(page)).to_contain_text(DATI)


@pytest.mark.parametrize("stato,etichetta,href,testo", [
    ("ingredienti", "Completa i dati obbligatori", S + "/compliance", DATI),
    ("foto", "Carica la foto dell’etichetta", S + "/images", FOTO),
    ("pubblica", "Pubblica pagina ufficiale", S + "/review", "puoi pubblicare"),
    ("pubblicato", "Crea un nuovo lotto", "/app/new-wine", NUOVO_LOTTO),
], ids=["dati", "foto", "pubblica", "pronto"])
def prova_consiglio_del_cruscotto(nav, cantina, al_passo, prepara, stato, etichetta, href, testo):  # noqa: F811
    dati, page = prepara(stato) if stato == "pubblicato" else al_passo(stato), nav.page
    href = href.format(**dati)
    entra(nav, cantina)
    page.goto("/app/dashboard?view=full")
    consiglio = page.locator(".dashboardNextStep")
    with nav.controllo("/app/dashboard", etichetta, f"consiglio per questo stato: si apre {href}", destinazione="{next_href}"):
        expect(consiglio.locator("b")).to_have_text(etichetta)
        consiglio.get_by_role("link", name=etichetta, exact=True).click()
        expect(page).to_have_url(arrivo(href))
        aperta(page, href, testo)
    with nav.controllo("/app/dashboard", "tasto Indietro", "si ritrova il cruscotto con lo stesso consiglio"):
        page.go_back()
        expect(testo_pagina(page)).to_contain_text(CRUSCOTTO)
        expect(consiglio.locator("b")).to_have_text(etichetta)


def prova_scheda_del_cruscotto(nav, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    entra(nav, cantina)
    page.goto("/app/dashboard?view=full")
    scheda = page.locator(f"#wine-{dati['w']}")
    with nav.controllo("/app/dashboard", "location", "un clic nella scheda apre quel vino, Indietro riporta al cruscotto",
                       destinazione="/app/wine/{wine_id}"):
        scheda.locator("h2").click()
        expect(page).to_have_url(f"{BASE}/app/wine/{dati['w']}")
        expect(testo_pagina(page)).to_contain_text(SCHEDA)
        page.go_back()
        expect(scheda).to_be_visible()
    with nav.controllo("/app/dashboard", "riquadro dei controlli", "un clic vicino ai pulsanti non fa cambiare pagina"):
        scheda.locator(".dashboardChecks").first.click(position={"x": 2, "y": 2})
        page.wait_for_timeout(400)
        expect(page).to_have_url(f"{BASE}/app/dashboard?view=full")


# ------------------------------------------------------------------ Centro Moduli


def prova_riquadro_del_vino(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/start")
    riquadro = page.locator('form[action="/app/start/select"] button[name=mode][value=dashboard]')
    nome = " ".join(riquadro.inner_text().split())
    expect(riquadro).to_contain_text("QR vino")
    with nav.controllo("/app/start", nome, "con la sessione scaduta chiede di entrare di nuovo", destinazione="/app/start/select"):
        chiudi_sessioni(db, cantina)
        riquadro.click()
        expect(page).to_have_url(re.compile("/login"))
        sessione_scaduta(page)
    entra(nav, cantina)
    page.goto("/app/start")
    with nav.controllo("/app/start", nome, "anche con un doppio clic si apre una volta il cruscotto", destinazione="/app/start/select"):
        doppio_invio(page, riquadro, "/app/start/select")
        expect(page).to_have_url(re.compile("/app/dashboard$"))
        expect(testo_pagina(page)).to_contain_text(PRIMO_VINO)
    with nav.controllo("/app/start", "tasto Indietro", "si ritrova il Centro Moduli"):
        page.go_back()
        expect(page.get_by_role("heading", name="Centro Moduli", exact=True)).to_be_visible()


def prova_avviso_senza_crediti(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/start")
    avviso = page.get_by_role("link", name="Crediti e acquisti", exact=True)
    with nav.controllo("/app/start", "avviso crediti finiti", "con 3 QR disponibili l'avviso non c'è"):
        expect(page.locator(".start-balances")).to_contain_text("QR vino 3")
        expect(page.get_by_text("Non hai QR vino disponibili")).to_have_count(0)
    db.execute("DELETE FROM credit_ledger WHERE user_id=%s", (cantina["id"],))
    page.reload()
    with nav.controllo("/app/start", "Crediti e acquisti", "senza QR l'avviso porta alla pagina degli acquisti"):
        expect(page.locator(".start-balances")).to_contain_text("QR vino 0")
        avviso.click()
        expect(page).to_have_url(re.compile("/app/billing$"))
        expect(testo_pagina(page)).to_contain_text(CREDITI)
        expect(testo_pagina(page)).to_contain_text("QR vino disponibili: 0")


# ------------------------------------------------------------------ scheda del vino


def prova_apri_pagina_pubblica(nav, db, cantina, prepara):  # noqa: F811
    dati, page = prepara("pubblicato"), nav.page
    pubblica = f"{BASE}/e/{dati['slug']}"
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}")
    with nav.controllo("/app/wine/…", "Apri pagina pubblica", "in un'altra scheda la pagina che vede chi inquadra il QR"):
        scheda = segui(page, collegamento_a(page, "Apri pagina pubblica", pubblica))
        assert scheda is not page
        expect(scheda).to_have_url(pubblica)
        expect(scheda.get_by_role("heading", level=1)).to_have_text(VINO)
        expect(page).to_have_url(f"{BASE}/app/wine/{dati['w']}")
        scheda.close()
    with nav.controllo("/app/wine/…", "Apri pagina pubblica", "tolto dalla pubblicazione, il pulsante non c'è più"):
        db.execute("UPDATE qr_items SET status='bozza' WHERE id=%s", (vino(db, dati["w"])["qr_item_id"],))
        page.reload()
        expect(testo_pagina(page)).to_contain_text(SCHEDA)
        expect(page.get_by_role("link", name="Apri pagina pubblica", exact=True)).to_have_count(0)


@pytest.mark.parametrize("passo", ["ingredienti", "nutrizione", "imballaggi", "foto"])
def prova_continua_compilazione(nav, cantina, al_passo, passo):  # noqa: F811
    dati, page = al_passo(passo), nav.page
    _, href, testo = PASSI[passo]
    href = href.format(**dati)
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}")
    with nav.controllo("/app/wine/…", "Continua compilazione", f"porta al primo dato che manca: {href}",
                       destinazione="{step_links(wine_id)[workflow['next_step']]}"):
        page.get_by_role("link", name="Continua compilazione", exact=True).first.click()
        expect(page).to_have_url(arrivo(href))
        aperta(page, href, testo)


# ------------------------------------------------------------------ controllo finale

# Le otto voci della dichiarazione nutrizionale, poi le righe attese per ogni stato con la sezione che le corregge.
# La prima riga e' quella a cui porta «Completa i dati».
NUTRIZIONE = [(voce, "nutrizione") for voce in (
    "Energia kJ", "Energia kcal", "Grassi", "Acidi grassi saturi", "Carboidrati", "Zuccheri", "Proteine", "Sale")]
IMBALLAGGI = [("Imballaggi", "riciclabilita")]
RIGHE = {
    "ingredienti": [("Ingredienti", "ingredienti"), ("Allergeni", "ingredienti"), *NUTRIZIONE, *IMBALLAGGI],
    "nutrizione": [*NUTRIZIONE, *IMBALLAGGI],
    "imballaggi": IMBALLAGGI,
}


@pytest.mark.parametrize("stato", list(RIGHE))
def prova_righe_del_controllo_finale(nav, cantina, al_passo, stato):  # noqa: F811
    dati, page = al_passo(stato), nav.page
    casa = f"/app/wine/{dati['w']}/review"
    entra(nav, cantina)
    page.goto(casa)
    righe = page.locator("main .card ul a[href*='/compliance']")
    presenti = [" ".join(t.split()) for t in righe.all_inner_texts()]
    assert [r for r, _ in RIGHE[stato]] == [p for p in presenti if " — " not in p], presenti
    expect(page.get_by_role("button", name="Pubblica etichetta")).to_have_count(0)
    with Errori() as errori:
        for etichetta, sezione in RIGHE[stato]:
            href = f"/app/wine/{dati['w']}/compliance#{sezione}"
            with errori.voce(etichetta), nav.controllo("/app/wine/…/review", etichetta, f"si apre la sezione che lo corregge: {sezione}",
                                                       destinazione="{links[item['step']]}"):
                page.goto(casa)
                righe.filter(has_text=re.compile(f"^{etichetta}$")).click()
                expect(page).to_have_url(arrivo(href))
                aperta(page, href, DATI)
        primo = f"/app/wine/{dati['w']}/compliance#{RIGHE[stato][0][1]}"
        with errori.voce("Completa i dati"), nav.controllo("/app/wine/…/review", "Completa i dati", f"porta al primo dato che manca: {primo}",
                                                           destinazione="{step_links(wine_id)[problems[0]['step']]}"):
            page.goto(casa)
            page.get_by_role("link", name="Completa i dati", exact=True).first.click()
            expect(page).to_have_url(arrivo(primo))
            aperta(page, primo, DATI)


def prova_avvisi_del_controllo_finale(nav, db, cantina, prepara):  # noqa: F811
    """Gli avvisi con la spiegazione portano alla sezione giusta e non impediscono di pubblicare."""
    dati, page = prepara("completo"), nav.page
    casa = f"/app/wine/{dati['w']}/review"
    db.execute("UPDATE wine_nutrition SET energy_kcal=82 WHERE wine_id=%s", (dati["w"],))  # poco coerente con 312 kJ
    entra(nav, cantina)
    page.goto(casa)
    riga = page.locator("main .card ul a", has_text=" — ")
    expect(riga).to_have_count(1)
    testo = " ".join(riga.inner_text().split())
    expect(page.get_by_role("button", name="Pubblica etichetta")).not_to_have_count(0)
    with nav.controllo("/app/wine/…/review", testo, "avviso spiegato: si apre la sezione dei valori nutrizionali", destinazione="{links[item['step']]}"):
        riga.click()
        expect(page).to_have_url(arrivo(f"/app/wine/{dati['w']}/compliance#nutrizione"))
        aperta(page, f"/app/wine/{dati['w']}/compliance#nutrizione", DATI)
    with nav.controllo("/app/wine/…/review", "avviso corretto", "dopo la correzione l'avviso sparisce"):
        page.locator("#nutrition-energy-kcal").fill("75")
        page.get_by_role("button", name="Salva", exact=True).click()
        expect(page.get_by_text("Dati salvati correttamente")).to_be_visible()
        page.goto(casa)
        expect(page.get_by_role("heading", name=CONTROLLO)).to_be_visible()
        expect(page.locator("main .card ul a")).to_have_count(0)


def prova_scheda_con_la_spunta(nav, db, cantina, al_passo):  # noqa: F811
    """La linguetta mostra la spunta solo dopo che quei dati sono salvati davvero."""
    dati, page = al_passo("nutrizione"), nav.page
    casa = f"/app/wine/{dati['w']}/compliance"
    entra(nav, cantina)
    page.goto(casa)
    linguetta = page.locator("[data-tab=nutrition]")
    expect(linguetta).to_have_text("2Valori nutrizionali")
    expect(page.locator("[data-tab=ingredients]")).to_have_text("✓Ingredienti e allergeni")
    compila_nutrizione(page)
    page.get_by_role("button", name="Salva", exact=True).click()
    expect(page.get_by_text("Dati salvati correttamente")).to_be_visible()
    riga = db.execute("SELECT energy_kj, energy_kcal FROM wine_nutrition WHERE wine_id=%s", (dati["w"],)).fetchone()
    assert (int(riga["energy_kj"]), int(riga["energy_kcal"])) == (312, 75)
    page.goto(casa)
    expect(linguetta).to_have_text("✓Valori nutrizionali")
    nome = " ".join(linguetta.inner_text().split())
    with nav.controllo("/app/wine/…/compliance", nome, "la linguetta completata apre la sua sezione con i valori salvati"):
        linguetta.click()
        expect(linguetta).to_have_attribute("aria-selected", "true")
        expect(page.locator("#nutrition-energy-kj")).to_be_visible()
        expect(page.locator("#nutrition-energy-kj")).to_have_value("312")
        expect(page.locator("#ingredienti")).to_be_hidden()


# ------------------------------------------------------------------ foto


def prova_continua_se_lo_script_non_parte(nav, db, cantina, prepara):  # noqa: F811
    """«Continua» si vede solo quando lo script della pagina non parte: qui alla risposta vera si toglie quello script."""
    dati, page = prepara("bozza"), nav.page
    casa, tolti = f"/app/wine/{dati['w']}/images", []

    def senza_script(rotta):
        risposta = rotta.fetch()
        corpo = re.sub(r"<script>(?:(?!</script>).)*data-images-continue(?:(?!</script>).)*</script>",
                       lambda trovato: tolti.append(trovato) or "", risposta.text(), flags=re.S)
        rotta.fulfill(response=risposta, body=corpo)

    entra(nav, cantina)
    page.route(BASE + casa, senza_script)
    page.goto(casa)
    assert len(tolti) == 1
    expect(page.get_by_text("«Continua» non salva le foto")).to_be_visible()
    with nav.controllo("/app/wine/…/images", "Continua", "va al controllo finale e, come avvisa la pagina, non salva la foto scelta"):
        page.locator("#image-upload-front").set_input_files({"name": "fronte.png", "mimeType": "image/png", "buffer": b"foto scelta ma non caricata"})
        page.get_by_role("link", name="Continua", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/wine/{dati['w']}/review")
        expect(page.get_by_role("heading", name=CONTROLLO)).to_be_visible()
        assert db.execute("SELECT count(*) AS n FROM wine_assets WHERE wine_id=%s", (dati["w"],)).fetchone()["n"] == 0
