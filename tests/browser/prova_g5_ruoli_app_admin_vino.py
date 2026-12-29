"""Amministratore con la cantina scelta: dati, foto, pubblicazione, etichette, file del QR e invio alla tipografia."""
from __future__ import annotations

import re

import prova_export
import pytest
from aiuti_collaboratore import crea_lotto
from aiuti_etichette import (
    FINE, assegnato, collega, entra, testo_pagina,
)
from aiuti_etichette import prepara as prepara_di_base  # noqa: F401 - fixture
from ambiente import BASE, VINO
from area_g5_ruoli_app import cantina, collaboratore, db, incarico, nav, persona, prepara, ruoli, solo  # noqa: F401 - fixture comprese
from playwright.sync_api import expect
from prova_cantina_stampa import prova_dashboard_dall_invio, prova_invia_di_nuovo, prova_invio_senza_etichetta  # noqa: F401
from prova_collaboratore_export import prova_ritorno_a_una_versione_precedente, prova_scarica_i_file  # noqa: F401
from prova_collaboratore_lotti import prova_crea_il_lotto, prova_qr_finiti  # noqa: F401
from prova_collaboratore_vino import prova_foto, prova_ingredienti_e_allergeni, prova_nutrizione_e_imballaggi  # noqa: F401
from prova_etichette import (  # noqa: F401
    prova_assegnazione_dalla_pagina_dello_studio, prova_centro_accessi, prova_immagine_dell_etichetta, prova_logo_della_cantina,
    tabella_storico,
)
from prova_export import prova_invio_alla_tipografia, prova_ritiro_conferma_a_schermo, prova_ritiro_e_nuova_pubblicazione  # noqa: F401
from prova_g4_vino_percorso import prova_ritorni_dalla_tipografia  # noqa: F401
from prova_primo_qr import (  # noqa: F401
    prova_aggiungere_un_ingrediente_non_chiede_di_uscire, prova_bozza_vuota_non_si_pubblica, prova_immagine_finta_rifiutata,
    prova_ingrediente_libero_non_si_perde, prova_pubblicazione_lascia_traccia_nel_registro, prova_rimuovere_toglie_l_ingrediente_scelto,
    prova_spostare_cambia_l_ordine,
)
from prova_tipografia import (  # noqa: F401
    prova_cerca_le_etichette, prova_invio_di_un_file, prova_ricerca_di_un_vino_pubblicato, prova_salto_al_modulo_di_invio,
)
from prova_vino_azioni import (  # noqa: F401
    prova_anteprima_da_telefono, prova_calcola_i_valori, prova_elimina_la_foto, prova_pubblicazione, prova_ricerca_nel_cruscotto,
    prova_ritorno_ai_dati_dal_cruscotto, prova_scelta_del_modulo, prova_sposta_giu, prova_storico_delle_verifiche,
    prova_ultima_sezione_dei_dati, prova_visualizza_qr,
)
from strumenti import leggi_file, scarica

pytestmark = pytest.mark.area("g5_ruoli_app_admin_vino")
chi = ruoli("admin")
MASTER, ETICHETTA = "/app/new-wine-master", "/app/new-label"

prova_formato_di_stampa = solo(prova_export.prova_formato_di_stampa, "formato", ["label_pro", "vector_svg", "a4_pdf"])


@pytest.fixture
def creatore(collaboratore):  # noqa: F811
    """All'amministratore non serve il permesso di creare."""
    return collaboratore


def prova_g5_admin_crea_il_vino(nav, db, cantina):  # noqa: F811
    page = nav.page

    def vini():
        return [r["name"] for r in db.execute("SELECT name FROM wines_master WHERE winery_id=%s", (cantina["cantina_id"],))]

    entra(nav, cantina)
    page.goto(MASTER)
    with nav.controllo(MASTER, "Crea etichetta", "senza nome il browser ferma l'invio"):
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        assert page.get_by_label("Nome etichetta/prodotto", exact=True).evaluate("e => e.validity.valueMissing") and vini() == []
    with nav.controllo(MASTER, "Crea etichetta", "vino salvato per la cantina indicata e già scelto nel nuovo lotto"):
        page.get_by_label("Cantina", exact=True).select_option(str(cantina["cantina_id"]))
        page.get_by_label("Nome etichetta/prodotto", exact=True).fill(VINO)
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        expect(page).to_have_url(re.compile(rf"/app/new-wine\?winery_id={cantina['cantina_id']}&"))
        expect(page.locator("#wine-master-id option:checked")).to_have_text(VINO)
        assert vini() == [VINO]


@pytest.mark.parametrize("affidata", [False, True], ids=["alla-cantina", "a-uno-studio"])
def prova_g5_admin_crea_l_etichetta(nav, db, cantina, nuovo_studio, affidata):  # noqa: F811
    page, studio, wine_id = nav.page, nuovo_studio(), crea_lotto(db, cantina, VINO, "A1")
    collega(db, cantina, studio)
    entra(nav, cantina)
    page.goto(f"{ETICHETTA}?wine_id={wine_id}")
    with nav.controllo(ETICHETTA, "Crea etichetta", "etichetta in bozza sul lotto scelto, seguita da chi è indicato nella pagina"):
        page.get_by_label("Tipo etichetta").select_option("back")
        if affidata:
            page.locator("details.newWineStudioDetails > summary").click()
            page.locator("input[name=studio_work_mode][value=connected]").check()
            page.get_by_label("Studio collegato").select_option(label=studio["nome"])
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        expect(page).to_have_url(re.compile(r"/app/label/\d+$"))
        riga = db.execute("SELECT id, label_type, public_enabled FROM wine_labels WHERE wine_id=%s", (wine_id,)).fetchall()
        assert [tuple(r.values())[1:] for r in riga] == [("back", False)]
        assert (assegnato(db, riga[0]["id"]) or (None,))[0] == (studio["id"] if affidata else None)
        expect(testo_pagina(page)).to_contain_text(studio["nome"] if affidata else "Gestisco io")


@pytest.mark.parametrize("pagina", ["/app/dashboard", "/app/wine/…"], ids=["cruscotto", "scheda"])
def prova_g5_admin_gestione_grafica(nav, db, cantina, nuovo_studio, prepara, pagina):  # noqa: F811
    dati, studio, page = prepara("bozza"), nuovo_studio(), nav.page
    collega(db, cantina, studio)
    entra(nav, cantina)

    def salva(scelta):
        page.goto(pagina.replace("…", str(dati["w"])))
        if pagina != "/app/dashboard":
            page.locator("#altre-opzioni > summary").click()
        page.get_by_label("Gestione grafica").select_option(scelta)
        page.get_by_role("button", name="Salva", exact=True).click()

    with nav.controllo(pagina, "Salva", "lo studio scelto riceve l'etichetta, senza poter pubblicare né scaricare"):
        salva(f"studio:{studio['id']}")
        expect(page.get_by_label("Gestione grafica")).to_have_value(f"studio:{studio['id']}")
        assert assegnato(db, dati["l"]) == (studio["id"], True, False)
    with nav.controllo(pagina, "Salva", "con «Gestisco io» l'assegnazione viene tolta"):
        salva("self")
        expect(page.get_by_label("Gestione grafica")).to_have_value("self")
        assert assegnato(db, dati["l"]) is None


def prova_g5_admin_file_dalla_pagina_finale(nav, cantina, prepara):  # noqa: F811
    dati, page, pagina = prepara("pubblicato"), nav.page, "/app/wine/…/complete"
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/complete")
    expect(testo_pagina(page)).to_contain_text(FINE)
    for elemento in ("Scarica PDF per la tipografia", "Scarica QR"):
        with nav.controllo(pagina, elemento, "file valido con il QR del vino pubblicato"):
            nome, contenuto = scarica(page, page.get_by_role("link", name=elemento, exact=True))
            assert leggi_file(nav, nome, contenuto) == f"{BASE}/e/{dati['slug']}"


def prova_g5_admin_pubblica_dal_controllo_finale(nav, db, cantina, prepara):  # noqa: F811
    dati, page = prepara("foto"), nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/review")
    for elemento, larghezza in (("Mobile", "390px"), ("Desktop", "100%")):
        with nav.controllo("/app/wine/…/review", elemento, "l'anteprima cambia larghezza e mostra il vino"):
            page.get_by_role("button", name=elemento, exact=True).click()
            expect(page.locator("[data-preview-frame-wrap]")).to_have_css("max-width", larghezza)
            expect(page.frame_locator("iframe").get_by_role("heading", level=1)).to_have_text(VINO)
    with nav.controllo("/app/wine/…/review", "Pubblica etichetta", "vino pubblicato e visibile a chi inquadra il QR"):
        page.get_by_role("button", name="Pubblica etichetta").first.click()
        expect(testo_pagina(page)).to_contain_text(FINE)
        assert db.execute("SELECT status FROM qr_items WHERE slug=%s", (dati["slug"],)).fetchone()["status"] == "attiva"
        fuori = nav.nuovo_contesto().new_page()
        fuori.goto(f"/e/{dati['slug']}")
        expect(fuori.get_by_role("heading", level=1)).to_have_text(VINO)
