"""Un lotto con più di 80 etichette: lo stato della gestione le conta tutte e la pagina dice che l'elenco è parziale."""
from __future__ import annotations

import pytest
from aiuti_etichette import assegna, collega, entra, prepara  # noqa: F401 - prepara e' una fixture
from area_g8_vista_altre import misura_vista
from playwright.sync_api import expect
from prova_g5_admin_cantina import nello_schermo
from prova_g12_gestione import apri_gestione

pytestmark = pytest.mark.area("g13_lotto")
NOTA = "Qui ci sono solo le 80 etichette più recenti"


def prova_g13_lotto_con_molte_etichette(nav, db, cantina, nuovo_studio, prepara):  # noqa: F811
    page, dati, studio = nav.page, prepara("bozza"), nuovo_studio()
    misura_vista(nav)
    collega(db, cantina, studio)
    assegna(db, dati["l"], studio)  # la più vecchia: resta fuori dall'elenco
    db.execute("""INSERT INTO wine_labels (wine_id, winery_id, qr_item_id, label_type, created_at, updated_at)
                  SELECT wine_id, winery_id, qr_item_id, label_type, 1, 1 FROM wine_labels, generate_series(1, 80) WHERE id=%s""", (dati["l"],))
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}")
    with nav.controllo("/app/wine/…", "gestione", "conta anche l'etichetta fuori dall'elenco, e l'elenco dice di essere parziale"):
        expect(page.locator(".wineHubLabelRow")).to_have_count(80)
        expect(page.locator(".wineHubLabelsCard")).to_contain_text(NOTA)
        apri_gestione(page)
        expect(page.locator("#gestione-grafica")).to_contain_text(f"Solo alcune etichette sono affidate a: {studio['nome']}")
        nello_schermo(page)
    with nav.controllo("/app/wine/…", "Salva", "affidato tutto il lotto, anche l'etichetta fuori dall'elenco è dello studio"):
        page.locator("#gestione-grafica select").select_option(f"studio:{studio['id']}")
        page.locator("#gestione-grafica").get_by_role("button", name="Salva", exact=True).click()
        apri_gestione(page)
        expect(page.locator("#gestione-grafica")).to_contain_text(f"Assegnato a: {studio['nome']}")
        assert db.execute("""SELECT COUNT(*) AS n FROM label_collaborators lc JOIN wine_labels wl ON wl.id=lc.wine_label_id
                             WHERE wl.wine_id=%s AND lc.active AND lc.collaborator_user_id=%s""", (dati["w"], studio["id"])).fetchone()["n"] == 81
