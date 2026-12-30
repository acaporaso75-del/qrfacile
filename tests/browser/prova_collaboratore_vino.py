"""Area collaboratore, vino affidato: ogni link, i dati obbligatori, le foto, il controllo e la sola vista."""
from __future__ import annotations

import json
import re

import pytest
from aiuti_collaboratore import (  # noqa: F401 - fixture comprese
    RUOLO, aperta, collaboratore, collega_persona, crea_lotto, incarico, nuovo_collaboratore, rifiutata, scade,
)
from aiuti_etichette import (  # noqa: F401 - prepara e' una fixture condivisa
    ANTEPRIMA, AREA_STUDIO, CONTROLLO, CREDITI, CRUSCOTTO, DATI, EXPORT, FINE, FOTO, MENU, NUOVO_LINK,
    NUOVO_LOTTO, NUOVO_VINO, PIANO, REPORT, RICERCA, RIGA_NUTRIZIONE, SCHEDA, STORICO, STORICO_VERIFICHE, Errori, arrivo, collegamento_a, entra, prepara,
    segui, testo_pagina,
)
from ambiente import BASE, VINO
from playwright.sync_api import expect
from prova_etichette import tabella_storico  # noqa: F401 - fixture automatica
from prova_primo_qr import carica, compila_nutrizione, compila_riciclo, figura, sezione
from strumenti import scarica, vino

pytestmark = pytest.mark.area("collaboratore_vino")
S, L = "/app/wine/{w}", "/app/label/{l}"
MIO = "Il tuo accesso"
# Chi può solo guardare: titoli delle due pagine e spiegazione.
DATI_VISTA, FOTO_VISTA = "Qui trovi ingredienti, allergeni", "Qui trovi le immagini dell’etichetta"
SOLO_GUARDARE = "Qui puoi solo guardare: se vuoi modificare, chiedi alla {nome} il permesso di modifica."

# caso: (stato, indirizzo, pagina nel registro, [(testo del link, destinazione, testo atteso, arrivo se diverso)])
CASI = {
    "cruscotto": ("bozza", "/app/dashboard", "/app/dashboard", [
        ("Completa i dati obbligatori", S + "/compliance", DATI, ""), ("Immagini", S + "?tab=images", FOTO, S + "/images"),
        ("Anteprima della pagina", "/preview/{slug}", ANTEPRIMA, ""), ("Dati obbligatori", S + "/compliance", DATI, ""),
        ("Esportazione QR", S + "?tab=export", EXPORT, S + "/export"), ("Pubblicazione e QR", S, SCHEDA, ""),
        ("Nuovo vino", "/app/new-wine-master", NUOVO_VINO, ""), ("Nuovo lotto", "/app/new-wine", NUOVO_LOTTO, ""),
        ("QR Link", "/app/new-external", NUOVO_LINK, ""), ("Crediti", "/app/billing", CREDITI, ""), ("Menu", "/app/start", MENU, ""),
        ("Ricerca avanzata", "/app/labels/search", RICERCA, ""), ("Azzera", "/app/dashboard", CRUSCOTTO, ""),
    ]),
    "cruscotto-senza-risultati": ("bozza", "/app/dashboard?q=inesistente", "/app/dashboard", [
        ("Crea nuovo vino", "/app/new-wine-master", NUOVO_VINO, ""), ("Azzera ricerca", "/app/dashboard", CRUSCOTTO, ""),
    ]),
    "cruscotto-senza-foto": ("completo", "/app/dashboard", "/app/dashboard", [("Carica la foto dell’etichetta", S + "/images", FOTO, "")]),
    "cruscotto-pronto": ("foto", "/app/dashboard", "/app/dashboard", [("Controllo finale", S + "/review", CONTROLLO, "")]),
    "cruscotto-pubblicato": ("pubblicato", "/app/dashboard", "/app/dashboard", [("Apri pagina pubblica", "/e/{slug}", VINO, "")]),
    "nuova-etichetta": ("bozza", "/app/new-label", "/app/new-label", [
        ("Menu", "/app/start", MENU, ""), ("Dashboard", "/app/dashboard", CRUSCOTTO, ""),
        ("Ricerca avanzata", "/app/labels/search", RICERCA, ""), ("Vai alla ricerca", "/app/labels/search", RICERCA, ""),
    ]),
    "nuovo-lotto": ("bozza", "/app/new-wine", "/app/new-wine", [
        ("Menu", "/app/start", MENU, ""), ("Dashboard", "/app/dashboard", CRUSCOTTO, ""),
        ("Nuovo vino", "/app/new-wine-master", NUOVO_VINO, ""), ("Acquisti", "/app/billing", CREDITI, ""),
        ("Aggiungilo qui", "/app/new-wine-master", NUOVO_VINO, ""), ("Torna alla dashboard", "/app/dashboard", CRUSCOTTO, ""),
    ]),
    "nuovo-vino": ("bozza", "/app/new-wine-master", "/app/new-wine-master", [
        ("Menu", "/app/start", MENU, ""), ("Dashboard", "/app/dashboard", CRUSCOTTO, ""),
        ("Crea subito un lotto", "/app/new-wine?winery_id={cantina_id}", NUOVO_LOTTO, ""),
    ]),
    "scheda": ("bozza", S, "/app/wine/…", [
        ("Piano di correzione", S + "/compliance-advisor", PIANO, ""), ("Storico verifiche", S + "/compliance-replays", STORICO_VERIFICHE, ""),
        ("Report di conformità", S + "/compliance-report", REPORT, ""), ("Gestisci", S + "/images", FOTO, ""), ("Menu", "/app/start", MENU, ""),
        ("Dashboard", "/app/dashboard", CRUSCOTTO, ""), ("Ricerca avanzata", "/app/labels/search", RICERCA, ""),
        ("Continua compilazione", S + "/compliance#ingredienti", DATI, ""), ("Apri anteprima", "/preview/{slug}", ANTEPRIMA, ""),
        ("Scarica QR", S + "/export", EXPORT, ""), ("Apri", L, "Etichetta #{l}", ""),
    ]),
    "scheda-pronta": ("foto", S, "/app/wine/…", [("Vai al controllo finale", S + "/review", CONTROLLO, "")]),
    "scheda-pubblicata": ("pubblicato", S, "/app/wine/…", [
        ("Scarica QR", S + "/export", EXPORT, ""), ("Apri pagina pubblica", BASE + "/e/{slug}", VINO, ""), ("Vedi etichetta pubblica", "/e/{slug}", VINO, ""),
    ]),
    "dati": ("bozza", S + "/compliance", "/app/wine/…/compliance", [
        ("Scheda vino", S, SCHEDA, ""), ("Dashboard", "/app/dashboard", CRUSCOTTO, ""), ("Indietro", S + "/images", FOTO, ""),
    ]),
    "foto": ("bozza", S + "/images", "/app/wine/…/images", [
        ("Scheda vino", S, SCHEDA, ""), ("Dashboard", "/app/dashboard", CRUSCOTTO, ""), ("Riepilogo", S, SCHEDA, ""),
        ("Immagini", S + "/images", FOTO, ""), ("Dati obbligatori", S + "/compliance", DATI, ""), ("Scarica il QR", S + "/export", EXPORT, ""),
        ("Immagini Carica fronte e retro", S + "/images", FOTO, ""),
        ("Dati obbligatori Compila dati obbligatori", S + "/compliance", DATI, ""),
        ("Scarica il QR File pronti per la stampa", S + "/export", EXPORT, ""), ("Indietro", S, SCHEDA, ""),
    ]),
    "piano": ("bozza", S + "/compliance-advisor", "/app/wine/…/compliance-advisor", [
        ("Report di conformità", S + "/compliance-report", REPORT, ""), ("Storico verifiche", S + "/compliance-replays", STORICO_VERIFICHE, ""),
    ]),
    "controllo": ("bozza", S + "/review", "/app/wine/…/review", [
        ("Ingredienti", S + "/compliance#ingredienti", DATI, ""), ("Allergeni", S + "/compliance#ingredienti", DATI, ""),
        (RIGA_NUTRIZIONE, S + "/compliance#nutrizione", "Valori riferiti a 100 ml", ""),
        ("Riciclabilità", S + "/compliance#riciclabilita", "Parti dell’imballaggio", ""), ("Completa i dati", S + "/compliance#ingredienti", DATI, ""),
        ("Torna a correggere", S + "/compliance", DATI, ""), ("Anteprima", S + "/preview", ANTEPRIMA, ""),
        ("Apri anteprima in nuova scheda", S + "/preview", ANTEPRIMA, ""),
    ]),
    "controllo-pubblicato": ("pubblicato", S + "/review", "/app/wine/…/review", [("Continua", S + "/complete", FINE, "")]),
    "fine-bozza": ("bozza", S + "/complete", "/app/wine/…/complete", [("Vai al controllo finale", S + "/review", CONTROLLO, "")]),
    "fine": ("pubblicato", S + "/complete", "/app/wine/…/complete", [
        ("Apri pagina pubblica", "/e/{slug}", VINO, ""), ("Apri anteprima", "/preview/{slug}", ANTEPRIMA, ""),
        ("Torna alla scheda del vino", S, SCHEDA, ""),
    ]),
    "export": ("bozza", S + "/export", "/app/wine/…/export", [("Torna al lotto", S, SCHEDA, ""), ("Dashboard", "/app/dashboard", CRUSCOTTO, "")]),
    "etichetta": ("bozza", L, "/app/label/…", [
        ("← Vino", S, SCHEDA, ""), ("Dashboard", "/app/dashboard", CRUSCOTTO, ""), ("Ricerca", "/app/labels/search", RICERCA, ""),
        ("Immagini", S + "/images", FOTO, ""), ("Dati obbligatori", S + "/compliance", DATI, ""), ("Storico", L + "/history", STORICO, ""),
    ]),
    "etichetta-pubblicata": ("pubblicato", L, "/app/label/…", [("Apri pagina pubblica", "/e/{slug}", VINO, "")]),
    "etichetta-accesso": ("bozza", L + "/acl", "/app/label/…/acl", [("← Etichetta", L, MIO, ""), ("Dashboard", "/app/dashboard", CRUSCOTTO, "")]),
    "etichetta-dati": ("bozza", L + "/compliance", "/app/label/…/compliance", [
        ("← Etichetta", L, MIO, ""), ("Ricerca avanzata", "/app/labels/search", RICERCA, ""),
    ]),
    "etichetta-storico": ("bozza", L + "/history", "/app/label/…/history", [
        ("← Etichetta", L, MIO, ""), ("Ricerca avanzata", "/app/labels/search", RICERCA, ""),
    ]),
    "etichetta-immagine": ("bozza", L + "/image", "/app/label/…/image", [
        ("← Etichetta", L, MIO, ""), ("Vino", S, SCHEDA, ""), ("Ricerca avanzata", "/app/labels/search", RICERCA, ""), ("Torna etichetta", L, MIO, ""),
    ]),
    "accessi": ("bozza", S + "/access-center", "/app/wine/…/access-center", [("Torna al vino", S, SCHEDA, "")]),
    "ricerca": ("bozza", "/app/labels/search", "/app/labels/search", [
        ("Dashboard", "/app/dashboard", CRUSCOTTO, ""), ("Studio", "/studio", AREA_STUDIO, ""), ("Apri vino", S, SCHEDA, ""),
        ("Apri etichetta", L, "Etichetta #{l}", ""),
    ]),
}

# «Nuovo vino» e «Nuovo lotto» ci sono solo per chi ha il permesso di creare; senza, vedi prova_g5_cruscotto.
CON_CREAZIONE = ("cruscotto", "cruscotto-senza-risultati", "nuovo-lotto", "nuovo-vino")


@pytest.mark.parametrize("caso", list(CASI))
def prova_link_del_collaboratore(nav, incarico, cantina, collaboratore, caso):  # noqa: F811
    stato, partenza, pagina, voci = CASI[caso]
    dati, page = {**incarico(stato, crea=caso in CON_CREAZIONE), "cantina_id": cantina["cantina_id"]}, nav.page
    entra(nav, collaboratore)
    with Errori() as errori:
        for elemento, href, testo, verso in voci:
            href, testo, verso = (x.format(**dati) for x in (href, testo, verso))
            with errori.voce(elemento), nav.controllo(pagina, elemento, f"si apre {verso or href} con «{testo}»", RUOLO):
                page.goto(partenza.format(**dati))
                scheda = segui(page, collegamento_a(page, elemento, href, "main" if page.locator("main").count() else "body"))
                expect(scheda).to_have_url(arrivo(href, verso))
                expect(testo_pagina(scheda)).to_contain_text(testo, use_inner_text=True, ignore_case=True)
                if scheda is not page:
                    scheda.close()


def prova_nessun_link_verso_pagine_negate(nav, incarico, collaboratore):  # noqa: F811
    dati, page = incarico("bozza"), nav.page
    entra(nav, collaboratore)
    page.goto(f"/app/wine/{dati['w']}/access-center")
    with nav.controllo("/app/wine/…/access-center", "1. Studi e collaboratori", "non si offre un link che poi viene negato", RUOLO):
        expect(page.locator("main").get_by_role("link", name="Torna al vino", exact=True)).to_be_visible()
        expect(page.locator("main").get_by_role("link", name="1. Studi e collaboratori", exact=True)).to_have_count(0)


# ------------------------------------------------------------------ vino nuovo, ancora senza etichette


def prova_vino_senza_etichette(nav, db, cantina, collaboratore):  # noqa: F811
    page, w = nav.page, crea_lotto(db, cantina, VINO, "N1")
    collega_persona(db, cantina, collaboratore, crea=True)
    entra(nav, collaboratore)
    page.goto(f"/app/wine/{w}/compliance")
    with nav.controllo("/app/wine/…/compliance", "Vedi il dettaglio dei controlli →", "il riquadro si carica e porta al report", RUOLO):
        page.get_by_role("link", name="Vedi il dettaglio dei controlli →", exact=True).click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/compliance-report$"))
        expect(testo_pagina(page)).to_contain_text(REPORT, use_inner_text=True, ignore_case=True)
    with nav.controllo("/app/wine/…", "Report di conformità", "la scheda del vino si apre e porta al report", RUOLO):
        aperta(page.goto(f"/app/wine/{w}"))
        expect(testo_pagina(page)).to_contain_text(SCHEDA, use_inner_text=True, ignore_case=True)
        collegamento_a(page, "Report di conformità", f"/app/wine/{w}/compliance-report").click()
        expect(testo_pagina(page)).to_contain_text(REPORT, use_inner_text=True, ignore_case=True)
    page.goto(f"/app/wine/{w}/compliance")
    compila_nutrizione(page)
    compila_riciclo(page)
    with nav.controllo("/app/wine/…/compliance", "Salva e vai al controllo", "dati salvati e controllo finale aperto", RUOLO):
        sezione(page, "more")
        page.get_by_role("button", name="Salva e vai al controllo", exact=True).click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/review"))
        expect(testo_pagina(page)).to_contain_text(CONTROLLO, use_inner_text=True, ignore_case=True)
        expect(testo_pagina(page)).to_contain_text("312 kJ · 75 kcal")
        expect(page.get_by_role("button", name=re.compile("Pubblica"))).to_have_count(0)
    with nav.controllo("/app/wine/…/review", "Anteprima", "il riquadro mostra il vino e il pulsante apre la stessa pagina", RUOLO):
        expect(page.frame_locator("iframe").get_by_role("heading", level=1)).to_have_text(VINO)
        scheda = segui(page, collegamento_a(page, "Anteprima", f"/app/wine/{w}/preview"))
        expect(testo_pagina(scheda)).to_contain_text(ANTEPRIMA, use_inner_text=True, ignore_case=True)


def prova_vino_senza_etichette_negato(nav, db, cantina, collaboratore):  # noqa: F811
    """Chi non può creare vini per la cantina, o non è collegato, resta fuori come prima."""
    w = crea_lotto(db, cantina, VINO, "N2")
    collega_persona(db, cantina, collaboratore, crea=False)
    nav.ammetti("403")
    with nav.controllo("/app/wine/…", "vino senza etichette", "senza permesso di creare, o senza collegamento, non si apre", RUOLO):
        for persona in (collaboratore, nuovo_collaboratore(db)):
            page = nav.altro_accesso(persona)
            for indirizzo in ("", "/review", "/complete", "/compliance-report", "/compliance"):
                assert page.goto(f"/app/wine/{w}{indirizzo}").status == 403, indirizzo
                expect(page.locator("body")).not_to_contain_text(VINO)
            assert page.request.get(f"/api/wines/{w}/compliance-report").status == 403


# ------------------------------------------------------------------ dati obbligatori


def ingredienti(db, wine_id):
    return [r["name"] for r in db.execute(
        """SELECT m.name FROM wine_ingredients w JOIN ingredients_master m ON m.id=w.ingredient_id
           WHERE w.wine_id=%s ORDER BY w.position""", (wine_id,))]


def allergeni(db, wine_id):
    return db.execute("SELECT count(*) AS n FROM wine_allergens WHERE wine_id=%s", (wine_id,)).fetchone()["n"]


def prova_ingredienti_e_allergeni(nav, db, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("bozza")
    w, pagina = dati["w"], "/app/wine/…/compliance"
    entra(nav, collaboratore)
    page.goto(f"/app/wine/{w}/compliance")
    for cosa in ("ingrediente", "allergene"):
        elemento = f"Aggiungi {cosa}"
        with nav.controllo(pagina, elemento, "campo vuoto: il browser ferma l'invio", RUOLO):
            page.get_by_role("button", name=elemento).click()
            assert page.get_by_role("textbox", name=elemento).evaluate("e => e.validity.valueMissing")
            assert ingredienti(db, w) == [] and allergeni(db, w) == 0
    with nav.controllo(pagina, "Aggiungi ingrediente", "soli spazi: chiede il nome e non salva", RUOLO):
        page.get_by_role("textbox", name="Aggiungi ingrediente").fill("   ")
        page.get_by_role("button", name="Aggiungi ingrediente").click()
        expect(page.get_by_role("alert")).to_contain_text("Scrivi il nome dell’ingrediente.")
        assert ingredienti(db, w) == []
    for nome in ("Uva", "Anidride solforosa"):
        with nav.controllo(pagina, "Aggiungi ingrediente", f"«{nome}» salvato e visibile", RUOLO):
            page.get_by_role("textbox", name="Aggiungi ingrediente").fill(nome)
            page.get_by_role("button", name="Aggiungi ingrediente").click()
            expect(page.locator(".complianceChip", has_text=nome)).to_be_visible()
            assert nome in ingredienti(db, w)
    with nav.controllo(pagina, "Aggiungi allergene", "anche con un doppio clic l'allergene è uno solo", RUOLO):
        page.get_by_role("textbox", name="Aggiungi allergene").fill("Solfiti")
        page.get_by_role("button", name="Aggiungi allergene").dblclick()
        expect(page.locator(".complianceChip", has_text="Solfiti")).to_be_visible()
        page.reload()
        expect(page.locator(".complianceChip", has_text="Solfiti")).to_have_count(1)
        assert allergeni(db, w) == 1
    for elemento, ordine in (("Sposta giù Uva", ["Anidride solforosa", "Uva"]), ("Sposta su Uva", ["Uva", "Anidride solforosa"])):
        with nav.controllo(pagina, elemento, "l'ordine cambia e resta salvato", RUOLO):
            page.get_by_role("button", name=elemento).click()
            expect(page.locator("ol .complianceChip").first).to_have_text(ordine[0])
            assert ingredienti(db, w) == ordine
    with nav.controllo(pagina, "Rimuovi Anidride solforosa", "si toglie solo l'ingrediente scelto", RUOLO):
        page.get_by_role("button", name="Rimuovi Anidride solforosa").click()
        expect(page.get_by_text("Ingrediente rimosso")).to_be_visible()
        assert ingredienti(db, w) == ["Uva"]
    with nav.controllo(pagina, "Rimuovi Solfiti", "si toglie l'allergene scelto", RUOLO):
        page.get_by_role("button", name="Rimuovi Solfiti").click()
        expect(page.get_by_text("Allergene rimosso")).to_be_visible()
        assert allergeni(db, w) == 0 and ingredienti(db, w) == ["Uva"]


def prova_nutrizione_e_imballaggi(nav, db, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("bozza")
    w, pagina = dati["w"], "/app/wine/…/compliance"
    entra(nav, collaboratore)
    page.goto(f"/app/wine/{w}/compliance")
    sezione(page, "nutrition")
    with nav.controllo(pagina, "Calcola", "senza gradazione spiega che cosa manca", RUOLO):
        page.get_by_role("button", name="Calcola", exact=True).click()
        expect(page.locator("[data-est-result]")).to_contain_text("Inserisci almeno la gradazione")
        expect(page.get_by_role("button", name="Usa questi valori")).to_be_hidden()
    with nav.controllo(pagina, "Calcola", "13,5 gradi e 2 g/l: 312 kJ / 75 kcal", RUOLO):
        page.get_by_label("Gradazione alcolica (% vol)*").fill("13,5")
        page.get_by_label("Zuccheri residui (g/l)*").fill("2")
        page.get_by_role("button", name="Calcola", exact=True).click()
        expect(page.locator("[data-est-result]")).to_contain_text("312 kJ / 75 kcal")
    with nav.controllo(pagina, "Usa questi valori", "i valori passano nei campi", RUOLO):
        page.get_by_role("button", name="Usa questi valori").click()
        expect(page.locator("#nutrition-energy-kj")).to_have_value("312")
        expect(page.locator("#nutrition-energy-kcal")).to_have_value("75")
    with nav.controllo(pagina, "Salva", "manca un valore: lo indica e non salva la tabella", RUOLO):
        page.locator("#nutrition-sugars").fill("")
        page.get_by_role("button", name="Salva", exact=True).click()
        expect(page.locator(".note-err[role=alert]")).to_contain_text("Zuccheri")
        assert db.execute("SELECT 1 FROM wine_nutrition WHERE wine_id=%s", (w,)).fetchone() is None
    compila_nutrizione(page)
    compila_riciclo(page)
    with nav.controllo(pagina, "Salva", "nutrizione e imballaggi salvati e riproposti dopo la ricarica", RUOLO):
        page.get_by_role("button", name="Salva", exact=True).click()
        expect(page.get_by_text("Dati salvati correttamente")).to_be_visible()
        valori = db.execute("SELECT energy_kj, energy_kcal FROM wine_nutrition WHERE wine_id=%s", (w,)).fetchone()
        assert [float(v) for v in valori.values()] == [312, 75]
        codici = db.execute("SELECT component, code FROM wine_recycle_items WHERE wine_id=%s", (w,)).fetchall()
        assert {c["component"]: c["code"] for c in codici}["bottle"] == "GL 71"
        page.reload()
        expect(page.locator("#nutrition-energy-kj")).to_have_value(re.compile("^312"))
    with nav.controllo(pagina, "Salva e vai al controllo", "testo libero salvato e controllo finale aperto", RUOLO):
        sezione(page, "ingredients")
        page.locator("#f-extra_ingredients").fill("Uva")
        sezione(page, "more")
        page.get_by_role("button", name="Salva e vai al controllo", exact=True).click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/review"))
        assert db.execute("SELECT extra_ingredients AS e FROM wine_meta WHERE wine_id=%s", (w,)).fetchone()["e"] == "Uva"
    with nav.controllo(pagina, "Indietro del browser", "si torna ai dati, già salvati", RUOLO):
        page.go_back()
        expect(page.locator("#f-extra_ingredients")).to_have_value("Uva")


def prova_ultima_sezione_dei_dati(nav, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("bozza")
    entra(nav, collaboratore)
    with Errori() as errori:
        for elemento, href, testo in (("Apri anteprima", f"/preview/{dati['slug']}", ANTEPRIMA), ("Vai alla pubblicazione", f"/app/wine/{dati['w']}", SCHEDA)):
            with errori.voce(elemento), nav.controllo("/app/wine/…/compliance", elemento, f"si apre {href}", RUOLO):
                page.goto(f"/app/wine/{dati['w']}/compliance")
                sezione(page, "more")
                scheda = segui(page, collegamento_a(page, elemento, href))
                expect(scheda).to_have_url(BASE + href)
                expect(testo_pagina(scheda)).to_contain_text(testo, use_inner_text=True, ignore_case=True)
    with nav.controllo("/app/wine/…/compliance", "Invia richiesta all’assistenza", "la richiesta di sblocco è della cantina: qui non c'è", RUOLO):
        expect(page.get_by_role("button", name="Invia richiesta all’assistenza")).to_have_count(0)


def prova_sessione_scaduta_sui_dati(nav, db, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("bozza")
    entra(nav, collaboratore)
    page.goto(f"/app/wine/{dati['w']}/compliance")
    page.get_by_role("textbox", name="Aggiungi allergene").fill("Latte")
    scade(db, collaboratore)
    with nav.controllo("/app/wine/…/compliance", "Aggiungi allergene", "sessione scaduta: si torna all'accesso e niente è salvato", RUOLO):
        page.get_by_role("button", name="Aggiungi allergene").click()
        expect(page).to_have_url(re.compile("/login"))
        expect(page.get_by_text("La sessione è scaduta. Accedi di nuovo.")).to_be_visible()
        assert allergeni(db, dati["w"]) == 0


# ------------------------------------------------------------------ foto


def prova_foto(nav, db, app, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("bozza")
    w, pagina = dati["w"], "/app/wine/…/images"
    entra(nav, collaboratore)
    page.goto(f"/app/wine/{w}/images")

    def lati():
        return [r["kind"] for r in db.execute("SELECT kind FROM wine_assets WHERE wine_id=%s ORDER BY kind", (w,))]

    with nav.controllo(pagina, "Carica la foto del fronte", "senza file il browser ferma l'invio", RUOLO):
        page.get_by_role("button", name="Carica la foto del fronte").click()
        assert page.locator("#image-upload-front").evaluate("e => e.validity.valueMissing") and lati() == []
    with nav.controllo(pagina, "Carica la foto del fronte", "un file che non è un'immagine viene rifiutato", RUOLO):
        carica(page, "front", "finta.png", "image/png", b"questo non e' un file immagine " * 10)
        expect(page.locator(".note-err[role=alert]")).to_contain_text("Immagine non valida")
        assert lati() == []
    for lato, titolo, colore in (("front", "fronte", "#7a1230"), ("back", "retro", "#1f4d3a")):
        with nav.controllo(pagina, f"Carica la foto del {titolo}", "foto salvata su disco e visibile", RUOLO):
            carica(page, lato, f"{titolo}.png", "image/png", figura("PNG", colore))
            miniatura = page.locator(f'.imagesPreviewBox img[alt="{titolo.capitalize()} – {VINO}"]')
            expect(miniatura).to_be_visible()
            page.wait_for_function("e => e.complete && e.naturalWidth > 0", arg=miniatura.element_handle())
            assert lato in lati() and list((app / f"wine_assets/{w}/{lato}").glob("*"))
    with nav.controllo(pagina, "Elimina", "chiede conferma e toglie solo la foto scelta", RUOLO):
        nav.finestre.clear()
        page.get_by_role("button", name="Elimina", exact=True).last.click()
        expect(page.get_by_text("Foto eliminata.")).to_be_visible()
        assert [f[0] for f in nav.finestre] == ["confirm"] and lati() == ["front"]
    with nav.controllo(pagina, "Salva e continua", "la foto scelta viene salvata e si va al controllo", RUOLO):
        page.locator("#image-upload-back").set_input_files({"name": "retro.png", "mimeType": "image/png", "buffer": figura("PNG", "#1f4d3a")})
        page.get_by_role("link", name="Salva e continua", exact=True).click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/review"))
        assert lati() == ["back", "front"]


# ------------------------------------------------------------------ controllo finale e storico


def prova_controllo_senza_pubblicazione(nav, db, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("foto")
    entra(nav, collaboratore)
    page.goto(f"/app/wine/{dati['w']}/review")
    with nav.controllo("/app/wine/…/review", "Pubblica etichetta", "non c'è: la pagina dice che pubblica la cantina", RUOLO):
        expect(page.get_by_text("Solo la cantina proprietaria può pubblicare.").first).to_be_visible()
        expect(page.get_by_role("button", name=re.compile("Pubblica"))).to_have_count(0)
    for elemento, larghezza in (("Mobile", "390px"), ("Desktop", "100%")):
        with nav.controllo("/app/wine/…/review", elemento, "l'anteprima cambia larghezza e mostra il vino", RUOLO):
            page.get_by_role("button", name=elemento, exact=True).click()
            expect(page.locator("[data-preview-frame-wrap]")).to_have_css("max-width", larghezza)
            expect(page.frame_locator("iframe").get_by_role("heading", level=1)).to_have_text(VINO)
    for indirizzo in ("/app/dashboard", f"/app/wine/{dati['w']}"):
        aperta(page.goto(indirizzo))
        expect(page.get_by_role("button", name=re.compile("^Pubblica"))).to_have_count(0)
    assert vino(db, dati["w"])["status"] == "bozza"


def prova_pubblicato_senza_ritiro(nav, db, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("pubblicato")
    entra(nav, collaboratore)
    page.goto(f"/app/wine/{dati['w']}")
    with nav.controllo("/app/wine/…", "Togli dalla pubblicazione", "non c'è fra le altre opzioni", RUOLO):
        page.locator("#altre-opzioni > summary").click()
        expect(page.get_by_role("button", name="Togli dalla pubblicazione")).to_have_count(0)
        expect(page.get_by_role("link", name="+ Etichetta")).to_have_count(0)
        expect(page.get_by_label("Gestione grafica")).to_have_count(0)
        assert vino(db, dati["w"])["status"] == "attiva"


def prova_storico_delle_verifiche(nav, db, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("bozza")
    pagina = "/app/wine/…/compliance-replays"
    entra(nav, collaboratore)
    page.goto(f"/app/wine/{dati['w']}/compliance-replays")
    with nav.controllo(pagina, "Salva verifica corrente nello storico", "verifica archiviata a nome del collaboratore", RUOLO):
        page.get_by_role("button", name="Salva verifica corrente nello storico").click()
        expect(page.get_by_text("Verifica salvata nello storico")).to_be_visible()
        righe = db.execute("SELECT replay_id::text AS id, publishable FROM wine_compliance_replays WHERE wine_id=%s", (dati["w"],)).fetchall()
        assert [r["publishable"] for r in righe] == [False]
    codice = righe[0]["id"]
    with nav.controllo(pagina, "Esporta JSON", "file JSON valido di questa verifica", RUOLO):
        nome, contenuto = scarica(page, collegamento_a(page, "Esporta JSON", f"/api/compliance-replays/{codice}/download"))
        assert nome == f"compliance-replay-{codice}.json" and json.loads(contenuto)["wine_id"] == dati["w"]
    with nav.controllo(pagina, "Apri dettaglio", "si apre l'esito archiviato, integro", RUOLO):
        collegamento_a(page, "Apri dettaglio", f"/app/compliance-replays/{codice}").click()
        expect(page).to_have_url(re.compile(codice + "$"))
        expect(testo_pagina(page)).to_contain_text("Integrità: Integra")
    with nav.controllo("/app/compliance-replays/…", "Esporta JSON", "anche dal dettaglio si scarica lo stesso file", RUOLO):
        nome, contenuto = scarica(page, collegamento_a(page, "Esporta JSON", f"/api/compliance-replays/{codice}/download"))
        assert json.loads(contenuto)["replay_id"] == codice
    nav.ammetti("403")
    db.execute("DELETE FROM studio_clients WHERE studio_user_id=%s", (collaboratore["id"],))
    with nav.controllo("/app/compliance-replays/…", "verifica di un vino tolto", "senza più accesso né pagina né file si aprono", RUOLO):
        assert page.goto(f"/app/compliance-replays/{codice}").status == 403
        assert page.request.get(f"/api/compliance-replays/{codice}/download").status == 403


# ------------------------------------------------------------------ sola vista


def prova_sola_vista(nav, db, cantina, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("foto", modifica=False, export=False)
    w, etichetta = dati["w"], dati["l"]
    entra(nav, collaboratore)
    nav.ammetti("403")

    def salvato():
        return (allergeni(db, w), ingredienti(db, w), db.execute("SELECT count(*) AS n FROM wine_assets WHERE wine_id=%s", (w,)).fetchone()["n"],
                db.execute("SELECT count(*) AS n FROM wine_meta WHERE wine_id=%s", (w,)).fetchone()["n"])

    prima = salvato()
    with nav.controllo("/app/wine/…", "pagine in sola vista", "scheda, dati, foto e controllo si leggono", RUOLO):
        for indirizzo, testo in ((S, SCHEDA), (S + "/compliance", DATI_VISTA), (S + "/images", FOTO_VISTA), (S + "/review", CONTROLLO), (L, MIO),
                                 (L + "/image", VINO), ("/preview/{slug}", ANTEPRIMA)):
            aperta(page.goto(indirizzo.format(**dati)))
            expect(testo_pagina(page)).to_contain_text(testo, use_inner_text=True, ignore_case=True)
    with nav.controllo("/app/wine/…/compliance", "Aggiungi allergene", "sola vista: il comando non c'è, si legge a chi chiedere, dati uguali", RUOLO):
        page.goto(f"/app/wine/{w}/compliance")
        expect(page.get_by_text(SOLO_GUARDARE.format(**cantina), exact=True)).to_be_visible()
        expect(page.get_by_role("textbox", name="Aggiungi allergene")).to_have_count(0)
        expect(page.get_by_role("button", name="Aggiungi allergene")).to_have_count(0)
        expect(page.locator('main form[action*="/compliance/"]')).to_have_count(0)
        assert salvato() == prima
    with nav.controllo("/app/wine/…/images", "Carica la foto del retro", "sola vista: il comando non c'è, si legge a chi chiedere, foto uguali", RUOLO):
        page.goto(f"/app/wine/{w}/images")
        expect(page.get_by_text(SOLO_GUARDARE.format(**cantina), exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Carica la foto del retro")).to_have_count(0)
        expect(page.locator('main input[type=file], main form[action*="/images/"]')).to_have_count(0)
        assert salvato() == prima
    with nav.controllo("/app/wine/…/images", "invii in sola vista", "eliminare, salvare e caricare sono rifiutati dal server", RUOLO):
        page.goto(f"/app/wine/{w}")
        rifiutata(page, f"/app/wine/{w}/images/delete", {"kind": "front"})
        rifiutata(page, f"/app/wine/{w}/images/upload", {"kind": "back"}, foto="image")
        rifiutata(page, f"/app/wine/{w}/compliance/add-allergen", {"name": "Latte"})
        rifiutata(page, f"/app/wine/{w}/compliance/save", {"extra_ingredients": "Intruso"})
        rifiutata(page, f"/app/label/{etichetta}/image", foto="image")
        assert salvato() == prima
    with nav.controllo("/app/label/…/image", "Carica", "sola vista: nessun modulo, solo la spiegazione", RUOLO):
        page.goto(f"/app/label/{etichetta}/image")
        expect(page.get_by_text("Per caricare immagini serve il permesso sulle immagini.")).to_be_visible()
        expect(page.get_by_role("button", name="Carica", exact=True)).to_have_count(0)
    with nav.controllo("/app/label/…/acl", "Il tuo accesso", "vede solo il suo accesso, senza pulsanti", RUOLO):
        page.goto(f"/app/label/{etichetta}/acl")
        expect(testo_pagina(page)).to_contain_text(MIO)
        expect(page.locator('main form[action*="/acl/"]')).to_have_count(0)


@pytest.mark.parametrize("pagina, indirizzo", [("/app/wine/…/compliance", S + "/compliance"), ("/app/wine/…/images", S + "/images"),
                                               ("/app/wine/…", S), ("/app/dashboard", "/app/dashboard"), ("/app/labels/search", "/app/labels/search")],
                         ids=["dati", "foto", "scheda", "cruscotto", "ricerca"])
def prova_pagina_dentro_lo_schermo(nav, incarico, collaboratore, pagina, indirizzo):  # noqa: F811
    page, dati = nav.page, incarico("foto")
    entra(nav, collaboratore)
    page.goto(indirizzo.format(**dati))
    with nav.controllo(pagina, "pagina intera", "niente scorrimento orizzontale", RUOLO):
        page.wait_for_load_state()  # senza lo stile la larghezza non vale
        larga, visibile = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
        assert larga <= visibile, (larga, visibile)
