"""Vino nuovo senza etichette: il collaboratore lo trova e lo completa, la cantina lo affida a un collaboratore."""
from __future__ import annotations

import re

import pytest
from aiuti_collaboratore import (  # noqa: F401 - fixture comprese
    RUOLO, altra_cantina, collaboratore, collega_persona, crea_lotto, nuovo_collaboratore,
)
from aiuti_etichette import (  # noqa: F401 - prepara e' una fixture
    ANTEPRIMA, CRUSCOTTO, NUOVA_ETICHETTA, SCHEDA, assegnato, collegamento_a, entra, prepara, segui, testo_pagina,
)
from ambiente import VINO
from playwright.sync_api import expect
from strumenti import vino

pytestmark = pytest.mark.area("g4_accesso_vino_nuovo")


def etichette(db, wine_id):
    return [r["id"] for r in db.execute("SELECT id FROM wine_labels WHERE wine_id=%s ORDER BY id", (wine_id,))]


def prova_dal_cruscotto_alla_prima_etichetta(nav, db, cantina, collaboratore):  # noqa: F811
    page, w = nav.page, crea_lotto(db, cantina, VINO, "G4")
    slug = vino(db, w)["slug"]
    collega_persona(db, cantina, collaboratore, crea=True)
    entra(nav, collaboratore)
    page.goto("/app/dashboard")
    with nav.controllo("/app/dashboard", "Anteprima della pagina", "il vino senza etichette c'è e la sua anteprima si apre", RUOLO):
        expect(testo_pagina(page)).to_contain_text(CRUSCOTTO)
        expect(page.locator(f"#wine-{w}")).to_contain_text(VINO)
        scheda = segui(page, collegamento_a(page, "Anteprima della pagina", f"/preview/{slug}"))
        expect(testo_pagina(scheda)).to_contain_text(ANTEPRIMA, use_inner_text=True, ignore_case=True)
    page.goto(f"/app/wine/{w}")
    with nav.controllo("/app/wine/…", "+ Etichetta", "porta alla nuova etichetta con questo lotto già scelto", RUOLO):
        collegamento_a(page, "+ Etichetta", f"/app/new-label?wine_id={w}").click()
        expect(testo_pagina(page)).to_contain_text(NUOVA_ETICHETTA)
        expect(page.locator("select[name=wine_id]")).to_have_value(str(w))
    with nav.controllo("/app/new-label", "Crea etichetta", "etichetta creata e affidata a chi l'ha creata", RUOLO):
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        expect(page).to_have_url(re.compile(r"/app/label/\d+$"))
        numero, = etichette(db, w)
        assert assegnato(db, numero)[0] == collaboratore["id"]


def prova_cruscotto_e_scheda_senza_permesso(nav, db, cantina, collaboratore, altra_cantina):  # noqa: F811
    w = crea_lotto(db, cantina, VINO, "G5")
    collega_persona(db, cantina, collaboratore, crea=False)
    altro = nuovo_collaboratore(db)
    collega_persona(db, altra_cantina, altro, crea=True)
    nav.ammetti("403")
    with nav.controllo("/app/dashboard", "vino senza etichette", "senza permesso, o da un'altra cantina, non compare e non si apre", RUOLO):
        for persona in (collaboratore, altro):
            page = nav.altro_accesso(persona)
            page.goto("/app/dashboard")
            expect(testo_pagina(page)).not_to_contain_text(VINO)
            for indirizzo in (f"/app/wine/{w}", f"/app/wine/{w}/preview", f"/preview/{vino(db, w)['slug']}"):
                assert page.goto(indirizzo).status == 403, indirizzo


def prova_la_cantina_affida_a_un_collaboratore(nav, db, cantina, collaboratore, altra_cantina, prepara):  # noqa: F811
    dati, page, estraneo = prepara("bozza"), nav.page, nuovo_collaboratore(db)
    collega_persona(db, cantina, collaboratore)
    collega_persona(db, altra_cantina, estraneo)
    w, etichetta = dati["w"], dati["l"]
    entra(nav, cantina)
    for pagina, indirizzo in (("/app/dashboard", "/app/dashboard"), ("/app/wine/…", f"/app/wine/{w}")):
        page.goto(indirizzo)
        if pagina != "/app/dashboard":
            page.locator("#altre-opzioni > summary").click()
        scelta = page.get_by_label("Gestione grafica")
        with nav.controllo(pagina, "Salva", "il collaboratore della cantina è fra le persone e riceve il vino; quello di altri non c'è"):
            expect(scelta.locator("option", has_text=estraneo["email"])).to_have_count(0)
            scelta.select_option(label=collaboratore["email"])
            page.get_by_role("button", name="Salva", exact=True).click()
            expect(testo_pagina(page)).to_contain_text(collaboratore["email"])
            assert assegnato(db, etichetta) == (collaboratore["id"], True, False)
        db.execute("UPDATE label_collaborators SET active=FALSE WHERE wine_label_id=%s", (etichetta,))
    page.goto(f"/app/label/{etichetta}/acl")
    with nav.controllo("/app/label/…/acl", "Assegna l’etichetta", "anche dalla singola etichetta"):
        scelta = page.get_by_label("Studio o collaboratore", exact=True)
        expect(scelta.locator("option", has_text=estraneo["email"])).to_have_count(0)
        scelta.select_option(label=collaboratore["email"])
        page.get_by_role("button", name="Assegna l’etichetta").click()
        expect(testo_pagina(page)).to_contain_text(collaboratore["email"])
        assert assegnato(db, etichetta)[:2] == (collaboratore["id"], True)
    page.goto(f"/app/new-label?wine_id={w}")
    with nav.controllo("/app/new-label", "Crea etichetta", "la nuova etichetta nasce affidata al collaboratore"):
        page.locator("details.newWineStudioDetails > summary").click()
        page.locator("input[name=studio_work_mode][value=connected]").check()
        scelta = page.get_by_label("Studio collegato")
        expect(scelta.locator("option", has_text=estraneo["email"])).to_have_count(0)
        scelta.select_option(label=collaboratore["email"])
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        expect(page).to_have_url(re.compile(r"/app/label/\d+$"))
        assert assegnato(db, etichette(db, w)[-1])[:2] == (collaboratore["id"], True)
    lavoro = nav.altro_accesso(collaboratore)
    with nav.controllo("/app/dashboard", "vino affidato", "il collaboratore lo trova e lo apre", RUOLO):
        lavoro.goto("/app/dashboard")
        expect(lavoro.locator(f"#wine-{w}")).to_contain_text(VINO)
        lavoro.goto(f"/app/wine/{w}")
        expect(testo_pagina(lavoro)).to_contain_text(SCHEDA, use_inner_text=True, ignore_case=True)
