"""Nuova etichetta: il lotto e la cantina non sono mai scelti di nascosto, e un invito sbagliato si corregge prima di creare."""
import re
from html import unescape

import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g4_sola_vista import ROLES, whole
from test_g5_admin_cantina import attiva, conta, proposta, pulsante

pytestmark = pytest.mark.integration
VINO_NUOVO, LOTTO, ETICHETTA = "/app/new-wine-master", "/app/new-wine", "/app/new-label"
SCEGLI, EMAIL = "Scegli il lotto a cui collegare l’etichetta.", "Scrivi un’email valida per lo studio da invitare."


def menu(html):
    """(lotto che il browser invierebbe, lotti offerti): "" vuol dire che va scelto, e il modulo non parte."""
    tendina = re.search(r'(?s)<select[^>]*name="wine_id"[^>]*>.*?</select>', html)[0]
    voci = re.findall(r"<option value='([^']*)'([^>]*)>", tendina)
    assert " required" in tendina.split(">", 1)[0] and voci
    return next((v for v, altro in voci if "selected" in altro), voci[0][0]), {v for v, _ in voci if v}


def numeri(*vini):
    return {str(v["id"]) for v in vini}


def link(html, testo):
    trovato = re.search(rf'<a\b[^>]*href="([^"]*)"[^>]*>{testo}</a>', html)
    return trovato and trovato[1]


def seconda_cantina(mondo):  # noqa: F811
    """Un'altra cantina dello stesso titolare."""
    titolare = mondo.mia["titolare"]
    return {"titolare": titolare, "nome": "Cantina Seconda", "id": mondo.uno(
        "INSERT INTO wineries (owner_user_id,name,created_at) VALUES (%s,'Cantina Seconda',1) RETURNING id", (titolare["id"],))}


# ---------------------------------------------------------------- quale lotto


def test_one_lot_is_proposed_more_lots_are_chosen(mondo):  # noqa: F811
    titolare, primo = mondo.mia["titolare"], mondo.vino(mondo.mia, "Aglianico")
    assert menu(whole(mondo, titolare, ETICHETTA)) == (str(primo["id"]), numeri(primo))
    secondo = mondo.vino(mondo.mia, "Falanghina")
    assert menu(whole(mondo, titolare, ETICHETTA)) == ("", numeri(primo, secondo))
    for vino in (primo, secondo):
        assert menu(whole(mondo, titolare, f"{ETICHETTA}?wine_id={vino['id']}")) == (str(vino["id"]), numeri(primo, secondo))


@ROLES
def test_who_works_for_more_wineries_chooses_the_lot(mondo, role):  # noqa: F811
    persona = mondo.persona(role)
    vini = [mondo.vino(cantina) for cantina in (mondo.mia, mondo.altra)]
    for cantina in (mondo.mia, mondo.altra):
        mondo.collega(persona, cantina)
    assert menu(whole(mondo, persona, ETICHETTA)) == ("", numeri(*vini))


def test_admin_sees_the_lots_of_the_active_winery(mondo):  # noqa: F811
    admin = mondo.persona("admin")
    miei, altrui = [mondo.vino(mondo.mia), mondo.vino(mondo.mia)], mondo.vino(mondo.altra)
    assert menu(whole(mondo, admin, ETICHETTA)) == ("", numeri(*miei, altrui))
    attiva(mondo, admin, mondo.mia)
    html = whole(mondo, admin, ETICHETTA)
    assert menu(html) == ("", numeri(*miei)) and "Lavori per <b>Cantina Mia</b>" in html
    attiva(mondo, admin, mondo.altra)
    assert menu(whole(mondo, admin, ETICHETTA)) == (str(altrui["id"]), numeri(altrui))
    # Il lotto indicato nell'indirizzo vale più della cantina attiva.
    assert menu(whole(mondo, admin, f"{ETICHETTA}?wine_id={miei[0]['id']}")) == (str(miei[0]["id"]), numeri(*miei))


def test_the_lot_of_the_address_is_there_even_in_a_very_long_list(mondo):  # noqa: F811
    ultimo = mondo.vino(mondo.mia, "Zibibbo")
    mondo.db.execute("""
        WITH qr AS (INSERT INTO qr_items (owner_user_id,winery_id,qr_type,status,slug,created_at,updated_at)
                    SELECT %s,%s,'cantina','bozza','TANTI'||n,1,1 FROM generate_series(1,400) n RETURNING id)
        INSERT INTO qr_wines (qr_item_id,winery_id,wine_name,lot,expires_at,created_at,updated_at)
        SELECT id,%s,'Aglianico','L'||id,4000000000,1,1 FROM qr""", (mondo.mia["titolare"]["id"], mondo.mia["id"], mondo.mia["id"]))
    scelto, _ = menu(whole(mondo, mondo.mia["titolare"], f"{ETICHETTA}?wine_id={ultimo['id']}"))
    assert scelto == str(ultimo["id"])


@pytest.mark.parametrize("valore", [None, "", " ", "0", "abc", "-1", "9" * 30])
def test_the_server_asks_for_the_lot_and_keeps_the_data(mondo, valore):  # noqa: F811
    vini = [mondo.vino(mondo.mia), mondo.vino(mondo.mia)]
    campi = {"label_type": "back", "language": "de", "title_override": 'Retro "export"', "creation_key": "k" * 32}
    if valore is not None:
        campi["wine_id"] = valore
    risposta = mondo.invia(mondo.mia["titolare"], f"{ETICHETTA}/create", **campi)
    assert risposta.status_code == 422 and SCEGLI in risposta.text and conta(mondo, "wine_labels") == 0
    assert menu(risposta.text) == ("", numeri(*vini))
    assert '<option value="back" selected>' in risposta.text and '<option value="de" selected>' in risposta.text
    assert 'value="Retro &quot;export&quot;"' in risposta.text and f'value="{"k" * 32}"' in risposta.text


# ---------------------------------------------------------------- nessun lotto


def test_without_lots_the_page_says_what_to_do(mondo):  # noqa: F811
    html = whole(mondo, mondo.mia["titolare"], ETICHETTA)
    assert "Crea prima il lotto" in html and link(html, "Crea un lotto") == LOTTO and " disabled" in pulsante(html)
    admin = mondo.persona("admin")
    attiva(mondo, admin, mondo.altra)
    assert link(whole(mondo, admin, ETICHETTA), "Crea un lotto") == f"{LOTTO}?winery_id={mondo.altra['id']}"
    mondo.vino(mondo.mia)
    html = whole(mondo, mondo.mia["titolare"], ETICHETTA)
    assert link(html, "Crea un lotto") is None and " disabled" not in pulsante(html)


@ROLES
def test_without_lots_who_collaborates_reads_whom_to_ask(mondo, role):  # noqa: F811
    persona = mondo.persona(role)
    mondo.etichetta(mondo.vino(mondo.mia))
    legame = mondo.collega(persona, mondo.mia)
    html = whole(mondo, persona, ETICHETTA)
    assert "chiedi alla cantina di affidartene uno" in html
    assert link(html, "Crea un lotto") == f"{LOTTO}?winery_id={mondo.mia['id']}"
    mondo.db.execute("UPDATE studio_clients SET can_create=FALSE WHERE id=%s", (legame,))
    html = whole(mondo, persona, ETICHETTA)
    assert "chiedi alla cantina il permesso di creare" in html and link(html, "Crea un lotto") is None


# ---------------------------------------------------------------- invito con l'email sbagliata


@pytest.mark.parametrize("email", ["", "studio", "studio@esempio", "mario.rossi@esempio", "a@b@example.invalid", "studio@.invalid"])
def test_a_wrong_invitation_stops_before_the_label(mondo, email):  # noqa: F811
    vino, altro = mondo.vino(mondo.mia), mondo.vino(mondo.mia)
    campi = {"wine_id": vino["id"], "label_type": "back", "language": "fr", "title_override": "Retro",
             "studio_work_mode": "invite", "creation_key": "k" * 32}
    risposta = mondo.invia(mondo.mia["titolare"], f"{ETICHETTA}/create", **campi, invite_studio_email=email)
    html = risposta.text
    assert risposta.status_code == 422 and EMAIL in html
    assert (conta(mondo, "wine_labels"), conta(mondo, "invites")) == (0, 0)
    assert menu(html) == (str(vino["id"]), numeri(vino, altro))
    assert '<option value="back" selected>' in html and '<option value="fr" selected>' in html and 'value="Retro"' in html
    assert re.search(r'<details class="newWineStudioDetails" open>', html) and 'value="invite" checked' in html
    campo = re.search(r'<input[^>]*name="invite_studio_email"[^>]*>', html)[0]
    assert unescape(re.search(r'\bvalue="([^"]*)"', campo)[1]) == email and 'aria-invalid="true"' in campo
    # Corretta l'email, lo stesso modulo crea una sola etichetta con il suo invito, anche se inviato due volte.
    for _ in range(2):
        assert mondo.invia(mondo.mia["titolare"], f"{ETICHETTA}/create", **campi,
                           invite_studio_email=" Nuovo@example.com ").status_code == 303
    assert conta(mondo, "wine_labels") == 1
    assert [r["invitee_email"] for r in mondo.db.execute("SELECT invitee_email FROM invites")] == ["nuovo@example.com"]


def test_a_written_email_without_the_invitation_changes_nothing(mondo):  # noqa: F811
    risposta = mondo.invia(mondo.mia["titolare"], f"{ETICHETTA}/create", wine_id=mondo.vino(mondo.mia)["id"],
                           studio_work_mode="self", invite_studio_email="studio")
    assert risposta.status_code == 303 and (conta(mondo, "wine_labels"), conta(mondo, "invites")) == (1, 0)


def test_a_wrong_invitation_stops_before_the_lot(mondo):  # noqa: F811
    titolare = mondo.mia["titolare"]
    master = mondo.uno("INSERT INTO wines_master (winery_id,name,created_at,updated_at) VALUES (%s,'Fiano',1,1) RETURNING id",
                       (mondo.mia["id"],))
    mondo.db.execute("INSERT INTO credit_ledger (user_id,credit_type,delta,reason,created_at) VALUES (%s,'wine',3,'prova',1)",
                     (titolare["id"],))
    campi = {"winery_id": mondo.mia["id"], "wine_master_id": master, "volume_ml": "750", "lot": "L77", "studio_work_mode": "invite"}
    risposta = mondo.invia(titolare, LOTTO, **campi, invite_studio_email="studio@esempio")
    assert risposta.status_code == 422 and EMAIL in risposta.text and 'value="L77"' in risposta.text
    assert (conta(mondo, "qr_wines"), conta(mondo, "invites"), conta(mondo, "credit_ledger")) == (0, 0, 1)


# ---------------------------------------------------------------- dalla nuova etichetta al nuovo lotto


@pytest.mark.parametrize("role", ["admin", "studio", "collaborator"])
def test_the_new_lot_starts_from_the_chosen_winery(mondo, role):  # noqa: F811
    persona = mondo.persona(role)
    if role != "admin":
        for cantina in (mondo.mia, mondo.altra):
            mondo.collega(persona, cantina)
    assert link(whole(mondo, persona, VINO_NUOVO), "Crea subito un lotto") == LOTTO
    indirizzo = link(whole(mondo, persona, f"{VINO_NUOVO}?winery_id={mondo.altra['id']}"), "Crea subito un lotto")
    assert indirizzo == f"{LOTTO}?winery_id={mondo.altra['id']}"
    assert proposta(whole(mondo, persona, indirizzo)) == str(mondo.altra["id"])


# ---------------------------------------------------------------- titolare con più cantine


def test_the_owner_of_more_wineries_chooses(mondo):  # noqa: F811
    titolare, seconda = mondo.mia["titolare"], seconda_cantina(mondo)
    for pagina in (VINO_NUOVO, LOTTO):
        html = whole(mondo, titolare, pagina)
        assert proposta(html) == "" and "Cantina Mia" in html and "Cantina Seconda" in html and "Cantina Altra" not in html
        for cantina in (mondo.mia, seconda):
            assert proposta(whole(mondo, titolare, f"{pagina}?winery_id={cantina['id']}")) == str(cantina["id"])
        assert mondo.apre(titolare, f"{pagina}?winery_id={mondo.altra['id']}").status_code == 403
    vini = [mondo.vino(mondo.mia), mondo.vino(seconda)]
    assert menu(whole(mondo, titolare, ETICHETTA)) == ("", numeri(*vini))
    for vino in vini:
        assert mondo.apre(titolare, f"{ETICHETTA}?wine_id={vino['id']}").status_code == 200
        assert mondo.invia(titolare, f"{ETICHETTA}/create", wine_id=vino["id"]).status_code == 303
    assert mondo.invia(titolare, f"{ETICHETTA}/create", wine_id=mondo.vino(mondo.altra)["id"]).status_code == 403


def test_the_owner_of_one_winery_still_has_nothing_to_choose(mondo):  # noqa: F811
    titolare = mondo.mia["titolare"]
    assert proposta(whole(mondo, titolare, VINO_NUOVO)) == str(mondo.mia["id"])
    assert f'<input type="hidden" name="winery_id" value="{mondo.mia["id"]}">' in whole(mondo, titolare, LOTTO)
