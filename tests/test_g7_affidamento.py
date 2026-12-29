"""Affidamento di un lotto o di un'etichetta mentre qualcun altro cambia gli stessi accessi (PostgreSQL)."""
from __future__ import annotations

import threading
import time

import psycopg
import pytest
from fastapi import HTTPException
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa

from qrfacile_app import label_acl_ui
from qrfacile_app.services import collaboration_management as servizio
from qrfacile_app.services import invitations
from qrfacile_app.services.collaboration_access import get_label_permission

RUOLI = ("studio", "collaborator")


class Richiesta(threading.Thread):
    """Una seconda richiesta contemporanea: conserva la risposta oppure l'errore."""

    def __init__(self, azione):
        super().__init__(daemon=True)
        self.azione, self.risposta, self.errore = azione, None, None
        self.start()

    def run(self):
        try:
            self.risposta = self.azione()
        except Exception as errore:  # noqa: BLE001 - controllato da chi aspetta
            self.errore = errore

    def fine(self):
        self.join(30)
        assert not self.is_alive() and self.errore is None, self.errore
        return self.risposta


class Lotto:
    """Un vino con tre etichette; `prima` le ha tutte, `nuovo` è collegato alla cantina e non ne ha."""

    def __init__(self, mondo, ruolo):  # noqa: F811
        self.mondo, self.db, self.titolare = mondo, mondo.db, mondo.mia["titolare"]
        self.prima, self.nuovo, self.altro = mondo.persona("studio"), mondo.persona(ruolo), mondo.persona("studio")
        self.db.execute("UPDATE users SET email_verified=1")
        self.legami = {p["id"]: mondo.collega(p, mondo.mia) for p in (self.prima, self.nuovo, self.altro)}
        self.vino = mondo.vino(mondo.mia)
        self.etichette = [mondo.etichetta(self.vino, self.prima) for _ in range(3)]

    def affida(self, scelta):
        valore = scelta if isinstance(scelta, str) else f"studio:{scelta['id']}"
        risposta = self.mondo.invia(self.titolare, f"/app/wine/{self.vino['id']}/management/set", management_value=valore)
        assert risposta.status_code == 303 and "msg=" in risposta.headers["location"], risposta.text
        return risposta

    def assegnate(self):
        righe = self.db.execute("""SELECT wine_label_id,collaborator_user_id,can_view,can_edit,can_media FROM label_collaborators
                                   WHERE active ORDER BY 1,2""").fetchall()
        return [tuple(riga.values()) for riga in righe]

    def tutte_a(self, persona, *permessi):
        return [(etichetta, persona["id"], *permessi) for etichetta in self.etichette]

    def ferma(self, richiesta, quante=1):
        """Prosegue quando `quante` richieste sono ferme su un blocco, oppure quando questa ha già finito."""
        limite = time.monotonic() + 20
        while richiesta.is_alive() and self.db.execute(
            """SELECT count(*) AS n FROM pg_stat_activity
               WHERE datname=current_database() AND cardinality(pg_blocking_pids(pid))>0""").fetchone()["n"] < quante:
            assert time.monotonic() < limite, "nessuna richiesta in attesa"
            time.sleep(0.02)


@pytest.fixture(params=RUOLI)
def lotto(mondo, request):  # noqa: F811
    return Lotto(mondo, request.param)


@pytest.fixture()
def altra(lotto, local_test_database_url):
    """La seconda connessione: ogni passaggio resta aperto fino a commit()."""
    with psycopg.connect(local_test_database_url) as conn:
        yield conn


# --- profilo ridotto mentre si affida il lotto ------------------------------

@pytest.mark.integration
def test_il_lotto_affidato_rispetta_il_profilo_appena_salvato(lotto, altra):
    altra.execute("UPDATE studio_clients SET can_edit=FALSE,can_create=FALSE WHERE id=%s", (lotto.legami[lotto.nuovo["id"]],))
    affidamento = Richiesta(lambda: lotto.affida(lotto.nuovo))
    lotto.ferma(affidamento)
    altra.commit()
    affidamento.fine()
    assert lotto.assegnate() == lotto.tutte_a(lotto.nuovo, True, False, False)


@pytest.mark.integration
def test_il_profilo_salvato_durante_l_affidamento_vale_per_tutto_il_lotto(lotto, altra):
    altra.execute("SELECT 1 FROM wine_labels WHERE id=%s FOR UPDATE", (lotto.etichette[0],))
    affidamento = Richiesta(lambda: lotto.affida(lotto.nuovo))
    lotto.ferma(affidamento)
    profilo = Richiesta(lambda: servizio.update_studio_connection_profile(
        actor=lotto.titolare, studio_client_id=lotto.legami[lotto.nuovo["id"]], profile="view"))
    lotto.ferma(profilo, quante=2)
    altra.commit()
    affidamento.fine()
    profilo.fine()
    assert lotto.assegnate() == lotto.tutte_a(lotto.nuovo, True, False, False)


@pytest.mark.integration
def test_non_si_affida_il_lotto_a_chi_viene_scollegato(lotto, altra):
    altra.execute("DELETE FROM studio_clients WHERE id=%s", (lotto.legami[lotto.nuovo["id"]],))
    prima = lotto.assegnate()
    affidamento = Richiesta(lambda: lotto.mondo.invia(
        lotto.titolare, f"/app/wine/{lotto.vino['id']}/management/set", management_value=f"studio:{lotto.nuovo['id']}"))
    lotto.ferma(affidamento)
    altra.commit()
    assert "err=" in affidamento.fine().headers["location"]
    assert lotto.assegnate() == prima


# --- due richieste insieme: nessuna ferma l'altra per sempre -----------------

@pytest.mark.integration
@pytest.mark.parametrize("a_chi", ["studio", "cantina"])
def test_lotto_ed_etichetta_affidati_insieme(lotto, monkeypatch, a_chi):
    """L'affidamento della singola etichetta ha già l'etichetta quando arriva quello del lotto."""
    leggi, richieste = servizio._current_studio, []

    def con_incontro(cur, label_id):
        if not richieste:
            richieste.append(Richiesta(lambda: lotto.affida(lotto.nuovo if a_chi == "studio" else "self")))
            lotto.ferma(richieste[0])
        return leggi(cur, label_id)

    monkeypatch.setattr(servizio, "_current_studio", con_incontro)
    servizio.assign_studio_to_label(actor=lotto.titolare, label_id=lotto.etichette[0], studio_user_id=lotto.altro["id"])
    richieste[0].fine()
    assert lotto.assegnate() == (lotto.tutte_a(lotto.nuovo, True, True, True) if a_chi == "studio" else [])


@pytest.mark.integration
@pytest.mark.parametrize("a_chi", ["studio", "cantina"])
def test_lotto_affidato_mentre_si_scollega_chi_lo_aveva(lotto, altra, a_chi):
    """La revoca tiene il collegamento e chiude le etichette nell'ordine in cui le trova."""
    chi = lotto.prima["id"]
    altra.execute("SELECT 1 FROM studio_clients WHERE id=%s FOR UPDATE", (lotto.legami[chi],))
    chiudi = "UPDATE label_collaborators SET active=FALSE WHERE wine_label_id=%s AND collaborator_user_id=%s"
    altra.execute(chiudi, (lotto.etichette[-1], chi))
    affidamento = Richiesta(lambda: lotto.affida(lotto.nuovo if a_chi == "studio" else "self"))
    lotto.ferma(affidamento)
    altra.execute(chiudi, (lotto.etichette[0], chi))
    altra.commit()
    affidamento.fine()
    assert lotto.assegnate() == (lotto.tutte_a(lotto.nuovo, True, True, True) if a_chi == "studio" else [])


@pytest.mark.integration
def test_etichetta_affidata_mentre_un_altro_studio_si_collega(lotto, altra):
    """Chi accetta un invito crea il collegamento e poi prende l'etichetta: l'affidamento non lo ferma."""
    invitato, etichetta = lotto.mondo.persona("studio"), lotto.etichette[0]
    altra.execute("""INSERT INTO studio_clients(studio_user_id,winery_id,can_view,can_edit,can_create,created_at)
                     VALUES (%s,%s,TRUE,TRUE,FALSE,1)""", (invitato["id"], lotto.mondo.mia["id"]))
    affidamento = Richiesta(lambda: servizio.assign_studio_to_label(
        actor=lotto.titolare, label_id=etichetta, studio_user_id=lotto.nuovo["id"]))
    lotto.ferma(affidamento)
    altra.execute("""INSERT INTO label_collaborators(wine_label_id,collaborator_user_id,role,can_view)
                     VALUES (%s,%s,'studio',TRUE)""", (etichetta, invitato["id"]))
    altra.commit()
    affidamento.fine()
    assert {riga[1] for riga in lotto.assegnate() if riga[0] == etichetta} >= {lotto.nuovo["id"], invitato["id"]}


@pytest.mark.integration
@pytest.mark.parametrize("tipo", ["wine", "label"])
def test_invito_accettato_mentre_si_affida_il_lotto(lotto, monkeypatch, tipo):
    """L'accettazione vera ha già il collegamento quando arriva l'affidamento del lotto."""
    dove = {"wine_id": lotto.vino["id"]} if tipo == "wine" else {"label_id": lotto.etichette[1]}
    invito = invitations.create_invitation(
        invite_type=tipo, inviter=lotto.titolare, recipient_email=lotto.prima["email"], winery_id=lotto.mondo.mia["id"],
        permissions={"can_view": True, "can_edit": True}, **dove)
    collega, richieste = invitations._link_for_labels, []

    def con_incontro(cur, **dati):
        collega(cur, **dati)
        richieste.append(Richiesta(lambda: lotto.affida(lotto.nuovo)))
        lotto.ferma(richieste[0])

    monkeypatch.setattr(invitations, "_link_for_labels", con_incontro)
    invitations.decide_invitation(raw=invito["raw_token"], user=lotto.prima, decision="accept")
    richieste[0].fine()
    # L'affidamento aspetta l'accettazione, quindi è l'ultima scelta della cantina.
    assert lotto.assegnate() == lotto.tutte_a(lotto.nuovo, True, True, True)


# --- parole e codice --------------------------------------------------------

@pytest.mark.integration
def test_chi_non_ha_l_etichetta_legge_una_frase_valida_per_tutti(lotto):
    with pytest.raises(HTTPException) as errore:
        get_label_permission({"id": lotto.nuovo["id"], "role": "studio"}, lotto.etichette[0])
    assert errore.value.status_code == 403 and errore.value.detail == "Questa etichetta non è assegnata a te"


@pytest.mark.integration
def test_la_pagina_di_assegnazione_dice_i_permessi_con_parole_semplici(lotto):
    testo = lotto.mondo.apre(lotto.titolare, f"/app/label/{lotto.etichette[0]}/acl").text
    assert "Può guardare, può modificare, può gestire le immagini, può scaricare il QR" in testo
    for parola in ("view=", "edit=", "media ed export"):
        assert parola not in testo


def test_la_pagina_di_assegnazione_mostra_soltanto():
    """Le modifiche stanno solo in collaboration_management_ui: qui restano la pagina e le sue letture."""
    assert [(rotta.path, rotta.methods) for rotta in label_acl_ui.router.routes] == [("/app/label/{label_id}/acl", {"GET"})]
    assert not hasattr(label_acl_ui, "label_acl_assign") and not hasattr(label_acl_ui, "label_acl_clear")
