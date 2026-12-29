"""Scheda del lotto con moltissime etichette, scheda dell'etichetta mentre qualcuno accetta, ruoli dei suoi collegamenti."""
from __future__ import annotations

import re

import psycopg
import pytest
from test_button_matrix import vera  # noqa: F401 - fixture condivisa
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g9_affidamento import Lotto, parole
from test_g11_affidi import amministratore, invita

from qrfacile_app import label_hub_ui, wine_hub_ui
from qrfacile_app.modules import switches
from qrfacile_app.services import invitations

NOTA = "Qui ci sono solo le 80 etichette più recenti"


def affida(lotto, etichette, chi):
    lotto.mondo.db.execute("""INSERT INTO label_collaborators (wine_label_id,collaborator_user_id,role,can_view,can_edit)
                              SELECT unnest(%s::bigint[]),%s,'studio',TRUE,TRUE""", (etichette, chi["id"]))


def lotto_con(mondo, quante):  # noqa: F811
    """Un lotto con tante etichette, dalla più vecchia alla più nuova, tutte libere."""
    lotto = Lotto(mondo)
    mondo.db.execute("DELETE FROM label_collaborators")
    mondo.db.execute("""INSERT INTO wine_labels (wine_id,winery_id,qr_item_id,label_type,created_at,updated_at)
                        SELECT %s,%s,%s,'front',1,1 FROM generate_series(1,%s)""",
                     (lotto.vino["id"], mondo.mia["id"], lotto.vino["qr"], quante - 2))
    lotto.etichette = [r["id"] for r in mondo.db.execute("SELECT id FROM wine_labels WHERE wine_id=%s ORDER BY id", (lotto.vino["id"],))]
    assert len(lotto.etichette) == quante
    return lotto


def scheda(lotto, chi):
    """Stato della gestione, scelta già segnata nel menu, etichette elencate e testo della pagina."""
    html = lotto.mondo.apre(chi, f"/app/wine/{lotto.vino['id']}").text
    stato = parole(re.search(r"<b>Stato corrente:</b>(.*?)</div>", html, re.S)[1])
    scelta = re.search(r"<option value='([^']+)' selected>", html)
    return stato, scelta and scelta[1], [int(n) for n in re.findall(r'href="/app/label/(\d+)"', html)], parole(html)


def cruscotto(lotto, chi):
    html = lotto.mondo.apre(chi, "/app/dashboard?view=full").text
    return parole(re.search(r'class="dashboardManagementText">.*?</div>', html, re.S)[0])


# ---------------------------------------------------------------- più di 80 etichette


# (chi ha un affidamento, chi ha un invito, cruscotto, scheda del lotto, scelta segnata): 0 è la più vecchia, che resta fuori dall'elenco.
CASI = [
    ([0], [], "Gestione mista", "Solo alcune etichette sono affidate a", "self"),
    (range(1, 83), [], "Gestione mista", "Solo alcune etichette sono affidate a", "self"),
    (range(83), [], "Studio o collaboratore", "Assegnato a", "studio"),
    ([], [0], "Gestione mista", "Gestione mista", "self"),
    ([], [], "Gestisco io", "Gestione diretta della cantina", "self"),
]


@pytest.mark.integration
@pytest.mark.parametrize("ruolo", ["cantina", "admin"])
@pytest.mark.parametrize("affidate, invitate, nel_cruscotto, nel_lotto, scelta", CASI)
def test_the_state_counts_every_label_of_the_lot(mondo, ruolo, affidate, invitate, nel_cruscotto, nel_lotto, scelta):  # noqa: F811
    lotto = lotto_con(mondo, 83)
    affida(lotto, [lotto.etichette[n] for n in affidate], lotto.prima)
    for n in invitate:
        invita(lotto, "label", etichetta=lotto.etichette[n])
    chi = lotto.titolare if ruolo == "cantina" else amministratore(mondo, mondo.mia)
    stato, segnata, elenco, testo = scheda(lotto, chi)
    assert nel_cruscotto in cruscotto(lotto, chi) and nel_lotto in stato
    assert (lotto.prima["email"] in stato) is bool(affidate)
    assert ("invito in attesa" in stato.lower()) is bool(invitate)
    assert segnata == (f"studio:{lotto.prima['id']}" if scelta == "studio" else "self")
    assert elenco == lotto.etichette[:2:-1] and NOTA in testo


@pytest.mark.integration
def test_all_but_the_oldest_label_invited_is_a_mixed_lot(mondo):  # noqa: F811
    lotto = lotto_con(mondo, 81)
    # Scritti nel database: l'app limita quanti inviti si mandano di seguito.
    mondo.db.execute("""INSERT INTO invites (token_hash,invite_type,inviter_user_id,inviter_role,invitee_email,target_role,winery_id,
                          label_id,expires_at) SELECT md5(n::text)||md5(n::text),'label',%s,'winery',%s,'studio',%s,n,now()+interval '1 day'
                        FROM unnest(%s::bigint[]) n""",
                     (lotto.titolare["id"], lotto.arrivato["email"], mondo.mia["id"], lotto.etichette[1:]))
    assert "Gestione mista" in cruscotto(lotto, lotto.titolare)
    assert "Gestione mista" in scheda(lotto, lotto.titolare)[0]


@pytest.mark.integration
def test_eighty_labels_are_all_listed(mondo):  # noqa: F811
    lotto = lotto_con(mondo, 80)
    _, _, elenco, testo = scheda(lotto, lotto.titolare)
    assert elenco == lotto.etichette[::-1] and "più recenti" not in testo


@pytest.mark.integration
@pytest.mark.parametrize("ruolo", ["studio", "collaborator"])
@pytest.mark.parametrize("mie", [2, 82])
def test_who_works_there_reads_only_about_their_own_labels(mondo, ruolo, mie):  # noqa: F811
    lotto, io = lotto_con(mondo, 85), mondo.persona(ruolo)
    mondo.collega(io, mondo.mia)
    affida(lotto, lotto.etichette[:mie], io)
    affida(lotto, lotto.etichette, lotto.scelto)
    stato, _, elenco, testo = scheda(lotto, io)
    assert elenco == lotto.etichette[:mie][::-1][:80]
    assert io["email"] in stato and lotto.scelto["email"] not in testo
    assert (f"{NOTA} fra quelle assegnate a te" in testo) is (mie > 80)
    assert ("più recenti" in testo) is (mie > 80)


@pytest.mark.integration
@pytest.mark.parametrize("ruolo", ["winery", "studio"])
def test_a_big_lot_needs_no_more_reads(mondo, monkeypatch, ruolo):  # noqa: F811
    vera_execute, totali = psycopg.Cursor.execute, []
    for quante in (3, 120):
        lotto = lotto_con(mondo, quante)
        affida(lotto, lotto.etichette, lotto.prima)
        letture = []

        def conta(self, query, *args, _letture=letture, **kwargs):
            _letture.append(query)
            return vera_execute(self, query, *args, **kwargs)

        with monkeypatch.context() as finto:
            switches.clear_cache()
            finto.setattr(psycopg.Cursor, "execute", conta)
            risposta = mondo.apre(lotto.titolare if ruolo == "winery" else lotto.prima, f"/app/wine/{lotto.vino['id']}")
        assert risposta.status_code == 200
        totali.append(len(letture))
    assert totali[0] == totali[1] > 0


# ---------------------------------------------------------------- chi accetta mentre la pagina si scrive


@pytest.mark.integration
@pytest.mark.parametrize("ruolo", ["cantina", "admin"])
@pytest.mark.parametrize("modulo, letture, pagina", [
    (label_hub_ui, ("_pending_invites_for_label", "_connected_studios_for_label"), "label"),
    (wine_hub_ui, ("_waiting_invitations", "_label_management_map"), "wine"),
])
def test_who_accepts_between_the_two_reads_is_shown(mondo, monkeypatch, ruolo, modulo, letture, pagina):  # noqa: F811
    """L'invito è accettato davvero subito dopo la prima delle due letture, qualunque sia."""
    lotto = Lotto(mondo)
    mondo.db.execute("DELETE FROM label_collaborators")
    invito, ordine = invita(lotto, "label", etichetta=lotto.etichette[0]), []
    chi = lotto.titolare if ruolo == "cantina" else amministratore(mondo, mondo.mia)

    def pilota(nome):
        lettura = getattr(modulo, nome)

        def letta(*args, **kwargs):
            esito = lettura(*args, **kwargs)
            ordine.append(nome)
            if len(ordine) == 1:
                accettato = invitations.decide_invitation(raw=invito["raw_token"], user=lotto.arrivato, decision="accept")
                assert accettato["status"] == "accepted"
            return esito

        monkeypatch.setattr(modulo, nome, letta)

    for nome in letture:
        pilota(nome)
    risposta = mondo.apre(chi, f"/app/label/{lotto.etichette[0]}" if pagina == "label" else f"/app/wine/{lotto.vino['id']}")
    assert risposta.status_code == 200 and sorted(ordine) == sorted(letture)
    testo = parole(risposta.text)
    if pagina == "label":
        assert "Etichetta assegnata" in testo and lotto.arrivato["email"] in testo and "Gestisco io" not in testo
    else:
        assert f"Solo alcune etichette sono affidate a: {lotto.arrivato['email']}" in testo


# ---------------------------------------------------------------- collegamenti della scheda dell'etichetta


def test_the_matrix_knows_who_sees_the_links_about_invitations(vera):  # noqa: F811
    voci = [e for e in vera["elementi"] if e["file"].endswith("/label_hub_ui.py") and e["in_uso"] == "si"
            and e["testo"] in ("Assegna a studio o collaboratore", "Inviti, studi e collaboratori", "Studi e collaboratori")]
    assert {e["testo"] for e in voci} == {"Assegna a studio o collaboratore", "Inviti, studi e collaboratori", "Studi e collaboratori"}
    assert {e["testo"]: e["ruoli"] for e in voci if e["ruoli"] != ["cantina", "admin"]} == {}
