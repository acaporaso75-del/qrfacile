"""Formati ed EAN, stampa in cantina e controllo della bozza per studio, collaboratore e amministratore."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import entra
from aiuti_etichette import prepara as prepara_di_base  # noqa: F401 - fixture
from area_g5_ruoli_app import cantina, db, nav, persona, prepara, ruoli  # noqa: F401 - fixture
from playwright.sync_api import expect
from prova_cantina_stampa import prova_accedi_a_codifico, prova_etichetta_pubblicata_dalla_stampa, prova_stampa_dell_anteprima  # noqa: F401
from prova_stampa_gs1 import (  # noqa: F401 - app con la stampa GS1 accesa e lotto con l'EAN
    STAMPA, app, lotto, prova_anteprima_e_stampa, prova_controllo_della_bozza, prova_file_di_stampa, prova_importa_da_excel,
    prova_link_dei_formati, prova_link_della_stampa, prova_salva_un_formato,
)

pytestmark = pytest.mark.area("g5_ruoli_app_gs1")
chi = ruoli("studio", "collaboratore", "admin")


def prova_g5_profilo_della_cantina(nav, db, cantina, lotto):  # noqa: F811
    """Il profilo del rotolo lo salva solo la cantina; chi lavora per lei lo usa."""
    page = nav.page
    numero = db.execute("""INSERT INTO winery_print_profiles (winery_id, name, width_mm, height_mm, dpi)
                           VALUES (%s,'Rotolo grande',90,45,300) RETURNING id""", (cantina["cantina_id"],)).fetchone()["id"]
    entra(nav, cantina)
    page.goto(lotto["stampa"])
    with nav.controllo("/app/wine/…/stampa", "Usa profilo", "le misure salvate dalla cantina compilano il modulo"):
        expect(page.locator("#roll-width")).to_have_value("75")
        page.get_by_label("Profilo rotolo").select_option(label="Rotolo grande")
        page.get_by_role("button", name="Usa profilo").click()
        expect(page).to_have_url(re.compile(f"profile={numero}$"))
        assert [page.locator(f"#roll-{c}").input_value() for c in ("width", "height", "dpi")] == ["90", "45", "300"]
    nav.ammetti("403")
    with nav.controllo("/app/wine/…/stampa", "comando «Salva profilo»", "non previsto per il ruolo: il pulsante manca e il server rifiuta"):
        expect(page.get_by_role("heading", name=STAMPA)).to_be_visible()
        expect(page.get_by_role("button", name="Salva profilo")).to_have_count(0)
        stato, testo = page.evaluate(
            """([u, campi]) => fetch(u, {method: 'POST', body: new URLSearchParams(campi)}).then(async r => [r.status, await r.text()])""",
            [lotto["stampa"] + "/profilo", {"name": "Mio", "width": "50", "height": "50", "dpi": "203",
                                            "csrf_token": page.locator("input[name=csrf_token]").first.input_value()}])
        assert stato == 403 and "Il profilo è gestito dalla cantina" in testo, (stato, testo[-300:])
        righe = db.execute("SELECT name FROM winery_print_profiles WHERE winery_id=%s", (cantina["cantina_id"],)).fetchall()
        assert [r["name"] for r in righe] == ["Rotolo grande"]
