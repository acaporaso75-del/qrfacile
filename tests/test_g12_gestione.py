"""Ricerca, cruscotto, scheda del lotto e scheda dell'etichetta dicono la stessa cosa su chi lavora e su chi è invitato."""
from __future__ import annotations

import re
import secrets

import psycopg
import pytest
from test_g11_affidi import amministratore, invita
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g9_affidamento import Lotto, parole

from qrfacile_app import dashboard_ui, label_hub_ui, labels_search, wine_hub_ui
from qrfacile_app.modules import switches
from qrfacile_app.services import invitations

NOTA = "C’è un invito in attesa"
ATTESA = "Invito in attesa"


def prepara(mondo, affidate, invito):  # noqa: F811
    """Un lotto con tre etichette: le prime `affidate` sono di uno studio, l'invito è di un'altra persona."""
    lotto = Lotto(mondo)
    lotto.etichette.append(mondo.etichetta(lotto.vino, lotto.prima))
    mondo.db.execute("DELETE FROM label_collaborators WHERE wine_label_id = ANY(%s)", (lotto.etichette[affidate:],))
    if invito:
        lotto.invito = invita(lotto, "wine" if invito == "vino" else "label", vino=lotto.vino if invito == "vino" else None,
                              etichetta=None if invito == "vino" else lotto.etichette[invito - 1])
    return lotto


def pagine(lotto, chi):
    """Le parole sulla gestione nelle quattro pagine; ricerca e scheda dell'etichetta una volta per etichetta."""
    apre, vino = lotto.mondo.apre, lotto.vino["id"]
    cruscotto = re.search(r'class="dashboardManagementText">.*?</div>', apre(chi, "/app/dashboard?view=full").text, re.S)[0]
    lotto_html = apre(chi, f"/app/wine/{vino}").text
    riga = re.search(r"<b>Stato corrente:</b>(.*?)</div>", lotto_html, re.S)[1]
    cerca = apre(chi, "/app/labels/search").text
    righe = {int(n): parole(testo) for testo, n in re.findall(
        r'(?s)<div class="labelManagement labelManagement-\w+">(.*?)href="/app/label/(\d+)/acl"', cerca)}
    schede = {n: parole(apre(chi, f"/app/label/{n}").text) for n in lotto.etichette}
    return parole(cruscotto), parole(riga), [righe[n] for n in lotto.etichette], [schede[n] for n in lotto.etichette]


# (etichette affidate, invito) -> cruscotto, scheda del lotto. L'invito è per il vino o per l'etichetta numero 1, 2 o 3.
CASI = [
    (0, None, "Gestisco io", "Gestione diretta della cantina"),
    (0, "vino", ATTESA, ATTESA),
    (0, 3, "Gestione mista", "Gestione mista"),
    (1, None, "Gestione mista", "Solo alcune etichette sono affidate a"),
    (1, "vino", "Gestione mista", "Solo alcune etichette sono affidate a"),
    (1, 1, "Gestione mista", "Solo alcune etichette sono affidate a"),
    (3, None, "Studio o collaboratore", "Assegnato a"),
    (3, "vino", "Studio o collaboratore", "Assegnato a"),
    (3, 2, "Studio o collaboratore", "Assegnato a"),
]


@pytest.mark.integration
@pytest.mark.parametrize("ruolo", ["cantina", "admin"])
@pytest.mark.parametrize("affidate, invito, nel_cruscotto, nel_lotto", CASI)
def test_the_four_pages_agree(mondo, ruolo, affidate, invito, nel_cruscotto, nel_lotto):  # noqa: F811
    lotto = prepara(mondo, affidate, invito)
    chi = lotto.titolare if ruolo == "cantina" else amministratore(mondo, mondo.mia)
    cruscotto, scheda, ricerca, etichette = pagine(lotto, chi)
    nome = lotto.prima["email"]
    assert nel_cruscotto in cruscotto and nel_lotto in scheda
    # Chi ci lavora già si legge sempre, e un invito in attesa pure: nessuno dei due nasconde l'altro.
    for testo in (cruscotto, scheda):
        assert (nome in testo) is bool(affidate)
        assert ("invito in attesa" in testo.lower()) is bool(invito)
    for numero, (riga, pagina) in enumerate(zip(ricerca, etichette, strict=True), 1):
        invitata = invito in ("vino", numero)
        if numero <= affidate:
            assert f"Assegnata a: {nome}" in riga and "Etichetta assegnata" in pagina and nome in pagina
            assert (NOTA in riga) is (NOTA in pagina) is invitata
            assert ATTESA not in riga
        else:
            stato = ATTESA if invitata else "Gestisco io"
            assert stato in riga and stato in pagina and nome not in riga + pagina
            assert NOTA not in riga + pagina


@pytest.mark.integration
@pytest.mark.parametrize("fine", ["scaduto", "annullato"])
def test_a_closed_invitation_leaves_no_trace(mondo, fine):  # noqa: F811
    lotto = prepara(mondo, 1, "vino")
    if fine == "scaduto":
        mondo.db.execute("UPDATE invites SET expires_at=now()-interval '1 minute'")
    else:
        invitations.revoke_or_resend(invite_id=lotto.invito["id"], actor=lotto.titolare)
    cruscotto, scheda, ricerca, _ = pagine(lotto, lotto.titolare)
    assert not re.search("invito in attesa", " ".join((cruscotto, scheda, *ricerca)), re.I)


@pytest.mark.integration
def test_a_lot_without_labels_waits_for_who_is_invited(mondo):  # noqa: F811
    """L'invito a un vino senza etichette oggi non si può creare: resta così solo se le etichette spariscono dopo."""
    lotto = prepara(mondo, 0, "vino")
    mondo.db.execute("DELETE FROM wine_labels WHERE wine_id=%s", (lotto.vino["id"],))
    lotto.etichette = []
    cruscotto, scheda, _, _ = pagine(lotto, lotto.titolare)
    assert ATTESA in cruscotto and ATTESA in scheda
    invitations.revoke_or_resend(invite_id=lotto.invito["id"], actor=lotto.titolare)
    assert "invito" not in " ".join(pagine(lotto, lotto.titolare)[:2]).lower()


@pytest.mark.integration
def test_an_invitation_elsewhere_does_not_count(mondo):  # noqa: F811
    lotto, altro = prepara(mondo, 0, None), mondo.vino(mondo.mia)
    mondo.etichetta(altro)
    invita(lotto, "wine", vino=altro)
    invita(lotto, "studio", etichetta=lotto.etichette[0], vino=lotto.vino)
    assert "Gestione diretta della cantina" in parole(mondo.apre(lotto.titolare, f"/app/wine/{lotto.vino['id']}").text)


@pytest.mark.integration
@pytest.mark.parametrize("invito, giusto, sbagliato", [
    ("vino", "un invito per tutto il vino", "un invito per questa etichetta"),
    (1, "un invito per questa etichetta", "per tutto il vino"),
])
def test_the_label_page_says_what_the_invitation_is_for(mondo, invito, giusto, sbagliato):  # noqa: F811
    lotto = prepara(mondo, 0, invito)
    testo = parole(mondo.apre(lotto.titolare, f"/app/label/{lotto.etichette[0]}").text)
    assert giusto in testo and sbagliato not in testo


# ---------------------------------------------------------------- chi lavora lì vede soltanto sé stesso


@pytest.mark.integration
@pytest.mark.parametrize("ruolo", ["studio", "collaborator"])
def test_the_work_of_others_changes_no_word_for_who_works_there(mondo, ruolo):  # noqa: F811
    """Le stesse pagine prima e dopo: altri affidati e altri invitati non cambiano nemmeno una parola."""
    lotto, io = Lotto(mondo), mondo.persona(ruolo)
    mondo.collega(io, mondo.mia)
    mondo.db.execute("DELETE FROM label_collaborators")
    mondo.db.execute("""INSERT INTO label_collaborators (wine_label_id,collaborator_user_id,role,can_view,can_edit)
                        VALUES (%s,%s,'studio',TRUE,TRUE)""", (lotto.etichette[0], io["id"]))
    indirizzi = ["/app/dashboard?view=full", "/app/labels/search", f"/app/wine/{lotto.vino['id']}", f"/app/label/{lotto.etichette[0]}"]
    indirizzi += [f"{i}{'&' if '?' in i else '?'}work={w}" for i in indirizzi[:2] for w in ("self", "assigned", "pending")]

    def legge():
        testi = {}
        for indirizzo in indirizzi:
            risposta = mondo.apre(io, indirizzo)
            assert risposta.status_code == 200, indirizzo
            testi[indirizzo] = parole(risposta.text)
        return testi

    prima = legge()
    assert io["email"] in prima[indirizzi[2]]
    for etichetta in lotto.etichette:
        mondo.db.execute("""INSERT INTO label_collaborators (wine_label_id,collaborator_user_id,role,can_view,can_edit)
                            VALUES (%s,%s,'studio',TRUE,TRUE)""", (etichetta, lotto.scelto["id"]))
    invita(lotto, "wine", vino=lotto.vino)
    for etichetta in lotto.etichette:
        invita(lotto, "label", etichetta=etichetta)
    dopo = legge()
    assert dopo == prima
    # L'altra etichetta resta chiusa, e la cantina invece legge tutto.
    assert mondo.apre(io, f"/app/label/{lotto.etichette[1]}").status_code == 403
    assert lotto.scelto["email"] in pagine(lotto, lotto.titolare)[1]


@pytest.mark.parametrize("ruolo", ["studio", "collaborator", ""])
def test_numbers_that_arrive_by_mistake_are_not_written(ruolo):
    riga = {"label_id": 9, "label_count": 3, "assigned_count": 1, "assigned_label_count": 1, "assigned_studio_names": "Ada",
            "pending_invite_count": 2, "waiting_label_count": 2}
    for html in (labels_search._worker_badge_html(riga, ruolo), dashboard_ui._worker_summary_html(riga, "studio")):
        assert "invito" not in html.lower() and "mista" not in html


# ---------------------------------------------------------------- letture del database


@pytest.mark.integration
@pytest.mark.parametrize("ruolo", ["winery", "studio"])
def test_invitations_are_read_once_and_never_for_a_studio(mondo, monkeypatch, ruolo):  # noqa: F811
    lotto, vera = prepara(mondo, 1, "vino"), psycopg.Cursor.execute
    chi = lotto.titolare if ruolo == "winery" else lotto.prima
    indirizzi = ("/app/dashboard?view=full", "/app/labels/search", f"/app/wine/{lotto.vino['id']}", f"/app/label/{lotto.etichette[0]}")

    def misura():
        totali = []
        for indirizzo in indirizzi:
            letture = []

            def conta(self, query, *args, _letture=letture, **kwargs):
                _letture.append(str(query))
                return vera(self, query, *args, **kwargs)

            with monkeypatch.context() as finto:
                switches.clear_cache()
                finto.setattr(psycopg.Cursor, "execute", conta)
                assert mondo.apre(chi, indirizzo).status_code == 200
            assert not any("studio_invites" in q for q in letture), indirizzo
            assert sum(len(re.findall(r"\binvites i\b", q)) for q in letture) == (1 if ruolo == "winery" else 0), indirizzo
            totali.append(len(letture))
        return totali

    prima = misura()
    for _ in range(30):
        # Scritti nel database: l'app limita quanti inviti si mandano di seguito.
        mondo.db.execute("""INSERT INTO invites (token_hash,invite_type,inviter_user_id,inviter_role,invitee_email,target_role,
                              winery_id,label_id,expires_at) VALUES (%s,'label',%s,'winery',%s,'studio',%s,%s,now()+interval '1 day')""",
                         (secrets.token_hex(32), lotto.titolare["id"], lotto.arrivato["email"], mondo.mia["id"],
                          mondo.etichetta(lotto.vino, lotto.prima)))
    assert misura() == prima


# ---------------------------------------------------------------- parole


def test_the_dashboard_uses_the_same_word_for_recycling():
    riga = {"wine_id": 1, "label_count": 1}
    testo = parole(dashboard_ui._checks_html(riga) + dashboard_ui._onboarding_html([], "winery")
                   + dashboard_ui._first_wine_checklist([], 0, "winery"))
    assert testo.count("Riciclabilità") == 3
    assert "Riciclo" not in testo and "Bottiglia, tappo e imballaggi" not in testo


def test_the_old_table_is_no_longer_read():
    for modulo in (dashboard_ui, label_hub_ui, labels_search, wine_hub_ui):
        with open(modulo.__file__, encoding="utf-8") as sorgente:
            assert "studio_invites" not in sorgente.read()
