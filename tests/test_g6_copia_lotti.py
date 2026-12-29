"""Un'etichetta in più deve avere un QR che apre la pagina del suo vino."""
import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g4_sola_vista import fill

pytestmark = pytest.mark.integration
COPIA = "/app/bulk/clone"


@pytest.mark.parametrize("ruolo", ["winery", "studio", "collaborator", "admin"])
def test_nessuna_etichetta_ha_un_qr_che_non_apre_la_pagina(mondo, ruolo):  # noqa: F811
    titolare, vino = mondo.mia["titolare"], mondo.vino(mondo.mia)
    fill(mondo, vino, front=True, published=True)
    persona = titolare if ruolo == "winery" else mondo.persona(ruolo)
    if ruolo in ("studio", "collaborator"):
        mondo.collega(persona, mondo.mia)
    etichetta = mondo.etichetta(vino, persona if ruolo in ("studio", "collaborator") else None)
    assert mondo.apre(titolare, f"/preview/{vino['slug']}").status_code == 200  # il QR di partenza funziona
    mondo.invia(persona, COPIA, label_id=etichetta, lots="L24-001\nL24-002")
    righe = mondo.db.execute(
        """SELECT i.slug, q.id AS vino FROM wine_labels w JOIN qr_items i ON i.id=w.qr_item_id
           LEFT JOIN qr_wines q ON q.qr_item_id=i.id ORDER BY w.id""").fetchall()
    stati = [mondo.apre(titolare, f"/preview/{r['slug']}").status_code for r in righe]
    senza_vino = sum(r["vino"] is None for r in righe)
    assert (senza_vino, set(stati)) == (0, {200}), f"etichette {len(righe)}, QR senza vino {senza_vino}, risposte {stati}"
