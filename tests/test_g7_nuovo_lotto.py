"""Nuova etichetta senza lo studio scelto: si corregge senza riscrivere. Nuovo lotto: dal vino arriva solo il nome, e la pagina lo dice."""
import re

import pytest
from test_g4_accesso_vino_nuovo import assegnazioni, mondo, senza_diritto  # noqa: F401 - mondo e' una fixture condivisa
from test_g5_admin_cantina import attiva, conta, proposta
from test_g6_scelta_lotto import ETICHETTA, LOTTO, link, menu, numeri, whole

from qrfacile_app import premium_ui

pytestmark = pytest.mark.integration
SCEGLI = "Scegli lo studio a cui affidare l’etichetta, oppure lascia il lavoro alla cantina. L’etichetta non è stata creata."


def tendina_studio(html):
    """(apertura della tendina, studio proposto, studi offerti)."""
    tendina = re.search(r'(?s)<select[^>]*name="assigned_studio_user_id"[^>]*>.*?</select>', html)[0]
    voci = re.findall(r"<option value='([^']*)'([^>]*)>", tendina)
    return tendina.split(">", 1)[0], next((v for v, altro in voci if "selected" in altro), voci[0][0]), {v for v, _ in voci}


def modo(html):
    return re.findall(r'<input type="radio" name="studio_work_mode" value="(\w+)"[^>]*\bchecked\b', html)


def campi(vino, **altri):
    return {"wine_id": vino["id"], "label_type": "back", "language": "de", "title_override": 'Retro "export"',
            "studio_work_mode": "connected", "creation_key": "k" * 32, **altri}


@pytest.mark.parametrize("ruolo", ["winery", "admin"])
def test_without_the_studio_the_form_comes_back_with_the_data(mondo, ruolo):  # noqa: F811
    chi = mondo.mia["titolare"] if ruolo == "winery" else mondo.persona("admin")
    if ruolo == "admin":
        attiva(mondo, chi, mondo.mia)
    vino, altro, studio = mondo.vino(mondo.mia), mondo.vino(mondo.mia), mondo.persona("studio")
    mondo.collega(studio, mondo.mia)
    risposta = mondo.invia(chi, f"{ETICHETTA}/create", **campi(vino, assigned_studio_user_id=0, invite_studio_email="nuovo@example.com"))
    html = risposta.text
    assert risposta.status_code == 422 and SCEGLI in html
    assert (conta(mondo, "wine_labels"), conta(mondo, "label_collaborators"), conta(mondo, "invites")) == (0, 0, 0)
    assert menu(html) == (str(vino["id"]), numeri(vino, altro))
    assert '<option value="back" selected>' in html and '<option value="de" selected>' in html
    assert 'value="Retro &quot;export&quot;"' in html and f'value="{"k" * 32}"' in html
    assert '<details class="newWineStudioDetails" open>' in html and modo(html) == ["connected"]
    apertura, scelto, offerti = tendina_studio(html)
    assert 'aria-invalid="true"' in apertura and scelto == "0" and offerti == {"0", str(studio["id"])}
    assert ('value="nuovo@example.com"' in html) is (ruolo == "winery")
    # Scelto lo studio, lo stesso modulo crea una sola etichetta affidata, anche se inviato due volte.
    for _ in range(2):
        assert mondo.invia(chi, f"{ETICHETTA}/create", **campi(vino, assigned_studio_user_id=studio["id"])).status_code == 303
    assert conta(mondo, "wine_labels") == 1 and assegnazioni(mondo, vino) == [(studio["id"], True, True, False)]


@pytest.mark.parametrize("caso", ["altra-cantina", "revocato", "vista-tolta", "mai-collegato"])
def test_a_studio_no_longer_connected_is_neither_used_nor_shown(mondo, caso):  # noqa: F811
    vino, persona = mondo.vino(mondo.mia), senza_diritto(mondo, caso, "studio")
    risposta = mondo.invia(mondo.mia["titolare"], f"{ETICHETTA}/create", **campi(vino, assigned_studio_user_id=persona["id"]))
    html = risposta.text
    assert risposta.status_code == 422 and SCEGLI in html and conta(mondo, "wine_labels") == 0
    assert persona["email"] not in html and tendina_studio(html)[1:] == ("0", {"0"})
    # Nessuno studio da scegliere: resta la scelta che si può inviare.
    assert modo(html) == ["self"] and 'value="Retro &quot;export&quot;"' in html


def test_the_studio_already_chosen_is_kept_after_another_error(mondo):  # noqa: F811
    vino, studio = mondo.vino(mondo.mia), mondo.persona("studio")
    mondo.collega(studio, mondo.mia)
    html = mondo.invia(mondo.mia["titolare"], f"{ETICHETTA}/create", **campi(
        vino, studio_work_mode="invite", invite_studio_email="studio", assigned_studio_user_id=studio["id"])).text
    apertura, scelto, _ = tendina_studio(html)
    assert modo(html) == ["invite"] and scelto == str(studio["id"]) and "aria-invalid" not in apertura


def test_the_page_opens_as_before(mondo):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    mondo.collega(mondo.persona("studio"), mondo.mia)
    html = whole(mondo, mondo.mia["titolare"], f"{ETICHETTA}?wine_id={vino['id']}")
    assert modo(html) == ["self"] and '<details class="newWineStudioDetails">' in html
    assert "Dal Centro inviti puoi invitare anche un collaboratore." in html
    assert re.search(r"<option[^>]*value=['\"]collaborator['\"]", whole(mondo, mondo.mia["titolare"], "/app/invitations"))
    assert tendina_studio(html)[1] == "0" and "aria-invalid" not in tendina_studio(html)[0]


# ---------------------------------------------------------------- nuovo lotto


def test_the_new_lot_takes_only_the_name_and_says_so(mondo):  # noqa: F811
    titolare, prima = mondo.mia["titolare"], mondo.vino(mondo.mia, "Fiano")
    master = mondo.uno("INSERT INTO wines_master (winery_id,name,created_at,updated_at) VALUES (%s,'Fiano',1,1) RETURNING id",
                       (mondo.mia["id"],))
    mondo.db.execute("UPDATE qr_wines SET wine_master_id=%s, vintage='2023', alcohol='13', volume_ml=375 WHERE id=%s", (master, prima["id"]))
    mondo.db.execute("INSERT INTO wine_nutrition (wine_id,energy_kj,energy_kcal) VALUES (%s,312,75)", (prima["id"],))
    mondo.db.execute("INSERT INTO wine_allergens (wine_id,custom_text) VALUES (%s,'Solfiti')", (prima["id"],))
    mondo.db.execute("INSERT INTO credit_ledger (user_id,credit_type,delta,reason,created_at) VALUES (%s,'wine',3,'prova',1)",
                     (titolare["id"],))
    html = " ".join(whole(mondo, titolare, LOTTO).split())
    assert "Dal vino scelto il lotto prende solo il nome: gli altri dati li aggiungi tu." in html and "vengono copiati" not in html
    assert "È facoltativo." in html and "resta da completare" not in html
    assert "studio_work_mode" not in html and "assigned_studio_user_id" not in html
    risposta = mondo.invia(titolare, LOTTO, winery_id=mondo.mia["id"], wine_master_id=master, volume_ml="750")
    assert risposta.status_code == 303
    lotto = mondo.db.execute("""SELECT id, wine_name, wine_master_id, vintage, lot, alcohol, volume_ml FROM qr_wines
                                ORDER BY id DESC LIMIT 1""").fetchone()
    nuovo = lotto.pop("id")
    assert nuovo != prima["id"]
    assert lotto == {"wine_name": "Fiano", "wine_master_id": master, "vintage": None, "lot": None, "alcohol": None, "volume_ml": 750}
    for tabella in ("wine_nutrition", "wine_allergens"):
        assert mondo.uno(f"SELECT count(*) FROM {tabella} WHERE wine_id=%s", (nuovo,)) == 0


def test_the_lot_code_is_needed_only_with_an_ean(mondo, monkeypatch):  # noqa: F811
    monkeypatch.setattr(premium_ui, "gs1_enabled", lambda request: True)
    assert "È facoltativo, ma serve se scegli un formato con codice EAN." in whole(mondo, mondo.mia["titolare"], LOTTO)


def test_admin_with_a_single_winery_finds_it_already_chosen(mondo):  # noqa: F811
    admin = mondo.persona("admin")
    attiva(mondo, admin, None)
    assert link(whole(mondo, admin, ETICHETTA), "Crea un lotto") == LOTTO
    mondo.db.execute("DELETE FROM wineries WHERE id=%s", (mondo.altra["id"],))
    indirizzo = link(whole(mondo, admin, ETICHETTA), "Crea un lotto")
    assert indirizzo == f"{LOTTO}?winery_id={mondo.mia['id']}"
    assert proposta(whole(mondo, admin, indirizzo)) == str(mondo.mia["id"])
