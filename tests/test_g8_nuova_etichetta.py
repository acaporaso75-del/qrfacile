"""Nuova etichetta: l'amministratore sceglie prima la cantina, e lo studio scelto nel menu non resta senza risposta."""
import re

import pytest
from test_g4_accesso_vino_nuovo import assegnazioni, mondo  # noqa: F401 - mondo e' una fixture condivisa
from test_g5_admin_cantina import attiva, conta, pulsante
from test_g6_scelta_lotto import ETICHETTA, menu, whole
from test_g7_nuovo_lotto import campi, modo, tendina_studio

from qrfacile_app.g5_persona import ADMIN_CHOOSE

pytestmark = pytest.mark.integration
PRIMA = "Prima scegli la cantina"
AMBIGUO = "Hai scelto uno studio nel menu, ma il lavoro è rimasto alla cantina."


# ---------------------------------------------------------------- amministratore e cantina


@pytest.mark.parametrize("scelta", [None, "altra"])
def test_the_admin_reads_first_which_winery_to_choose(mondo, scelta):  # noqa: F811
    admin, vino = mondo.persona("admin"), mondo.vino(mondo.mia)
    attiva(mondo, admin, scelta and mondo.altra)
    html = whole(mondo, admin, f"{ETICHETTA}?wine_id={vino['id']}")
    assert f"{PRIMA} <b>Cantina Mia</b>" in html and ADMIN_CHOOSE in html and " disabled" in pulsante(html)
    attiva(mondo, admin, mondo.mia)
    html = whole(mondo, admin, f"{ETICHETTA}?wine_id={vino['id']}")
    assert PRIMA not in html and " disabled" not in pulsante(html)


def test_the_admin_reads_it_even_before_choosing_the_lot(mondo):  # noqa: F811
    admin = mondo.persona("admin")
    mondo.vino(mondo.mia)
    html = whole(mondo, admin, ETICHETTA)
    assert PRIMA in html and ADMIN_CHOOSE in html and " disabled" in pulsante(html)
    attiva(mondo, admin, mondo.mia)
    html = whole(mondo, admin, ETICHETTA)
    assert PRIMA not in html and " disabled" not in pulsante(html)


@pytest.mark.parametrize("scelta", [None, "altra"])
def test_the_server_creates_nothing_and_keeps_the_data(mondo, scelta):  # noqa: F811
    admin, vino = mondo.persona("admin"), mondo.vino(mondo.mia)
    attiva(mondo, admin, scelta and mondo.altra)
    dati = campi(vino, studio_work_mode="self")
    risposta = mondo.invia(admin, f"{ETICHETTA}/create", **dati)
    html = risposta.text
    assert risposta.status_code == 422 and f"{PRIMA} Cantina Mia." in html and "L’etichetta non è stata creata." in html
    assert (conta(mondo, "wine_labels"), conta(mondo, "label_collaborators")) == (0, 0)
    assert menu(html)[0] == str(vino["id"]) and '<option value="back" selected>' in html and '<option value="de" selected>' in html
    assert 'value="Retro &quot;export&quot;"' in html and f'value="{"k" * 32}"' in html
    # Scelta la cantina, lo stesso modulo rimasto aperto crea l'etichetta e la pagina di arrivo si apre.
    assert " disabled" not in pulsante(html)
    attiva(mondo, admin, mondo.mia)
    risposta = mondo.invia(admin, f"{ETICHETTA}/create", **dati)
    assert risposta.status_code == 303 and conta(mondo, "wine_labels") == 1
    assert mondo.apre(admin, risposta.headers["location"]).status_code == 200


def test_the_others_never_read_it(mondo):  # noqa: F811
    persona, vino = mondo.persona("studio"), mondo.vino(mondo.mia)
    mondo.collega(persona, mondo.mia)
    for chi in (persona, mondo.mia["titolare"]):
        for indirizzo in (ETICHETTA, f"{ETICHETTA}?wine_id={vino['id']}"):
            html = whole(mondo, chi, indirizzo)
            assert PRIMA not in html and " disabled" not in pulsante(html)


# ---------------------------------------------------------------- studio nel menu, lavoro alla cantina


@pytest.mark.parametrize("ruolo", ["winery", "admin"])
@pytest.mark.parametrize("poi", ["studio", "cantina"])
def test_a_studio_chosen_only_in_the_menu_is_not_ignored(mondo, ruolo, poi):  # noqa: F811
    chi = mondo.mia["titolare"] if ruolo == "winery" else mondo.persona("admin")
    if ruolo == "admin":
        attiva(mondo, chi, mondo.mia)
    vino, studio = mondo.vino(mondo.mia), mondo.persona("studio")
    mondo.collega(studio, mondo.mia)
    risposta = mondo.invia(chi, f"{ETICHETTA}/create", **campi(vino, studio_work_mode="self", assigned_studio_user_id=studio["id"]))
    html = risposta.text
    assert risposta.status_code == 422 and AMBIGUO in html and "L’etichetta non è stata creata." in html
    assert (conta(mondo, "wine_labels"), conta(mondo, "label_collaborators")) == (0, 0)
    apertura, scelto, _ = tendina_studio(html)
    assert scelto == str(studio["id"]) and 'aria-invalid="true"' in apertura and modo(html) == ["self"]
    assert '<details class="newWineStudioDetails" open>' in html
    assert menu(html)[0] == str(vino["id"]) and '<option value="back" selected>' in html and '<option value="de" selected>' in html
    assert 'value="Retro &quot;export&quot;"' in html and f'value="{"k" * 32}"' in html
    corretto = {"assigned_studio_user_id": studio["id"]} if poi == "studio" else {"studio_work_mode": "self", "assigned_studio_user_id": 0}
    assert mondo.invia(chi, f"{ETICHETTA}/create", **campi(vino, **corretto)).status_code == 303
    assert conta(mondo, "wine_labels") == 1
    assert assegnazioni(mondo, vino) == ([(studio["id"], True, True, False)] if poi == "studio" else [])


def test_the_page_joins_the_menu_and_the_choice(mondo):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    html = mondo.apre(mondo.mia["titolare"], f"{ETICHETTA}?wine_id={vino['id']}").text
    assert re.search(r"(?s)<script>[^<]*assigned_studio_user_id[^<]*studio_work_mode[^<]*</script>", html)
