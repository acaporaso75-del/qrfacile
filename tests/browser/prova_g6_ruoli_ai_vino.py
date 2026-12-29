"""Grafica AI: che cosa non spetta a chi non possiede il vino, all'azienda e al visitatore, con il riscontro di chi puo'."""
from __future__ import annotations

import re

import pytest
from aiuti_collaboratore import NEGATO, richiesta
from aiuti_etichette import prepara  # noqa: F401 - fixture
from ambiente import BASE
from area_g4_ai import NOMI, SCEGLI
from area_g6_ruoli_ai import entrato, pronto  # noqa: F401 - pronto e' una fixture automatica
from grafica_comuni2 import grafica_applicata, proposte, scegli_grafica, testi_scelti
from passi_comuni2 import da_lavoro, persona
from playwright.sync_api import expect
from prova_comuni2_grafica import APPLICA, PROVA, RIPRENDI
from prova_marketing import app_con_indirizzo_https  # noqa: F401 - fixture automatica
from psycopg.types.json import Jsonb

pytestmark = pytest.mark.area("g6_ruoli_ai_vino")
ESPORTA, GRAFICA = "Apri esportazione QR Wine", "/app/ai/wine/prova"
NON_PREVISTO = "comandi non previsti per il ruolo"


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore", "admin"])
def prova_grafica_dal_vino_di_una_cantina(nav, db, cantina, prepara, ruolo):  # noqa: F811
    """Riprendere e applicare la grafica di un vino spetta solo alla cantina: a chi lavora per lei non viene proposto."""
    dati, page = prepara("pubblicato"), nav.page
    account = entrato(nav, db, ruolo)
    da_lavoro(db, account, cantina, dati["l"])
    esporta = f"/app/wine/{dati['w']}/export"
    scegli_grafica(db, account, "wine")
    grafica = scegli_grafica(db, cantina, "wine")
    titolare = nav.altro_accesso(cantina)
    with nav.controllo("/app/wine/…/export", NON_PREVISTO, f"«{RIPRENDI}» manca: lo trova solo la cantina del vino", ruolo):
        titolare.goto(esporta)
        expect(titolare.get_by_role("link", name=RIPRENDI, exact=True)).to_have_count(1)
        assert page.goto(esporta).status == 200
        expect(page.locator("body")).to_contain_text("QR pronto per stampa")
        expect(page.get_by_role("link", name=RIPRENDI, exact=True)).to_have_count(0)
    with nav.controllo(GRAFICA, NON_PREVISTO, f"«{APPLICA}» ed «{ESPORTA}» mancano: li trova solo la cantina del vino", ruolo):
        titolare.goto(GRAFICA)
        expect(titolare.locator("#grafica")).to_contain_text(dati["slug"])
        expect(titolare.get_by_role("button", name=APPLICA, exact=True)).to_have_count(1)
        db.execute("INSERT INTO ai_page_bindings (module, slug, owner_id, design_id) VALUES ('wine',%s,%s,%s)", (dati["slug"], cantina["id"], grafica))
        titolare.goto(GRAFICA)
        expect(titolare.get_by_role("link", name=ESPORTA, exact=True)).to_have_attribute("href", esporta)
        page.goto(GRAFICA)
        expect(page.locator("#grafica")).to_be_visible()
        expect(page.locator("#grafica")).not_to_contain_text(dati["slug"])
        expect(page.get_by_role("button", name=APPLICA, exact=True)).to_have_count(0)
        expect(page.get_by_role("link", name=ESPORTA, exact=True)).to_have_count(0)

    nav.ammetti("404")
    with nav.controllo(GRAFICA, "richiesta di applicare la grafica", "rifiutata dal server: la grafica del vino resta quella della cantina", ruolo):
        page.goto("/app/ai/wine")
        modulo = page.locator('form[action="/app/ai/wine/generate"]')
        campi = {nome: modulo.locator(f'input[name="{nome}"]').input_value() for nome in ("csrf_token", "version")}
        stato, _ = richiesta(page, "/app/ai/wine/grafica", {**campi, "slug": dati["slug"], "previous": "0", "intent": "apply"})
        assert stato == 404
        assert grafica_applicata(db, account) == []
        assert grafica_applicata(db, cantina) == [("wine", dati["slug"], grafica)]


def prova_riprende_solo_un_vino_pubblicato(nav, db, cantina, prepara):  # noqa: F811
    """La cantina riprende la grafica dal vino che poi trova nell'elenco: finche' e' una bozza il collegamento non c'e'."""
    dati, page = prepara("completo"), nav.page
    nav.entra(cantina["email"], cantina["parola"])
    expect(page).to_have_url(re.compile("/app/"))
    esporta = f"/app/wine/{dati['w']}/export"
    scegli_grafica(db, cantina, "wine")
    with nav.controllo("/app/wine/…/export", "collegamento alla grafica", f"vino in bozza: «{RIPRENDI}» non c'e'"):
        assert page.goto(esporta).status == 200
        expect(page.get_by_role("link", name=RIPRENDI, exact=True)).to_have_count(0)
    db.execute("UPDATE qr_items SET status='attiva' WHERE slug=%s", (dati["slug"],))
    page.goto(esporta)
    with nav.controllo("/app/wine/…/export", RIPRENDI, "si riapre la grafica scelta e il vino e' nell'elenco", "cantina", "/app/ai/wine?resume=1"):
        page.get_by_role("link", name=RIPRENDI, exact=True).click()
        expect(page).to_have_url(f"{BASE}{GRAFICA}#grafica")
        expect(page.locator("#grafica")).to_contain_text(dati["slug"])


def prova_l_azienda_non_gestisce_vini(nav, db, prepara):  # noqa: F811
    """Le pagine del vino rifiutano l'azienda: da li' non puo' arrivare ne' alla grafica ne' alla sua esportazione."""
    dati, page, ruolo = prepara("pubblicato"), nav.page, "business"
    account = entrato(nav, db, ruolo)
    scegli_grafica(db, account, "wine")
    nav.ammetti("403")
    page.goto(GRAFICA)
    with nav.controllo(GRAFICA, NON_PREVISTO, "niente vini da creare: la pagina spiega con quale account si fa", ruolo):
        expect(page.locator("#grafica")).to_contain_text("account cantina, studio o collaboratore")
        expect(page.locator('a[href^="/app/new-wine"]')).to_have_count(0)
    expect(page.locator("#grafica")).not_to_contain_text(dati["slug"])
    expect(page.get_by_role("link", name=ESPORTA, exact=True)).to_have_count(0)
    for pagina, indirizzo, comando in (
        ("/app/dashboard", "/app/dashboard", PROVA), ("/app/wine/…/export", f"/app/wine/{dati['w']}/export", RIPRENDI),
        ("/app/new-wine", "/app/new-wine", "Crea il lotto Wine →"), ("/app/new-wine-master", "/app/new-wine-master", "Crea la prima etichetta"),
    ):
        with nav.controllo(pagina, "apertura della pagina", f"accesso negato: «{comando}» non e' per questo ruolo", ruolo):
            assert page.goto(indirizzo).status == 403
            expect(page.locator("body")).to_contain_text(NEGATO)
            expect(page.get_by_role("link", name=comando, exact=True)).to_have_count(0)


def bozza_da_scegliere(db, account, modulo, settore):
    """Tre proposte appena generate, senza ancora una scelta."""
    from qrfacile_app.ai_sector import prepare

    testi = {**testi_scelti(account, modulo), "guided": False}
    prepare(testi, settore)
    db.execute("INSERT INTO ai_studio_designs (owner_id, module, model, prompt, proposals, action) VALUES (%s,%s,'prova',%s,%s,'generate')",
               (account["id"], modulo, Jsonb(testi), Jsonb(proposte())))


PULSANTI = {"solar": ("Scopri il fotovoltaico", "Parliamo del progetto", "Approfondisci l’accumulo"),
            "auto": ("Esplora", "Scopri di più", "Contattaci")}


@pytest.mark.parametrize("settore", PULSANTI)
def prova_il_visitatore_vede_solo_esempi(nav, db, settore):
    """Gli esempi non hanno i comandi della bozza; chi e' entrato, sulla sua bozza, li trova."""
    account, page = persona(db, "studio"), nav.page
    bozza_da_scegliere(db, account, "link", settore)
    dentro = nav.altro_accesso(account)
    dentro.goto("/app/ai/link")
    comandi = [f"Personalizza · {testo} →" for testo in PULSANTI[settore]]
    for comando in comandi:
        expect(dentro.get_by_role("link", name=comando, exact=True), f"{comando}: manca il riscontro").to_have_count(1)
    expect(dentro.get_by_role("link", name=SCEGLI, exact=True)).to_have_count(3)
    expect(dentro.locator('nav[aria-label="Moduli"] a[href^="/app/ai/"]')).to_have_count(len(NOMI) - 1)  # Wine porta ai vini
    for chiave in NOMI:
        with nav.controllo(f"/ai-demo/{chiave}", NON_PREVISTO, f"mancano {', '.join(comandi)}, «{SCEGLI}», il pulsante del cliente e il menu della bozza",
                           "visitatore"):
            assert page.goto(f"/ai-demo/{chiave}").status == 200
            expect(page.locator(".concept")).to_have_count(3)
            expect(page.locator("a.cta")).to_have_count(0)
            expect(page.get_by_role("link", name=SCEGLI, exact=True)).to_have_count(0)
            expect(page.locator('nav[aria-label="Moduli"] a[href^="/ai-demo/"]')).to_have_count(len(NOMI) - 1)
            expect(page.locator('nav[aria-label="Moduli"] a[href^="/app/"]')).to_have_text(["Wine"])


def prova_il_visitatore_deve_entrare(nav, db):
    """Bozza, pagina di prova e pagina del QR di prova sono private."""
    page, account = nav.page, persona(db, "studio")
    grafica = scegli_grafica(db, account, "link")
    db.execute("INSERT INTO ai_studio_trials (owner_id, module, project, slug, design_id) VALUES (%s,'link',%s,%s,%s)",
               (account["id"], grafica, f"prova{account['codice']}", grafica))
    for pagina, indirizzo in (("/app/ai/link", "/app/ai/link"), ("/app/ai/link/prova", "/app/ai/link/prova"),
                              ("/prova-ai/link/…", f"/prova-ai/link/prova{account['codice']}")):
        with nav.controllo(pagina, "apertura della pagina", "si arriva all'accesso, senza vedere la bozza", "visitatore"):
            page.goto(indirizzo)
            expect(page).to_have_url(re.compile("^" + re.escape(BASE) + r"/login\?"))
            expect(page.get_by_role("button", name="Entra", exact=True)).to_be_visible()
            expect(page.get_by_text(f"Ditta {account['codice']}")).to_have_count(0)
