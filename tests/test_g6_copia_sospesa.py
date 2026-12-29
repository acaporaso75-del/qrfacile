"""La copia dei lotti è sospesa: la pagina lo spiega, l'invio è rifiutato e chi non aveva accesso continua a non averlo."""
import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g4_sola_vista import whole
from test_g5_cruscotto import buttons, main_part

pytestmark = pytest.mark.integration
COPIA, TITOLO = "/app/bulk/clone", "La copia dei lotti è sospesa"
CHIEDI = "chiedi alla cantina il permesso di creare"
RUOLI = ("winery", "studio", "collaborator", "admin")
TABELLE = ("qr_items", "qr_wines", "wine_labels", "label_collaborators", "credit_ledger", "wines_master")


def fotografia(mondo):  # noqa: F811
    return {t: mondo.db.execute(f"SELECT * FROM {t} ORDER BY id").fetchall() for t in TABELLE}


def al_lavoro(mondo, ruolo, *, crea=True):  # noqa: F811
    """(persona, etichetta): un vino della cantina su cui la persona può lavorare."""
    vino = mondo.vino(mondo.mia)
    if ruolo in ("winery", "admin"):
        return (mondo.mia["titolare"] if ruolo == "winery" else mondo.persona("admin")), mondo.etichetta(vino)
    persona = mondo.persona(ruolo)
    mondo.collega(persona, mondo.mia, crea=crea)
    return persona, mondo.etichetta(vino, persona)


@pytest.mark.parametrize("ruolo", RUOLI)
def test_la_pagina_dice_che_e_sospesa_e_porta_a_nuovo_lotto(mondo, ruolo):  # noqa: F811
    persona, etichetta = al_lavoro(mondo, ruolo)
    prima = fotografia(mondo)
    for indirizzo, nuovo in ((COPIA, "/app/new-wine"), (f"{COPIA}?label_id={etichetta}", f"/app/new-wine?winery_id={mondo.mia['id']}")):
        html = main_part(whole(mondo, persona, indirizzo))
        assert TITOLO in html and CHIEDI not in html
        assert (nuovo, "Nuovo lotto") in buttons(html)
        assert COPIA not in html and "<textarea" not in html and "Clona" not in html
        assert mondo.apre(persona, nuovo).status_code == 200
    assert fotografia(mondo) == prima


@pytest.mark.parametrize("ruolo", RUOLI)
@pytest.mark.parametrize("campi", [{"lots": "L24-001\nL24-002"}, {"lots": " \n "}, {}], ids=["due lotti", "righe vuote", "senza lotti"])
def test_l_invio_e_rifiutato_e_non_crea_nulla(mondo, ruolo, campi):  # noqa: F811
    persona, etichetta = al_lavoro(mondo, ruolo)
    prima = fotografia(mondo)
    risposta = mondo.invia(persona, COPIA, label_id=etichetta, **campi)
    assert risposta.status_code == 409
    assert f"{TITOLO}: non è stata creata nessuna etichetta." in risposta.text and "«Nuovo lotto»" in risposta.text
    assert fotografia(mondo) == prima


@pytest.mark.parametrize("ruolo", ["studio", "collaborator"])
def test_chi_non_puo_creare_legge_a_chi_chiedere(mondo, ruolo):  # noqa: F811
    persona, etichetta = al_lavoro(mondo, ruolo, crea=False)
    html = main_part(whole(mondo, persona, COPIA))
    assert TITOLO in html and CHIEDI in html and "/app/new-wine" not in html
    assert mondo.apre(persona, f"{COPIA}?label_id={etichetta}").status_code == 403
    assert mondo.invia(persona, COPIA, label_id=etichetta, lots="L1").status_code == 403


def test_gli_accessi_restano_quelli_di_prima(mondo):  # noqa: F811
    _, etichetta = al_lavoro(mondo, "winery")
    estranei = [mondo.altra["titolare"]]
    for ruolo in ("studio", "collaborator"):
        senza_incarico = mondo.persona(ruolo)
        mondo.collega(senza_incarico, mondo.mia)
        estranei += [senza_incarico, mondo.persona(ruolo)]
    prima = fotografia(mondo)
    for persona in estranei:
        for risposta in (mondo.apre(persona, f"{COPIA}?label_id={etichetta}"), mondo.invia(persona, COPIA, label_id=etichetta, lots="L1")):
            assert risposta.status_code == 403 and TITOLO not in risposta.text, persona["role"]
    azienda = mondo.persona("business")
    assert mondo.apre(azienda, COPIA).status_code == 403
    assert mondo.invia(azienda, COPIA, label_id=etichetta, lots="L1").status_code == 403
    titolare = mondo.mia["titolare"]
    assert mondo.apre(titolare, f"{COPIA}?label_id=999999").status_code == 404
    assert mondo.invia(titolare, COPIA, label_id=999999, lots="L1").status_code == 404
    altrove = mondo.client.post(COPIA, data={"label_id": etichetta, "lots": "L1"}, headers={"origin": "https://altro.example.test"})
    assert altrove.status_code == 403 and TITOLO not in altrove.text
    assert fotografia(mondo) == prima
