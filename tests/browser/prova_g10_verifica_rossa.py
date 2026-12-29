"""TEMPORANEA: sul codice vecchio due controlli dell'aspetto non vengono raggiunti; qui si raggiungono da soli."""
import pytest
from aiuti_etichette import Errori, entra
from passi_comuni2 import persona, tabella_commissioni

pytestmark = pytest.mark.area("g10_aspetto")


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    tabella_commissioni(dsn)


def prova_rossa_tabella_e_vies(nav, db, cantina):
    page = nav.page
    with Errori() as errori:
        entra(nav, persona(db, "admin"))
        page.set_viewport_size({"width": 390 if "390" in nav.vista else 1280, "height": 900})
        page.goto(f"/admin/credits?q={cantina['id']}")
        page.locator("select[name=credit_type]").select_option("generic")
        page.locator("input[name=delta]").fill("2")
        page.locator("input[name=note]").fill("regalo per la fiera di primavera")
        page.get_by_role("button", name="Salva movimento").click()
        tabella = page.locator("table").last
        with errori.voce("tabella che non scorre"):
            assert tabella.evaluate("t => t.parentElement.scrollWidth - t.parentElement.clientWidth") <= 1
        with errori.voce("motivo leggibile"):
            assert "Aggiunti a mano: regalo per la fiera di primavera" in tabella.inner_text()


def prova_rossa_vies(nav, cantina):
    entra(nav, cantina)
    nav.page.goto("/app/billing-profile")
    assert "VIES, l'archivio europeo delle Partite IVA" in nav.page.locator("main").inner_text()
