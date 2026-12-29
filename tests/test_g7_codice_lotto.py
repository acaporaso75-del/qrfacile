"""Lotto senza codice e vino senza nome: scheda e controllo finale dicono la stessa cosa, e quella vera."""
import re

import pytest

from qrfacile_app import guided_flow, wine_hub_ui
from tests.test_g5_testi_studio import words
from tests.test_ux_controllo_pubblicazione import STATES, site  # noqa: F401 - fixture condivisa

HUB, REVIEW = "/app/wine/71", "/app/wine/71/review"
PUBLISH = 'action="/app/wine/71/publish"'
READY = {"has_front_image": True, "missing": [], "published": False}


@pytest.fixture
def ready(site, monkeypatch):  # noqa: F811
    """Vino con tutti i dati obbligatori; ``act`` sceglie chi lo guarda e se puo' modificare."""
    for statement in STATES["completo"][1]:
        site.db.execute(statement)
    site.db.execute("UPDATE users SET admin_active_winery_id=11 WHERE id=5")
    site.db.execute("""CREATE TEMP TABLE label_collaborators(
        wine_label_id int,collaborator_user_id int,can_view bool,active bool,can_export bool)""")
    monkeypatch.setattr(wine_hub_ui, "_studio_can_access_wine", lambda *a: True)

    def act(role, can_edit=True):
        site.user.update({"id": {"winery": 1, "admin": 5, "studio": 3}[role], "role": role})
        for name in ("wine_hub_ui", "wine_flow_ui"):
            monkeypatch.setattr(f"qrfacile_app.{name}._can_edit", lambda *a: can_edit)
        return site

    return act


def state_card(html):
    return html.split('id="stato-etichetta"', 1)[1].split("wineComplianceCenter", 1)[0]


@pytest.mark.parametrize("lot", ["", "L1"])
def test_the_lot_code_does_not_change_the_steps(lot):
    done = guided_flow.completion_from_missing(wine_name="Aglianico", lot=lot, **READY)
    assert done == {"wine", "ingredients", "nutrition", "recycling", "images", "review"}


@pytest.mark.parametrize("name", ["", "   "])
def test_the_name_is_still_needed(name):
    assert not {"wine", "review"} & guided_flow.completion_from_missing(wine_name=name, lot="L1", **READY)


@pytest.mark.integration
@pytest.mark.parametrize("lot", ["''", "NULL"])
@pytest.mark.parametrize("role", ["winery", "admin", "studio"])
def test_without_lot_code_nothing_is_missing(ready, role, lot):
    site = ready(role)  # noqa: F811
    site.db.execute(f"UPDATE qr_wines SET lot={lot}")
    card, review = state_card(site.get(HUB)), site.get(REVIEW)
    assert "Dati mancanti" not in card and "Etichetta pronta per la pubblicazione" in card
    assert "Tutti i dati obbligatori sono presenti" in review
    assert "review" in guided_flow.completed_steps(71)
    can_publish = role != "studio"
    assert (PUBLISH in card) is can_publish and (PUBLISH in review) is can_publish
    assert ("Vai al controllo finale" in card) is not can_publish
    if can_publish:
        assert site.publish().startswith("/app/wine/71/complete")
        assert "100% completo" in state_card(site.get(HUB))


@pytest.mark.integration
def test_without_lot_code_the_first_real_gap_is_opened(ready):
    site = ready("winery")  # noqa: F811
    site.db.execute("UPDATE qr_wines SET lot=''")
    site.db.execute("DELETE FROM wine_nutrition")
    card = state_card(site.get(HUB))
    assert re.search(r'href="/app/wine/71/compliance#nutrizione">Continua compilazione', card)
    assert "vino" not in words(card.split("Dati mancanti:", 1)[1].split("</div>", 1)[0])


@pytest.mark.integration
@pytest.mark.parametrize("status", ["bozza", "attiva"])
@pytest.mark.parametrize("role", ["winery", "admin", "studio"])
def test_without_name_the_page_says_who_can_add_it(ready, role, status):
    site = ready(role)  # noqa: F811
    site.db.execute("UPDATE qr_wines SET wine_name=''")
    site.db.execute("UPDATE qr_items SET status=%s WHERE id=61", (status,))
    assert "Dati mancanti: nome del vino" in words(state_card(site.get(HUB)))
    review = site.get(REVIEW)
    card = review.split("Stato:", 1)[1].split("<figure", 1)[0].split("Immagine fronte", 1)[0]
    assert "chiedi all’assistenza di aggiungerlo" in words(card) and "codice pagina synthetic" in words(card)
    assert re.search(r'<li><a href="/support"><b>Nome del vino</b>', card)
    assert re.search(r'btn-primary" href="/support">Scrivi all’assistenza<', card)
    assert 'href="/app/wine/71"' not in card and "Completa i dati" not in card and PUBLISH not in review
    assert ("Il vino è pubblicato, ma" in card) is (status == "attiva")
    if status == "attiva":
        assert "Manca il nome del vino: nel controllo finale leggi come farlo aggiungere." in words(site.get("/app/wine/71/complete"))


@pytest.mark.integration
def test_without_name_who_can_only_look_is_sent_to_the_winery(ready):
    site = ready("studio", can_edit=False)  # noqa: F811
    site.db.execute("UPDATE qr_wines SET wine_name=''")
    hub, review = words(state_card(site.get(HUB))), site.get(REVIEW)
    assert "nome del vino" in hub and "permesso di modifica" not in hub and "Vai al controllo finale" in hub
    text = words(review)
    assert "Manca il nome del vino. Avvisa la cantina: può chiedere all’assistenza di aggiungerlo." in text
    assert "permesso di modifica" not in text and "Scrivi all’assistenza" not in text


@pytest.mark.integration
def test_the_data_that_can_be_written_come_before_the_name(ready):
    site = ready("winery")  # noqa: F811
    site.db.execute("UPDATE qr_wines SET wine_name=''")
    site.db.execute("UPDATE wine_nutrition SET energy_kj=-300")
    review = site.get(REVIEW)
    assert re.search(r'href="/app/wine/71/compliance#nutrizione">Completa i dati<', review)
    assert '<li><a href="/support"><b>Nome del vino</b>' in review


@pytest.mark.integration
def test_the_server_still_refuses_a_wine_without_name(ready):
    site = ready("winery")  # noqa: F811
    site.db.execute("UPDATE qr_wines SET wine_name=''")
    assert "Prima di pubblicare completa: nome del vino." in words(site.get(site.publish()))
    assert site.db.execute("SELECT status FROM qr_items WHERE id=61").fetchone()[0] == "bozza"
