"""Controllo indipendente dell'affidamento di tutto il lotto (PostgreSQL, più connessioni)."""
import random
import threading
import time
from collections import Counter

import psycopg
import pytest
from fastapi import HTTPException
from psycopg.rows import dict_row
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g7_permessi_creazione import Richiesta, altra  # noqa: F401 - altra e' una fixture condivisa
from test_g9_affidamento import Lotto, parole
from test_g9_stalli import attende

from qrfacile_app import auth_core
from qrfacile_app.services import collaboration_management as servizio
from qrfacile_app.services import invitations
from qrfacile_app.services.collaboration_access import get_label_permission

pytestmark = pytest.mark.integration
FATTO = "Fatto: ora se ne occupa direttamente la cantina."
RESTA = "Fatto, ma qualche etichetta è ancora affidata a uno studio o collaboratore"


def invito(lotto, persona, tipo="label", etichetta=0, modifica=False):
    return invitations.create_invitation(
        invite_type=tipo, inviter=lotto.titolare, recipient_email=persona["email"], winery_id=lotto.mondo.mia["id"],
        label_id=lotto.etichette[etichetta] if tipo == "label" else None,
        wine_id=lotto.vino["id"] if tipo == "wine" else None, permissions={"can_view": True, "can_edit": modifica})


def accetta(fatto, persona):
    return invitations.decide_invitation(raw=fatto["raw_token"], user=persona, decision="accept")


def foto(lotto):
    """Affidamenti attivi e collegamenti, con tutti i permessi; numeri sostituiti da posizioni per confrontare due lotti."""
    persone = {p["id"]: nome for nome, p in (("prima", lotto.prima), ("scelto", lotto.scelto), ("arrivato", lotto.arrivato))}
    righe = lotto.mondo.db.execute(
        """SELECT wine_label_id,collaborator_user_id,can_view,can_edit,can_media,can_export,can_publish
           FROM label_collaborators WHERE active AND wine_label_id=ANY(%s)""", (lotto.etichette,)).fetchall()
    affidati = sorted((lotto.etichette.index(r["wine_label_id"]), persone[r["collaborator_user_id"]], r["can_view"], r["can_edit"],
                       r["can_media"], r["can_export"], r["can_publish"]) for r in righe)
    legami = sorted((persone[r["studio_user_id"]], r["can_view"], r["can_edit"], r["can_create"]) for r in lotto.mondo.db.execute(
        "SELECT * FROM studio_clients WHERE studio_user_id=ANY(%s)", (list(persone),)).fetchall())
    return affidati, legami


@pytest.mark.parametrize("a_chi", ["cantina", "studio"])
@pytest.mark.parametrize("caso", ["nuovo", "nuovo-modifica", "gia-affidato", "scelto", "vino"])
def test_the_race_ends_as_the_two_actions_in_a_row(mondo, altra, a_chi, caso):  # noqa: F811
    """Affidamento e accettazione insieme danno gli stessi permessi di «prima il lotto, poi l'accettazione»."""
    def prepara():
        lotto = Lotto(mondo)
        persona = {"gia-affidato": lotto.prima, "scelto": lotto.scelto}.get(caso, lotto.arrivato)
        return lotto, persona, invito(lotto, persona, "wine" if caso == "vino" else "label", 1, caso in ("nuovo-modifica", "gia-affidato"))

    lotto, persona, fatto = prepara()
    assert lotto.affida(a_chi).fine().status_code == 303
    accetta(fatto, persona)
    in_fila = foto(lotto)

    lotto, persona, fatto = prepara()
    altra.execute("SELECT 1 FROM label_collaborators WHERE wine_label_id=%s FOR UPDATE", (lotto.etichette[0],))
    richiesta = lotto.affida(a_chi)
    attende(mondo, richiesta, altra)
    seconda = Richiesta(lambda: accetta(fatto, persona))
    seconda.join(1.5)
    subito = not seconda.is_alive()
    altra.commit()
    assert "msg=" in richiesta.fine().headers["location"]
    assert seconda.fine()["status"] == "accepted"
    assert foto(lotto) == in_fila
    # Aspetta la fine dell'affidamento solo chi ne fa parte: ha già un'etichetta, è la persona scelta, o l'invito è per il vino.
    assert subito is (caso.startswith("nuovo") or (caso, a_chi) == ("scelto", "cantina"))


def test_the_winery_reads_who_is_really_on_the_lot(mondo, altra):  # noqa: F811
    """Se intanto è arrivato qualcuno il messaggio lo dice, e la stessa pagina lo nomina."""
    lotto = Lotto(mondo)
    fatto = invito(lotto, lotto.arrivato)
    altra.execute("SELECT 1 FROM label_collaborators WHERE wine_label_id=%s FOR UPDATE", (lotto.etichette[0],))
    richiesta = lotto.affida("cantina")
    attende(mondo, richiesta, altra)
    accetta(fatto, lotto.arrivato)
    altra.commit()
    testo = parole(mondo.apre(lotto.titolare, richiesta.fine().headers["location"].split("#")[0]).text)
    assert RESTA in testo and FATTO not in testo
    assert f"Solo alcune etichette sono affidate a: {lotto.arrivato['email']}" in testo
    # Un secondo «Gestisco io» lo toglie davvero.
    assert lotto.affida("cantina").fine().status_code == 303
    assert lotto.di_chi() == []
    with pytest.raises(HTTPException):
        get_label_permission(lotto.arrivato, lotto.etichette[0])


def test_a_smaller_profile_is_not_lost(mondo, altra):  # noqa: F811
    """La cantina riduce il profilo mentre il lotto passa a quello studio: vince sempre il limite più basso."""
    lotto = Lotto(mondo)
    legame = mondo.uno("SELECT id FROM studio_clients WHERE studio_user_id=%s", (lotto.scelto["id"],))
    altra.execute("SELECT 1 FROM label_collaborators WHERE wine_label_id=%s FOR UPDATE", (lotto.etichette[0],))
    richiesta = lotto.affida("studio")
    attende(mondo, richiesta, altra)
    profilo = Richiesta(lambda: servizio.update_studio_connection_profile(
        actor=lotto.titolare, studio_client_id=legame, profile="view"))
    profilo.join(1)
    assert profilo.is_alive()
    altra.commit()
    assert richiesta.fine().status_code == 303 and profilo.fine()
    affidati, _ = foto(lotto)
    assert affidati == [(n, "scelto", True, False, False, False, False) for n in (0, 1)]


def test_an_old_row_without_a_link_gives_no_access(mondo):  # noqa: F811
    """Riga che il database oggi vieta: il lotto non la tocca, ma da sola non apre nulla."""
    lotto = Lotto(mondo)
    mondo.db.execute("ALTER TABLE label_collaborators DISABLE TRIGGER USER")
    mondo.db.execute("""INSERT INTO label_collaborators (wine_label_id,collaborator_user_id,role,can_view,can_edit)
                        VALUES (%s,%s,'studio',TRUE,TRUE)""", (lotto.etichette[0], lotto.arrivato["id"]))
    mondo.db.execute("ALTER TABLE label_collaborators ENABLE TRIGGER USER")
    assert lotto.affida("cantina").fine().status_code == 303
    assert lotto.di_chi() == [lotto.arrivato["id"]]
    with pytest.raises(HTTPException) as errore:
        get_label_permission(lotto.arrivato, lotto.etichette[0])
    assert errore.value.status_code == 403
    for indirizzo in (f"/app/wine/{lotto.vino['id']}", f"/app/label/{lotto.etichette[0]}", f"/app/wine/{lotto.vino['id']}/export"):
        assert mondo.apre(lotto.arrivato, indirizzo).status_code in (403, 404), indirizzo


def test_many_people_on_one_lot(mondo, monkeypatch, capsys):  # noqa: F811
    """Un solo vino, quattro etichette: affidamenti del lotto contro accettazioni, reinvii, profili, etichette singole, salvataggi."""
    lotto = Lotto(mondo)
    lotto.etichette += [mondo.etichetta(lotto.vino) for _ in range(2)]
    studi = [lotto.prima, lotto.scelto, lotto.arrivato, mondo.persona("studio")]
    mondo.db.execute("UPDATE users SET email_verified=1")
    monkeypatch.setattr(auth_core, "get_current_user", lambda request: dict(lotto.titolare))
    esiti, penna, fine = Counter(), threading.Lock(), time.monotonic() + 10

    def affida(db, caso):
        valore = caso.choice(["self", f"studio:{caso.choice(studi)['id']}"])
        risposta = mondo.client.post(f"/app/wine/{lotto.vino['id']}/management/set", data={"management_value": valore},
                                     headers={"origin": "http://testserver"})
        return risposta.status_code

    def arriva(db, caso):
        persona = caso.choice(studi)
        fatto = invito(lotto, persona, caso.choice(["label", "label", "wine"]), caso.randrange(4), caso.random() < .5)
        numeri = [fatto["id"]]
        try:
            if caso.random() < .4:
                fatto = invitations.revoke_or_resend(invite_id=fatto["id"], actor=lotto.titolare, resend=True)
                numeri.append(fatto["id"])
            return accetta(fatto, persona)["status"]
        finally:  # il limite orario non deve fermare la prova
            for numero in numeri:
                db.execute("UPDATE invites SET created_at=now()-interval '2 hours' WHERE id=%s", (numero,))

    def profilo(db, caso):
        riga = db.execute("SELECT id FROM studio_clients ORDER BY random() LIMIT 1").fetchone()
        servizio.update_studio_connection_profile(actor=lotto.titolare, studio_client_id=riga["id"],
                                                  profile=caso.choice(["view", "graphic", "full"]))
        return "ok"

    def singola(db, caso):
        numero = caso.choice(lotto.etichette)
        if caso.random() < .4:
            servizio.clear_label_collaboration(actor=lotto.titolare, label_id=numero)
        else:
            servizio.assign_studio_to_label(actor=lotto.titolare, label_id=numero, studio_user_id=caso.choice(studi)["id"])
        return "ok"

    def salva(db, caso):
        with db.transaction():
            for numero in sorted(lotto.etichette, reverse=True):
                db.execute("UPDATE wine_labels SET updated_at=updated_at+1 WHERE id=%s", (numero,))
        return "ok"

    def lavora(seme):
        caso = random.Random(seme)
        with psycopg.connect(mondo.db.info.dsn, password=mondo.db.info.password, autocommit=True, row_factory=dict_row) as db:
            while time.monotonic() < fine:
                # Un solo lavoratore salva: due salvataggi in ordine diverso non riguardano l'affidamento.
                azione = salva if seme == 0 else caso.choices([affida, arriva, profilo, singola], [5, 4, 1, 2])[0]
                try:
                    voce = azione.__name__, str(azione(db, caso))
                except HTTPException as errore:
                    voce = azione.__name__, f"http {errore.status_code}"
                except Exception as errore:  # noqa: BLE001 - contato e mostrato sotto
                    voce = azione.__name__, f"ERRORE {type(errore).__name__}: {str(errore)[:500]}"
                with penna:
                    esiti[voce] += 1

    lavoratori = [threading.Thread(target=lavora, args=(n,), daemon=True) for n in range(10)]
    for lavoratore in lavoratori:
        lavoratore.start()
    for lavoratore in lavoratori:
        lavoratore.join(60)
        assert not lavoratore.is_alive(), "una richiesta non finisce"
    riepilogo = "\n".join(f"{n:5} {k[0]:8} {k[1]}" for k, n in sorted(esiti.items()))
    with capsys.disabled():
        print("\nLOTTO CONTESO\n" + riepilogo)
    assert not [k for k in esiti if "ERRORE" in k[1]], riepilogo
    assert esiti["affida", "303"] > 20 and esiti["arriva", "accepted"] > 20, riepilogo
    assert mondo.db.execute(
        """SELECT lc.id FROM label_collaborators lc JOIN wine_labels wl ON wl.id=lc.wine_label_id
           LEFT JOIN studio_clients sc ON sc.studio_user_id=lc.collaborator_user_id AND sc.winery_id=wl.winery_id
           WHERE lc.active AND (sc.id IS NULL OR lc.can_publish OR (lc.can_edit AND NOT sc.can_edit))""").fetchall() == []
    # A lotto fermo, «Gestisco io» toglie tutti.
    assert lotto.affida("cantina").fine().status_code == 303 and lotto.di_chi() == []
