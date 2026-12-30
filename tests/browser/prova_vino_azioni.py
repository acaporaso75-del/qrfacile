"""Area vino: i pulsanti che salvano, pubblicano, eliminano e scaricano, con il loro effetto."""
from __future__ import annotations

import io
import json
import re

import pytest
from aiuti_etichette import (  # noqa: F401 - prepara e' una fixture condivisa
    AREA_STUDIO, CRUSCOTTO, DATI, MENU, NUOVO_LINK, PRIMO_VINO, SCHEDA, Errori, assegnato, collega, collegamento_a, entra, prepara,
    segui, testo_pagina,
)
from ambiente import BASE, VINO
from PIL import Image
from playwright.sync_api import expect
from prova_primo_qr import sezione
from strumenti import leggi_qr, scarica, vino

pytestmark = pytest.mark.area("vino_azioni")


def ingredienti(db, wine_id):
    return [r["name"] for r in db.execute(
        """SELECT m.name FROM wine_ingredients w JOIN ingredients_master m ON m.id=w.ingredient_id
           WHERE w.wine_id=%s ORDER BY w.position""", (wine_id,))]


# ------------------------------------------------------------------ cruscotto e menu


def prova_gestione_grafica_dal_cruscotto(nav, db, cantina, nuovo_studio, prepara):  # noqa: F811
    dati, studio, page = prepara("bozza"), nuovo_studio(), nav.page
    collega(db, cantina, studio)
    entra(nav, cantina)
    page.goto("/app/dashboard")
    scelta = page.get_by_label("Gestione grafica")
    with nav.controllo("/app/dashboard", "Salva", "lo studio scelto riceve l'etichetta e il cruscotto lo mostra"):
        scelta.select_option(label=studio["nome"])
        page.get_by_role("button", name="Salva", exact=True).click()
        expect(page.locator(".dashboardManagementText")).to_contain_text(studio["nome"])
        expect(scelta).to_have_value(f"studio:{studio['id']}")
        assert assegnato(db, dati["l"]) == (studio["id"], True, False)
    with nav.controllo("/app/dashboard", "Salva", "con «Gestisco io» l'assegnazione viene tolta"):
        scelta.select_option("self")
        page.get_by_role("button", name="Salva", exact=True).click()
        expect(page.locator(".dashboardManagementText")).to_contain_text("Gestisco io")
        assert assegnato(db, dati["l"]) is None
    with nav.controllo("/app/dashboard", "Salva", "con «Invita nuovo Studio» si apre il modulo di invito"):
        scelta.select_option("invite")
        page.get_by_role("button", name="Salva", exact=True).click()
        expect(page).to_have_url(re.compile("/app/winery/settings.*#invite-studio$"))
        expect(page.get_by_label("Email studio", exact=True)).to_be_in_viewport()


@pytest.mark.parametrize("pagina,pulsante", [("/app/dashboard", "Pubblica pagina ufficiale"), ("/app/wine/…", "Pubblica")],
                         ids=["cruscotto", "scheda"])
def prova_pubblicazione(nav, db, cantina, prepara, pagina, pulsante):  # noqa: F811
    dati, page = prepara("foto"), nav.page
    partenza = "/app/dashboard" if pagina == "/app/dashboard" else f"/app/wine/{dati['w']}"
    entra(nav, cantina)
    page.goto(partenza)
    with nav.controllo(pagina, pulsante, "con la sessione scaduta lo spiega e il vino resta bozza"):
        db.execute("DELETE FROM sessions WHERE user_id=%s", (cantina["id"],))
        page.get_by_role("button", name=pulsante, exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        expect(page.get_by_text("La sessione è scaduta. Accedi di nuovo.")).to_be_visible()
        assert vino(db, dati["w"])["status"] == "bozza"
    entra(nav, cantina)
    page.goto(partenza)
    with nav.controllo(pagina, pulsante, "vino pubblicato, conferma a schermo e pagina visibile a tutti"):
        page.get_by_role("button", name=pulsante, exact=True).click()
        expect(page).to_have_url(re.compile(f"/app/wine/{dati['w']}/complete"))
        expect(page.get_by_text("Etichetta pubblicata correttamente")).to_be_visible()
        assert vino(db, dati["w"])["status"] == "attiva"
        fuori = nav.nuovo_contesto().new_page()
        fuori.goto(f"/e/{dati['slug']}")
        expect(fuori.get_by_role("heading", level=1)).to_have_text(VINO)
    with nav.controllo(pagina, pulsante, "tornando indietro e ricaricando non si offre di pubblicare di nuovo"):
        page.go_back()
        page.reload()
        expect(testo_pagina(page)).to_contain_text(VINO)
        expect(page.get_by_role("button", name=pulsante, exact=True)).to_have_count(0)


def prova_ricerca_nel_cruscotto(nav, db, cantina, prepara):  # noqa: F811
    prepara("pubblicato")
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/dashboard")
    for cercato, trovati in (("falanghina", 1), ("L01", 1), ("nome che non esiste", 0), ("", 1)):
        with nav.controllo("/app/dashboard", "Cerca", f"«{cercato or 'tutto'}»: vini trovati {trovati}"):
            page.get_by_label("Cerca per nome del vino, lotto o codice pagina").fill(cercato)
            page.get_by_role("button", name="Cerca", exact=True).click()
            expect(page).to_have_url(re.compile(r"/app/dashboard\?q="))
            expect(page.locator("article.dashboardWineCard")).to_have_count(trovati)
            expect(page.get_by_text("Nessun risultato per la ricerca")).to_have_count(0 if trovati else 1)


def prova_clic_sulla_scheda_del_cruscotto(nav, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    entra(nav, cantina)
    page.goto("/app/dashboard")
    with nav.controllo("/app/dashboard", "scheda del vino", "un clic sul nome apre la scheda di quel vino"):
        page.locator(f"#wine-{dati['w']} h2").click()
        expect(page).to_have_url(re.compile(f"/app/wine/{dati['w']}$"))
        expect(testo_pagina(page)).to_contain_text(SCHEDA)


@pytest.mark.parametrize("modulo,arrivo,testo", [
    ("dashboard", "/app/dashboard", PRIMO_VINO), ("qr_link", "/app/new-external", NUOVO_LINK),
])
def prova_scelta_del_modulo(nav, cantina, modulo, arrivo, testo):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/start")
    riquadro = page.locator(f"button[name=mode][value={modulo}]")
    with nav.controllo("/app/start", " ".join(riquadro.inner_text().split()), f"si apre {arrivo}"):
        riquadro.click()
        expect(page).to_have_url(re.compile(arrivo + "$"))
        expect(testo_pagina(page)).to_contain_text(testo, use_inner_text=True, ignore_case=True)
    with nav.controllo("/app/start", "moduli non attivi", "non si possono premere"):
        page.goto("/app/start")
        expect(page.get_by_role("heading", name="In arrivo", exact=True)).to_be_visible()
        spenti = page.locator("#in-arrivo + .start-grid button.start-tile")
        expect(spenti).not_to_have_count(0)
        for spento in spenti.all():
            expect(spento).to_be_disabled()


@pytest.mark.parametrize("modulo,arrivo,testo", [
    ("studio_area", "/studio", AREA_STUDIO), ("studio_comm", "/studio/commissions", "Riepilogo Commissioni"),
])
def prova_scelta_dello_studio(nav, db, nuovo_studio, modulo, arrivo, testo):
    page = nav.page
    # La tabella delle commissioni non e' nelle migrazioni del repository: qui ha le colonne che l'app legge.
    db.execute("""CREATE TABLE IF NOT EXISTS commission_ledger (
        id BIGSERIAL PRIMARY KEY, studio_user_id BIGINT NOT NULL REFERENCES users(id), amount_eur NUMERIC NOT NULL, status TEXT NOT NULL)""")
    entra(nav, nuovo_studio())
    page.goto("/app/start")
    riquadro = page.locator(f"button[name=mode][value={modulo}]")
    with nav.controllo("/app/start", " ".join(riquadro.inner_text().split()), f"si apre {arrivo}", "studio"):
        riquadro.click()
        expect(page).to_have_url(re.compile(arrivo + "$"))
        expect(testo_pagina(page)).to_contain_text(testo, use_inner_text=True, ignore_case=True)


# ------------------------------------------------------------------ dati obbligatori


def prova_sposta_giu(nav, db, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    db.execute("""INSERT INTO wine_ingredients (wine_id, ingredient_id, position)
                  SELECT %s, id, row_number() OVER (ORDER BY id) FROM ingredients_master WHERE name IN ('Uva','Anidride solforosa')""", (dati["w"],))
    assert ingredienti(db, dati["w"]) == ["Uva", "Anidride solforosa"]
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/compliance")
    with nav.controllo("/app/wine/…/compliance", "Sposta giù Uva", "l'uva passa al secondo posto e lì resta dopo aver ricaricato"):
        page.get_by_role("button", name="Sposta giù Uva").click()
        expect(page.get_by_text("Ordine aggiornato")).to_be_visible()
        assert ingredienti(db, dati["w"]) == ["Anidride solforosa", "Uva"]
        page.goto(f"/app/wine/{dati['w']}/compliance")
        expect(page.locator("ol .complianceChip").first).to_have_text("Anidride solforosa")


def prova_calcola_i_valori(nav, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/compliance")
    sezione(page, "nutrition")
    risultato, gradi = page.locator("[data-est-result]"), page.get_by_label("Gradazione alcolica (% vol)*")
    for valore in ("", "abc", "99", "-3"):
        with nav.controllo("/app/wine/…/compliance", "Calcola", f"gradazione «{valore or 'vuota'}»: spiega che cosa manca e non propone valori"):
            gradi.fill(valore)
            page.get_by_role("button", name="Calcola", exact=True).click()
            expect(risultato).to_contain_text("Inserisci almeno la gradazione")
            expect(page.get_by_role("button", name="Usa questi valori")).to_be_hidden()
    with nav.controllo("/app/wine/…/compliance", "Calcola", "13,5 gradi e 2 g/l: 312 kJ / 75 kcal"):
        gradi.fill("13,5")
        page.get_by_label("Zuccheri residui (g/l)*").fill("2")
        page.get_by_role("button", name="Calcola", exact=True).click()
        expect(risultato).to_contain_text("312 kJ / 75 kcal")
        expect(page.get_by_role("button", name="Usa questi valori")).to_be_visible()


def prova_sezioni_dei_dati(nav, cantina, prepara):  # noqa: F811
    dati, page = prepara("completo"), nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/compliance")
    riquadri = {"nutrition": "#nutrizione", "recycling": "#riciclabilita", "more": "#altre-opzioni", "ingredients": "#ingredienti"}
    with Errori() as errori:
        for chiave, riquadro in riquadri.items():
            scheda = page.locator(f"[data-tab={chiave}]")
            testo = " ".join(scheda.inner_text().split())
            with errori.voce(testo), nav.controllo("/app/wine/…/compliance", testo, "si vede solo questa sezione"):
                scheda.click()
                expect(page.locator(riquadro)).to_be_visible()
                for altro in set(riquadri.values()) - {riquadro}:
                    expect(page.locator(altro)).to_be_hidden()


def prova_ultima_sezione_dei_dati(nav, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    entra(nav, cantina)
    with Errori() as errori:
        for elemento, href, testo in (
            ("Apri anteprima", f"/preview/{dati['slug']}", "QR definitivo"), ("Vai alla pubblicazione", f"/app/wine/{dati['w']}", SCHEDA),
        ):
            with errori.voce(elemento), nav.controllo("/app/wine/…/compliance", elemento, f"si apre {href}"):
                page.goto(f"/app/wine/{dati['w']}/compliance")
                sezione(page, "more")
                scheda = segui(page, collegamento_a(page, elemento, href))
                expect(scheda).to_have_url(BASE + href)
                expect(testo_pagina(scheda)).to_contain_text(testo, use_inner_text=True, ignore_case=True)


@pytest.mark.parametrize("scritto,uguale", [("0,5", True), ("0.50", True), ("0,6", False)], ids=["virgola", "zero-finale", "diverso"])
def prova_virgola_e_punto_sono_lo_stesso_numero(nav, db, cantina, prepara, scritto, uguale):  # noqa: F811
    """Il testo rimasto nella scheda e' confrontato con il numero salvato, non con come e' scritto."""
    dati, page = prepara("bozza"), nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/compliance")
    sezione(page, "nutrition")
    page.locator("#nutrition-salt").fill(scritto)
    db.execute("INSERT INTO wine_nutrition (wine_id, energy_kj, energy_kcal, salt) VALUES (%s,312,75,0.5)", (dati["w"],))
    with nav.controllo("/app/wine/…/compliance", "ricarica", "0,5 e 0.5 non sono un conflitto; un numero diverso sì"):
        page.reload()
        expect(page.locator("#nutrition-salt")).to_have_value("0.5")
        if uguale:
            expect(page.get_by_text("cambiato altrove")).to_have_count(0)
        else:
            expect(page.get_by_text("valore cambiato altrove")).to_be_visible()
        expect(page.get_by_text("Tutte le modifiche sono salvate.")).to_have_count(1 if uguale else 0)


# ------------------------------------------------------------------ foto, controllo, fine


def prova_elimina_la_foto(nav, db, app, cantina, prepara):  # noqa: F811
    dati, page = prepara("foto"), nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/images")
    with nav.controllo("/app/wine/…/images", "Elimina", "chiede conferma, toglie la foto dalla pagina, dal database e dal disco"):
        page.get_by_role("button", name="Elimina", exact=True).click()
        expect(page.get_by_text("Foto eliminata.")).to_be_visible()
        assert [f[0] for f in nav.finestre] == ["confirm"] and "Fronte" in nav.finestre[0][1]
        expect(page.locator(".imagesPreviewBox img")).to_have_count(0)
        expect(page.get_by_role("button", name="Elimina", exact=True)).to_have_count(0)
        assert db.execute("SELECT 1 FROM wine_assets WHERE wine_id=%s", (dati["w"],)).fetchone() is None
        assert not list((app / f"wine_assets/{dati['w']}/front").glob("*"))


def prova_anteprima_da_telefono(nav, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/review")
    with nav.controllo("/app/wine/…/review", "Mobile", "l'anteprima si stringe alla larghezza di un telefono e mostra il vino"):
        page.get_by_role("button", name="Mobile", exact=True).click()
        expect(page.locator("[data-preview-frame-wrap]")).to_have_css("max-width", "390px")
        expect(page.frame_locator("iframe").get_by_role("heading", level=1)).to_have_text(VINO)


def prova_visualizza_qr(nav, cantina, prepara):  # noqa: F811
    dati, page = prepara("pubblicato"), nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/complete")
    with nav.controllo("/app/wine/…/complete", "Visualizza QR", "si apre l'immagine del QR che porta a questo vino"):
        scheda = segui(page, collegamento_a(page, "Visualizza QR", f"/app/wine/{dati['w']}/export/preview.png"))
        immagine = nav.contesto.request.get(scheda.url)
        assert immagine.headers["content-type"] == "image/png"
        assert leggi_qr(Image.open(io.BytesIO(immagine.body()))) == f"{BASE}/e/{dati['slug']}"


def prova_storico_delle_verifiche(nav, db, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/compliance-replays")
    expect(page.get_by_text("Non sono ancora presenti verifiche storiche.")).to_be_visible()
    with nav.controllo("/app/wine/…/compliance-replays", "Salva verifica corrente nello storico", "verifica archiviata, integra e non pubblicabile"):
        page.get_by_role("button", name="Salva verifica corrente nello storico").click()
        expect(page.get_by_text("Verifica salvata nello storico")).to_be_visible()
        righe = db.execute("SELECT replay_id::text AS id, publishable, reason FROM wine_compliance_replays WHERE wine_id=%s", (dati["w"],)).fetchall()
        assert [(r["publishable"], r["reason"]) for r in righe] == [(False, "manual")]
        integra = page.locator(".rpTable tbody td").nth(4)
        expect(integra).to_have_text("Integra")
        expect(integra).to_be_visible()
    codice = righe[0]["id"]
    with nav.controllo("/app/wine/…/compliance-replays", "Esporta JSON", "file JSON valido di questa verifica"):
        nome, dati_file = scarica(page, collegamento_a(page, "Esporta JSON", f"/api/compliance-replays/{codice}/download"))
        assert nome == f"compliance-replay-{codice}.json"
        contenuto = json.loads(dati_file)
        assert contenuto["replay_id"] == codice and contenuto["wine_id"] == dati["w"]
    with nav.controllo("/app/wine/…/compliance-replays", "Apri dettaglio", "si apre l'esito archiviato, dichiarato integro"):
        collegamento_a(page, "Apri dettaglio", f"/app/compliance-replays/{codice}").click()
        expect(page).to_have_url(re.compile(codice + "$"))
        expect(testo_pagina(page)).to_contain_text("Dettaglio verifica di conformità")
        expect(testo_pagina(page)).to_contain_text("Integrità: Integra")


def prova_ritorno_ai_dati_dal_cruscotto(nav, cantina, prepara):  # noqa: F811
    """Tasto Indietro sul percorso principale: cruscotto, dati, foto e ritorno."""
    dati, page = prepara("bozza"), nav.page
    entra(nav, cantina)
    page.goto("/app/dashboard?view=full")
    collegamento_a(page, "Dati obbligatori", f"/app/wine/{dati['w']}/compliance").click()
    expect(page).to_have_url(re.compile("/compliance$"))
    with nav.controllo("/app/wine/…/compliance", "Indietro", "si va alle foto e il tasto Indietro riporta a dati e cruscotto"):
        collegamento_a(page, "Indietro", f"/app/wine/{dati['w']}/images").click()
        expect(page).to_have_url(re.compile("/images$"))
        page.go_back()
        expect(testo_pagina(page)).to_contain_text(DATI)
        page.go_back()
        expect(testo_pagina(page)).to_contain_text(CRUSCOTTO)
        collegamento_a(page, "Menu", "/app/start").click()
        expect(testo_pagina(page)).to_contain_text(MENU)
