"""Controllo indipendente del lotto: stampa senza EAN, codici rovinati, «Gestisco io», date, QR usati e pulsanti spenti."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g9_affidamento import GIUSTO, SBAGLIATO, Lotto, parole
from test_ux_nuovo_lotto import shop  # noqa: F401 - fixture condivisa

from qrfacile_app import auth_core, gs1_ui, label_hub_ui, retro_ui
from qrfacile_app.services import invitations

FATTO = "Fatto: ora se ne occupa direttamente la cantina."
RESTA = "Fatto, ma qualche etichetta è ancora affidata a uno studio o collaboratore"
INVITO = "un invito in attesa: chi lo accetta avrà accesso a questo lotto"
PAGINE = ("stampa", "retro")
CSS = (Path(__file__).resolve().parents[1] / "static/app.css").read_text(encoding="utf-8")


# ---------------------------------------------------------------- stampa e retroetichetta, con permessi veri


@pytest.fixture
def apre(mondo, monkeypatch):  # noqa: F811
    app = FastAPI()
    app.state.app_base_url, app.state.gs1_print = "https://example.test", True
    app.include_router(gs1_ui.router)
    app.include_router(retro_ui.router)
    client = TestClient(app, follow_redirects=False)

    def fai(persona, indirizzo):
        monkeypatch.setattr(auth_core, "get_current_user", lambda request: dict(persona))
        return client.get(indirizzo)
    return fai


def incaricato(mondo, vino, ruolo, crea):  # noqa: F811
    persona = mondo.persona(ruolo)
    mondo.collega(persona, mondo.mia, crea=crea)
    # Può creare in un'altra cantina: non deve contare per questa, e il suo nome non deve comparire.
    mondo.collega(persona, mondo.altra, crea=True)
    etichetta = mondo.etichetta(vino, persona)
    mondo.db.execute("UPDATE label_collaborators SET can_export=TRUE WHERE wine_label_id=%s", (etichetta,))
    return persona


def amministratore(mondo, cantina):  # noqa: F811
    persona = mondo.persona("admin")
    mondo.db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina and cantina["id"], persona["id"]))
    return persona


@pytest.mark.integration
@pytest.mark.parametrize("pagina", PAGINE)
@pytest.mark.parametrize("chi, puo", [
    ("cantina", True), ("admin", True), ("studio", True), ("studio", False), ("collaborator", True), ("collaborator", False)])
def test_without_ean_the_button_is_there_only_when_it_works(mondo, apre, pagina, chi, puo):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    if chi == "cantina":
        persona = mondo.mia["titolare"]
    elif chi == "admin":
        persona = amministratore(mondo, mondo.mia)
    else:
        persona = incaricato(mondo, vino, chi, puo)
    risposta = apre(persona, f"/app/wine/{vino['id']}/{pagina}")
    formati = f"/app/wine-formats?winery_id={mondo.mia['id']}"
    assert risposta.status_code == 409 and "Cantina Altra" not in risposta.text
    assert re.findall(r'href="(/app/wine-formats[^"]*)"', risposta.text) == ([formati] if puo else [])
    assert ("Chiedi alla cantina di creare un nuovo lotto" in parole(risposta.text)) is not puo
    # Il pulsante dice il vero: la pagina dei formati si apre solo a chi lo vede.
    assert apre(persona, formati).status_code == (200 if puo else 403)


@pytest.mark.integration
@pytest.mark.parametrize("pagina", [*PAGINE, "stampa/file", "retro/anteprima.svg", "retro/bozza.pdf"])
def test_who_is_not_on_the_lot_reads_nothing(mondo, apre, pagina):  # noqa: F811
    vino, senza_scarico = mondo.vino(mondo.mia), mondo.persona("studio")
    mondo.collega(senza_scarico, mondo.mia)
    etichetta = mondo.etichetta(vino, senza_scarico)
    mondo.db.execute("UPDATE label_collaborators SET can_export=FALSE WHERE wine_label_id=%s", (etichetta,))
    estraneo, non_affidato = mondo.persona("studio"), mondo.persona("studio")
    mondo.collega(estraneo, mondo.altra)
    mondo.collega(non_affidato, mondo.mia)
    for persona in (mondo.altra["titolare"], estraneo, non_affidato, senza_scarico, amministratore(mondo, mondo.altra),
                    amministratore(mondo, None)):
        risposta = apre(persona, f"/app/wine/{vino['id']}/{pagina}")
        assert risposta.status_code == 403
        assert not re.search("Cantina Mia|Vino Riservato|EAN|wine-formats", risposta.text)


@pytest.mark.integration
@pytest.mark.parametrize("ruolo", ["cantina", "studio"])
@pytest.mark.parametrize("codice", [SBAGLIATO, "00000000000000", "0950600013435X", "              ", "٠٩٥٠٦٠٠٠١٣٤٣٥٢"])
def test_a_broken_code_gives_the_same_answer_everywhere(mondo, apre, ruolo, codice):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    persona = mondo.mia["titolare"] if ruolo == "cantina" else incaricato(mondo, vino, "studio", False)
    mondo.db.execute("UPDATE qr_items SET status='attiva' WHERE id=%s", (vino["qr"],))
    for vincolo in mondo.db.execute("""SELECT conname FROM pg_constraint WHERE contype='c'
                                       AND conrelid='wine_gs1_lots'::regclass""").fetchall():
        mondo.db.execute(f'ALTER TABLE wine_gs1_lots DROP CONSTRAINT "{vincolo["conname"]}"')
    mondo.db.execute("INSERT INTO wine_gs1_lots (wine_id,gtin,lot) VALUES (%s,%s,'L1')", (vino["id"], codice))
    base = f"/app/wine/{vino['id']}/"
    for pagina in PAGINE:
        risposta = apre(persona, base + pagina)
        testo = parole(risposta.text)
        assert risposta.status_code == 409 and "non è valido: c’è almeno una cifra sbagliata" in testo
        assert 'href="/support">Scrivi all’assistenza</a>' in risposta.text and "/app/wine-formats" not in risposta.text
        assert ("Avvisa anche la cantina" in testo) is (ruolo == "studio")
    for file in ("stampa/file", "retro/anteprima.svg", "retro/bozza.pdf"):
        risposta = apre(persona, base + file)
        assert risposta.status_code == 409 and "non è valido" in risposta.json()["detail"]


@pytest.mark.integration
def test_a_right_code_opens_both_pages(mondo, apre):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    mondo.db.execute("UPDATE qr_items SET status='attiva' WHERE id=%s", (vino["qr"],))
    mondo.db.execute("INSERT INTO wine_gs1_lots (wine_id,gtin,lot) VALUES (%s,%s,'L1')", (vino["id"], GIUSTO))
    for pagina in PAGINE:
        assert apre(mondo.mia["titolare"], f"/app/wine/{vino['id']}/{pagina}").status_code == 200


# ---------------------------------------------------------------- «Gestisco io»


def invita(lotto, tipo, chi, vino=None, etichetta=None):
    return invitations.create_invitation(
        invite_type=tipo, inviter=lotto.titolare, recipient_email=chi["email"], winery_id=lotto.mondo.mia["id"],
        label_id=(etichetta or lotto.etichette[0]) if tipo == "label" else None,
        wine_id=(vino or lotto.vino)["id"] if tipo == "wine" else None, permissions={"can_view": True})


def gestisco_io(lotto):
    risposta = lotto.mondo.invia(lotto.titolare, f"/app/wine/{lotto.vino['id']}/management/set", management_value="self")
    assert risposta.status_code == 303
    dove = risposta.headers["location"].split("#")[0]
    return dove, parole(lotto.mondo.apre(lotto.titolare, dove).text)


@pytest.mark.integration
@pytest.mark.parametrize("resta", [False, True])
@pytest.mark.parametrize("tipo", ["label", "wine"])
@pytest.mark.parametrize("stato, conta", [("attesa", True), ("scaduto", False), ("annullato", False), ("rifiutato", False),
                                          ("accettato", False), ("reinviato", True)])
def test_the_words_match_the_database(mondo, tipo, stato, conta, resta):  # noqa: F811
    lotto = Lotto(mondo)
    invito = invita(lotto, tipo, lotto.arrivato)
    if stato == "scaduto":
        mondo.db.execute("UPDATE invites SET expires_at=now()-interval '1 second' WHERE id=%s", (invito["id"],))
    elif stato in ("annullato", "reinviato"):
        invitations.revoke_or_resend(invite_id=invito["id"], actor=lotto.titolare, resend=stato == "reinviato")
    elif stato in ("accettato", "rifiutato"):
        invitations.decide_invitation(raw=invito["raw_token"], user=lotto.arrivato,
                                      decision="accept" if stato == "accettato" else "reject")
    if resta:
        orfano = mondo.persona("studio")
        mondo.db.execute("ALTER TABLE label_collaborators DISABLE TRIGGER USER")
        mondo.db.execute("""INSERT INTO label_collaborators (wine_label_id,collaborator_user_id,role,can_view)
                            VALUES (%s,%s,'studio',TRUE)""", (lotto.etichette[1], orfano["id"]))
        mondo.db.execute("ALTER TABLE label_collaborators ENABLE TRIGGER USER")
    prima = mondo.db.execute("SELECT id,status FROM invites ORDER BY id").fetchall()
    dove, testo = gestisco_io(lotto)
    assert ((RESTA in testo), (FATTO in testo), (INVITO in testo)) == (resta, not resta, conta)
    assert bool(lotto.di_chi()) is resta
    assert mondo.db.execute("SELECT id,status FROM invites ORDER BY id").fetchall() == prima
    # Né l'indirizzo né la frase dicono chi è stato invitato.
    assert lotto.arrivato["email"] not in dove and "%40" not in dove and "@" not in dove


@pytest.mark.integration
def test_other_wines_and_other_wineries_do_not_count(mondo):  # noqa: F811
    lotto, altro = Lotto(mondo), mondo.vino(mondo.mia)
    invita(lotto, "wine", lotto.arrivato, altro) if mondo.etichetta(altro) else None
    invita(lotto, "label", lotto.arrivato, etichetta=mondo.etichetta(altro))
    fuori = mondo.vino(mondo.altra)
    mondo.etichetta(fuori)
    invitations.create_invitation(invite_type="wine", inviter=mondo.altra["titolare"], recipient_email=lotto.arrivato["email"],
                                  winery_id=mondo.altra["id"], wine_id=fuori["id"], permissions={"can_view": True})
    _, testo = gestisco_io(lotto)
    assert FATTO in testo and INVITO not in testo and RESTA not in testo


@pytest.mark.integration
def test_only_the_owner_asks_and_an_unknown_sentence_is_not_shown(mondo):  # noqa: F811
    lotto = Lotto(mondo)
    invita(lotto, "wine", lotto.arrivato)
    indirizzo = f"/app/wine/{lotto.vino['id']}"
    for persona in (lotto.prima, lotto.arrivato, mondo.altra["titolare"], amministratore(mondo, mondo.altra)):
        risposta = mondo.invia(persona, indirizzo + "/management/set", management_value="self")
        assert risposta.status_code == 403 and "invito" not in risposta.text.lower() and "msg=" not in risposta.headers.get("location", "")
    assert lotto.di_chi() == [lotto.prima["id"]] * 2
    assert INVITO not in parole(mondo.apre(lotto.prima, indirizzo).text)
    assert "un invito in attesa: premi" not in parole(
        mondo.apre(lotto.titolare, indirizzo + "?msg=C%E2%80%99%C3%A8+un+invito+in+attesa%3A+premi+qui").text)


# ---------------------------------------------------------------- date, QR usati, pulsanti spenti


@pytest.mark.parametrize("valore", [None, 0, "", "0", "ieri", [], 10**20])
def test_an_empty_or_broken_date_never_stops_the_label_page(valore):
    assert label_hub_ui._fmt_ts(valore) in ("-", "01/01/1970 alle 01:00")


@pytest.mark.parametrize("istante, atteso", [
    (1774745999, "29/03/2026 alle 01:59"), (1774746000, "29/03/2026 alle 03:00"),
    (1792889999, "25/10/2026 alle 02:59"), (1792890000, "25/10/2026 alle 02:00"), (1798758000, "01/01/2027 alle 00:00")])
def test_the_date_follows_the_italian_clock(istante, atteso):
    assert label_hub_ui._fmt_ts(istante) == atteso


@pytest.mark.integration
@pytest.mark.parametrize("anni, usati", [("10", 1), ("25", 2)])
def test_the_lot_really_uses_what_the_page_says(shop, anni, usati):  # noqa: F811
    shop.credits(4)
    testo = parole(shop.page())
    assert "Questo lotto usa 1 QR vino (2 per la durata di 25 anni)" in testo and f"{anni} anni · usa {usati} QR vino" in testo
    assert shop.send(shop.form(qr_duration_years=anni)).status_code == 303
    assert tuple(shop.totals())[2:] == (1, 4 - usati)


def test_the_new_rule_touches_only_buttons_that_are_off():
    regole = re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", CSS, flags=re.DOTALL))
    spente = [(s.strip(), c) for s, c in regole if "disabled" in s]
    assert [s for s, _ in spente] == ['.btn.btn:is(:disabled, [aria-disabled="true"])']
    colori = dict(re.findall(r"(background|color):(#[0-9a-f]{6})", spente[0][1]))

    def luce(colore):
        parti = [int(colore[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        return sum(p * (v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4) for p, v in zip((.2126, .7152, .0722), parti))

    assert (luce(colori["background"]) + .05) / (luce(colori["color"]) + .05) >= 4.5
