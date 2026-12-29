"""Nuova etichetta e nuovo lotto: la cantina proposta è quella giusta, altrimenti la si sceglie; gli inviti li manda la cantina."""
import re

import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g4_sola_vista import ROLES, whole

pytestmark = pytest.mark.integration
VINO_NUOVO, LOTTO, ETICHETTA = "/app/new-wine-master", "/app/new-wine", "/app/new-label"
CHIEDI = "Per creare un’etichetta chiedi alla cantina il permesso di creare."
INVITA_LA_CANTINA = "l’invito lo manda la cantina dal suo Centro inviti"


def proposta(html):
    """La cantina che il browser invierebbe senza toccare il menu: "" vuol dire che va scelta, e il modulo non parte."""
    menu = re.search(r'(?s)<select[^>]*name="winery_id"[^>]*>.*?</select>', html)[0]
    voci = re.findall(r"<option value='([^']*)'([^>]*)>", menu)
    assert " required" in menu.split(">", 1)[0] and voci
    return next((valore for valore, altro in voci if "selected" in altro), voci[0][0])


def attiva(mondo, admin, cantina):  # noqa: F811
    mondo.db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina and cantina["id"], admin["id"]))


def conta(mondo, tabella):  # noqa: F811
    return mondo.uno(f"SELECT count(*) FROM {tabella}")


# ---------------------------------------------------------------- quale cantina


def test_admin_finds_the_active_winery(mondo):  # noqa: F811
    admin = mondo.persona("admin")
    assert proposta(whole(mondo, admin, VINO_NUOVO)) == ""
    for cantina in (mondo.mia, mondo.altra):
        attiva(mondo, admin, cantina)
        assert proposta(whole(mondo, admin, VINO_NUOVO)) == str(cantina["id"])
        # La cantina indicata nell'indirizzo vale più di quella attiva.
        assert proposta(whole(mondo, admin, f"{VINO_NUOVO}?winery_id={mondo.mia['id']}")) == str(mondo.mia["id"])


def test_admin_chooses_even_when_there_is_one_winery(mondo):  # noqa: F811
    mondo.db.execute("DELETE FROM wineries WHERE id=%s", (mondo.altra["id"],))
    assert proposta(whole(mondo, mondo.persona("admin"), VINO_NUOVO)) == ""


@ROLES
def test_who_works_for_more_wineries_chooses(mondo, role):  # noqa: F811
    persona = mondo.persona(role)
    mondo.collega(persona, mondo.mia)
    assert proposta(whole(mondo, persona, VINO_NUOVO)) == str(mondo.mia["id"])
    mondo.collega(persona, mondo.altra)
    assert proposta(whole(mondo, persona, VINO_NUOVO)) == ""
    assert proposta(whole(mondo, persona, f"{VINO_NUOVO}?winery_id={mondo.altra['id']}")) == str(mondo.altra["id"])


@ROLES
def test_a_winery_that_does_not_let_create_is_not_replaced_in_silence(mondo, role):  # noqa: F811
    persona = mondo.persona(role)
    mondo.collega(persona, mondo.mia, crea=False)
    mondo.collega(persona, mondo.altra)
    assert proposta(whole(mondo, persona, f"{VINO_NUOVO}?winery_id={mondo.mia['id']}")) == ""


def test_the_owner_has_nothing_to_choose(mondo):  # noqa: F811
    assert proposta(whole(mondo, mondo.mia["titolare"], VINO_NUOVO)) == str(mondo.mia["id"])


def test_a_missing_name_keeps_the_chosen_winery(mondo):  # noqa: F811
    admin = mondo.persona("admin")
    attiva(mondo, admin, mondo.altra)
    risposta = mondo.invia(admin, VINO_NUOVO, winery_id=mondo.mia["id"], name="  ")
    html = whole(mondo, admin, risposta.headers["location"])
    assert "Nome obbligatorio" in html and proposta(html) == str(mondo.mia["id"])


@pytest.mark.parametrize("role", ["admin", "studio", "collaborator"])
def test_the_new_lot_never_chooses_the_winery(mondo, role):  # noqa: F811
    persona = mondo.persona(role)
    if role != "admin":
        for cantina in (mondo.mia, mondo.altra):
            mondo.collega(persona, cantina)
    assert proposta(whole(mondo, persona, LOTTO)) == ""


@pytest.mark.parametrize("role", ["admin", "studio", "collaborator"])
def test_from_the_lot_the_new_wine_stays_in_the_same_winery(mondo, role):  # noqa: F811
    persona = mondo.persona(role)
    if role == "admin":
        attiva(mondo, persona, mondo.altra)
    else:
        for cantina in (mondo.mia, mondo.altra):
            mondo.collega(persona, cantina)
    html = re.search(r"(?s)<main\b.*</main>", whole(mondo, persona, f"{LOTTO}?winery_id={mondo.mia['id']}"))[0]
    indirizzi = set(re.findall(r"""href=["'](/app/new-wine-master[^"']*)""", html))
    assert indirizzi
    for indirizzo in indirizzi:
        assert proposta(whole(mondo, persona, indirizzo)) == str(mondo.mia["id"])


# ---------------------------------------------------------------- etichetta senza il permesso di creare


def pulsante(html):
    return re.search(r"<button[^>]*>Crea etichetta</button>", html)[0]


@ROLES
def test_new_label_is_off_without_the_permission_to_create(mondo, role):  # noqa: F811
    persona, vino = mondo.persona(role), mondo.vino(mondo.mia)
    legame = mondo.collega(persona, mondo.mia, crea=False)
    mondo.etichetta(vino, persona)
    for indirizzo in (ETICHETTA, f"{ETICHETTA}?wine_id={vino['id']}"):
        html = whole(mondo, persona, indirizzo)
        assert CHIEDI in html and " disabled" in pulsante(html)
    assert mondo.invia(persona, f"{ETICHETTA}/create", wine_id=vino["id"]).status_code == 403
    mondo.db.execute("UPDATE studio_clients SET can_create=TRUE WHERE id=%s", (legame,))
    for indirizzo in (ETICHETTA, f"{ETICHETTA}?wine_id={vino['id']}"):
        html = whole(mondo, persona, indirizzo)
        assert CHIEDI not in html and " disabled" not in pulsante(html)


@ROLES
def test_new_label_lists_only_the_lots_the_save_accepts(mondo, role):  # noqa: F811
    persona = mondo.persona(role)
    for cantina, crea in ((mondo.mia, False), (mondo.altra, True)):
        mondo.collega(persona, cantina, crea=crea)
        mondo.etichetta(mondo.vino(cantina, f"Vino di {cantina['nome']}"), persona)
    html = whole(mondo, persona, ETICHETTA)
    assert "Vino di Cantina Altra" in html and "Vino di Cantina Mia" not in html and " disabled" not in pulsante(html)


# ---------------------------------------------------------------- inviti


def test_admin_is_told_that_the_winery_sends_the_invitation(mondo):  # noqa: F811
    indirizzo = f"{ETICHETTA}?wine_id={mondo.vino(mondo.mia)['id']}"
    admin, titolare = whole(mondo, mondo.persona("admin"), indirizzo), whole(mondo, mondo.mia["titolare"], indirizzo)
    assert INVITA_LA_CANTINA in admin and "invite_studio_email" not in admin and 'value="invite"' not in admin
    assert 'value="connected"' in admin
    assert INVITA_LA_CANTINA not in titolare and "invite_studio_email" in titolare and 'value="invite"' in titolare


def test_the_server_does_not_create_the_admin_invitation(mondo):  # noqa: F811
    admin, vino = mondo.persona("admin"), mondo.vino(mondo.mia)
    attiva(mondo, admin, mondo.mia)
    master = mondo.uno("INSERT INTO wines_master (winery_id,name,created_at,updated_at) VALUES (%s,'Fiano',1,1) RETURNING id",
                       (mondo.mia["id"],))
    mondo.db.execute("INSERT INTO credit_ledger (user_id,credit_type,delta,reason,created_at) VALUES (%s,'wine',3,'prova',1)",
                     (mondo.mia["titolare"]["id"],))
    invito = {"studio_work_mode": " Invite ", "invite_studio_email": "nuovo@example.invalid"}
    lotto = {"winery_id": mondo.mia["id"], "wine_master_id": master, "volume_ml": "750"}
    for indirizzo, campi in ((f"{ETICHETTA}/create", {"wine_id": vino["id"]}), (LOTTO, lotto)):
        assert mondo.invia(admin, indirizzo, **campi, **invito).status_code == 403
        assert (conta(mondo, "invites"), conta(mondo, "wine_labels"), conta(mondo, "qr_wines")) == (0, 0, 1)
        # Senza invito l'amministratore lavora come prima.
        assert mondo.invia(admin, indirizzo, **campi).status_code == 303
        mondo.db.execute("DELETE FROM wine_labels")


def test_the_winery_still_prepares_its_invitation(mondo):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    risposta = mondo.invia(mondo.mia["titolare"], f"{ETICHETTA}/create", wine_id=vino["id"], studio_work_mode="invite",
                           invite_studio_email="nuovo@example.invalid")
    assert risposta.status_code == 303 and conta(mondo, "invites") == 1


def test_the_admin_reads_who_can_send_an_old_invitation_again(mondo):  # noqa: F811
    admin, vino = mondo.persona("admin"), mondo.vino(mondo.mia)
    for mittente in (admin, mondo.mia["titolare"]):
        mondo.db.execute(
            """INSERT INTO invites (token_hash,invite_type,inviter_user_id,inviter_role,invitee_email,target_role,winery_id,wine_id,
                                    permissions_json,status,expires_at,created_at)
               VALUES (md5(%s),'wine',%s,'winery','nuovo@example.invalid','studio',%s,%s,'{"can_view":true}','pending',
                       now()+interval '1 day',now())""", (str(mittente["id"]), mittente["id"], mondo.mia["id"], vino["id"]))
    assert INVITA_LA_CANTINA in whole(mondo, admin, "/app/invitations")
    titolare = whole(mondo, mondo.mia["titolare"], "/app/invitations")
    assert INVITA_LA_CANTINA not in titolare and "/resend" in titolare
