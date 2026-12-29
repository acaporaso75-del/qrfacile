"""L'anteprima nomina anche i dati sbagliati, come le altre pagine; lo storico salva lo stesso piano della pagina."""
import html as entita
import json
import re

import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g4_sola_vista import whole
from test_g9_verifica_dati import BUONO, CASI, DATI, scrivi

from qrfacile_app import publish_routes
from qrfacile_app.services import wine_compliance_replay as storico
from qrfacile_app.wine_compliance_engine_ui import _read_payload

pytestmark = pytest.mark.integration
VUOTO = ("nessuno", "nessuno", "assente", "nessuno")
ELENCO = {"it": "Risultano ancora da completare:", "en": "The following data still needs to be completed:"}
SOLI = {"it": dict(zip(("ingredienti", "allergeni", "riciclabilità", "riciclabilità da correggere"), (0, 1, 3, 3), strict=True)),
        "en": dict(zip(("ingredients", "allergens", "recyclability", "recyclability to correct"), (0, 1, 3, 3), strict=True))}


def elenco(html, lingua="it"):
    trovato = re.search(rf"{ELENCO[lingua]}\s*<b>([^<]+)</b>", entita.unescape(html))
    return trovato[1].split(", ") if trovato else []


def dati(voci, lingua="it"):
    """Ogni voce sotto il suo dato, una volta sola: quello che non è fra gli altri è un valore nutrizionale."""
    return [DATI[n] for n in dict.fromkeys(SOLI[lingua].get(voce, 2) for voce in voci)]


def test_l_anteprima_nomina_gli_stessi_dati_della_pubblicazione(mondo):  # noqa: F811
    vino, chi, diversi = mondo.vino(mondo.mia), mondo.mia["titolare"], []
    for caso in [VUOTO, *CASI]:
        attesi = scrivi(mondo, vino, caso)
        for lingua in ELENCO:
            voci = elenco(whole(mondo, chi, f"/app/wine/{vino['id']}/preview?lang={lingua}"), lingua)
            if dati(voci, lingua) != attesi or len(voci) != len(set(voci)):
                diversi.append((caso, lingua, voci, attesi))
    assert not diversi, diversi


SBAGLIATI = {
    "ingredienti di soli spazi": (("soli spazi", *BUONO[1:]), ["ingredienti"], ["ingredients"]),
    "energia negativa": ((*BUONO[:2], "energia negativa", BUONO[3]), ["valori nutrizionali da correggere"], ["nutrition values to correct"]),
    "grassi negativi": ((*BUONO[:2], "grassi negativi", BUONO[3]), ["valori nutrizionali da correggere"], ["nutrition values to correct"]),
    "senza codice": ((*BUONO[:3], "tappo senza codice"), ["riciclabilità da correggere"], ["recyclability to correct"]),
    "codice errato": ((*BUONO[:3], "codice di altro materiale"), ["riciclabilità da correggere"], ["recyclability to correct"]),
}


@pytest.mark.parametrize("nome", SBAGLIATI)
def test_le_parole_dell_anteprima_nelle_due_lingue(mondo, nome):  # noqa: F811
    caso, *parole = SBAGLIATI[nome]
    vino, chi = mondo.vino(mondo.mia), mondo.mia["titolare"]
    scrivi(mondo, vino, caso)
    for indirizzo in (f"/app/wine/{vino['id']}/preview", f"/preview/{vino['slug']}"):
        for lingua, attese in zip(ELENCO, parole, strict=True):
            assert elenco(whole(mondo, chi, f"{indirizzo}?lang={lingua}"), lingua) == attese, (indirizzo, lingua)


def test_l_anteprima_nomina_anche_il_nome_del_vino(mondo):  # noqa: F811
    vino, chi = mondo.vino(mondo.mia), mondo.mia["titolare"]
    scrivi(mondo, vino, BUONO)
    mondo.db.execute("UPDATE qr_wines SET wine_name=' ' WHERE id=%s", (vino["id"],))
    assert elenco(whole(mondo, chi, f"/app/wine/{vino['id']}/preview")) == ["nome del vino"]
    assert elenco(whole(mondo, chi, f"/app/wine/{vino['id']}/preview?lang=en"), "en") == ["wine name"]


def test_lo_stato_dell_anteprima_non_contraddice_l_elenco(mondo):  # noqa: F811
    """Vino già pubblicato: con dati da sistemare l'anteprima non dice «Pagina attiva»."""
    vino, chi = mondo.vino(mondo.mia), mondo.mia["titolare"]
    for caso, stato in ((BUONO, "active"), ((*BUONO[:2], "grassi negativi", BUONO[3]), "warning"), (VUOTO, "warning")):
        scrivi(mondo, vino, caso)
        mondo.db.execute("UPDATE qr_items SET status='attiva' WHERE id=%s", (vino["qr"],))
        html = whole(mondo, chi, f"/app/wine/{vino['id']}/preview")
        assert re.search(r'class="statusBadge (\w+)"', html)[1] == stato, caso
        assert ("class='watermark'" in html) is (stato == "warning"), caso


@pytest.mark.parametrize("testo", ["", "  ", None])
def test_un_allergene_senza_testo_e_un_dato_da_completare(mondo, testo):  # noqa: F811
    """Come per i visitatori, che non leggono nessun allergene. La regola di pubblicazione resta quella."""
    vino, chi = mondo.vino(mondo.mia), mondo.mia["titolare"]
    scrivi(mondo, vino, (*BUONO[:2], "senza sale", BUONO[3]))
    mondo.db.execute("UPDATE wine_allergens SET custom_text=%s WHERE wine_id=%s", (testo, vino["id"]))
    indirizzi = f"/app/wine/{vino['id']}/preview", f"/preview/{vino['slug']}"
    for indirizzo in indirizzi:
        assert elenco(whole(mondo, chi, indirizzo)) == ["allergeni", "sale"]
        assert elenco(whole(mondo, chi, f"{indirizzo}?lang=en"), "en") == ["allergens", "salt"]
    mondo.db.execute("UPDATE wine_nutrition SET salt=0 WHERE wine_id=%s", (vino["id"],))
    mondo.invia(chi, f"/app/wine/{vino['id']}/publish")
    assert mondo.uno("SELECT status FROM qr_items WHERE id=%s", (vino["qr"],)) == "attiva"
    for lingua, parola in (("it", "allergeni"), ("en", "allergens")):
        for indirizzo in indirizzi:
            html = whole(mondo, chi, f"{indirizzo}?lang={lingua}")
            assert elenco(html, lingua) == [parola] and 'class="statusBadge warning"' in html
            assert "Pagina attiva" not in html and "Active page" not in html
        assert not elenco(mondo.client.get(f"/e/{vino['slug']}?lang={lingua}").text, lingua)


def test_i_visitatori_non_leggono_l_elenco(mondo, monkeypatch):  # noqa: F811
    """La pagina pubblica non chiede nemmeno il controllo usato dall'anteprima."""
    vino = mondo.vino(mondo.mia)
    monkeypatch.setattr("qrfacile_app.public._publication_missing_fields", lambda *_: pytest.fail("letto dai visitatori"), raising=False)
    for caso, *_ in SBAGLIATI.values():
        scrivi(mondo, vino, caso)
        for stato in ("bozza", "attiva"):
            mondo.db.execute("UPDATE qr_items SET status=%s WHERE id=%s", (stato, vino["qr"]))
            for lingua in ELENCO:
                pagina = mondo.client.get(f"/e/{vino['slug']}?lang={lingua}")
                assert pagina.status_code == 200 and not elenco(pagina.text, lingua)
                assert "da correggere" not in pagina.text and "to correct" not in pagina.text


# ---------------------------------------------------------------- storico


def salvato(mondo, vino):  # noqa: F811
    """L'ultima verifica salvata, con il testo esatto conservato nel database."""
    riga = mondo.db.execute("""SELECT replay_id::text AS r, snapshot_json::text AS testo, content_hash FROM wine_compliance_replays
                               WHERE wine_id=%s ORDER BY created_at DESC, replay_id DESC LIMIT 1""", (vino["id"],)).fetchone()
    return riga["r"], json.loads(riga["testo"])


def test_lo_storico_salva_il_piano_della_pagina(mondo):  # noqa: F811
    vino, chi, diversi = mondo.vino(mondo.mia), mondo.mia["titolare"], []
    base = f"/app/wine/{vino['id']}"
    for caso in [VUOTO, *CASI]:
        attesi = scrivi(mondo, vino, caso)
        piano = mondo.apre(chi, f"/api/wines/{vino['id']}/compliance-advice").json()
        assert mondo.invia(chi, f"{base}/compliance-replays").status_code == 303
        _, copia = salvato(mondo, vino)
        if copia["advisor"] != piano or copia["advisor"]["priority_counts"]["BLOCKING"] != len(attesi):
            diversi.append((caso, attesi, copia["advisor"]["priority_counts"]))
    assert not diversi, diversi


def test_anche_api_e_pubblicazione_salvano_lo_stesso_piano(mondo):  # noqa: F811
    vino, chi = mondo.vino(mondo.mia), mondo.mia["titolare"]
    scrivi(mondo, vino, (*BUONO[:2], "senza sale", BUONO[3]))
    piano = mondo.apre(chi, f"/api/wines/{vino['id']}/compliance-advice").json()
    assert piano["priority_counts"]["BLOCKING"] == 1 and piano["publishable"] is False
    assert mondo.invia(chi, f"/api/wines/{vino['id']}/compliance-replays").json()["snapshot"]["advisor"] == piano
    # Pubblicazione rifiutata: la verifica salvata dice lo stesso no.
    assert "err=dati_mancanti" in mondo.invia(chi, f"/app/wine/{vino['id']}/publish").headers["location"]
    copia = salvato(mondo, vino)[1]
    assert copia["reason"] == "publication" and copia["advisor"] == piano


def test_le_verifiche_gia_salvate_restano_uguali_e_si_aprono(mondo):  # noqa: F811
    vino, chi = mondo.vino(mondo.mia), mondo.mia["titolare"]
    scrivi(mondo, vino, VUOTO)
    # Come si salvava prima: il piano senza i dati della pubblicazione.
    storico.persist_replay(storico.build_replay_snapshot(_read_payload(vino["id"]), actor_user_id=chi["id"]))
    vecchia, copia = salvato(mondo, vino)
    assert copia["advisor"]["priority_counts"]["BLOCKING"] < 4
    tutte = "SELECT * FROM wine_compliance_replays WHERE replay_id=%s"
    prima = mondo.db.execute(tutte, (vecchia,)).fetchone()

    assert mondo.invia(chi, f"/app/wine/{vino['id']}/compliance-replays").status_code == 303
    nuova, _ = salvato(mondo, vino)
    assert nuova != vecchia
    elenco_html = whole(mondo, chi, f"/app/wine/{vino['id']}/compliance-replays")
    for codice in (vecchia, nuova):
        assert f"/app/compliance-replays/{codice}'" in elenco_html
        dettaglio = whole(mondo, chi, f"/app/compliance-replays/{codice}")
        assert "Integrità: <b>Integra</b>" in dettaglio and "Esiti motivati" in dettaglio
        assert mondo.apre(chi, f"/api/compliance-replays/{codice}/verify").json()["integrity_valid"] is True
        assert mondo.apre(chi, f"/api/compliance-replays/{codice}/download").json()["snapshot"]["advisor"]["actions"]
    assert mondo.apre(chi, f"/api/compliance-replays/compare/{vecchia}/{nuova}").status_code == 200
    assert mondo.db.execute(tutte, (vecchia,)).fetchone() == prima


def test_la_nota_dello_storico_e_vera_per_le_voci_vecchie_e_nuove(mondo):  # noqa: F811
    """Le voci nuove conservano nel piano ciò che manca: la nota parla solo di ciò che la pagina mostra."""
    vino, chi = mondo.vino(mondo.mia), mondo.mia["titolare"]
    scrivi(mondo, vino, BUONO)
    storico.persist_replay(storico.build_replay_snapshot(_read_payload(vino["id"]), actor_user_id=chi["id"]))
    mondo.invia(chi, f"/app/wine/{vino['id']}/compliance-replays")
    codici = [riga["r"] for riga in mondo.db.execute("SELECT replay_id::text AS r FROM wine_compliance_replays").fetchall()]
    assert len(codici) == 2
    for indirizzo in (f"/app/wine/{vino['id']}/compliance-replays", *(f"/app/compliance-replays/{codice}" for codice in codici)):
        html = whole(mondo, chi, indirizzo)
        assert "non conserva" not in html and "—" in html, indirizzo
        assert "Qui non mostriamo il controllo fatto al momento di pubblicare" in html, indirizzo


def test_se_il_controllo_non_si_legge_la_verifica_si_salva_lo_stesso(mondo, monkeypatch):  # noqa: F811
    vino, chi = mondo.vino(mondo.mia), mondo.mia["titolare"]
    scrivi(mondo, vino, BUONO)
    monkeypatch.setattr(publish_routes, "_publication_missing_fields", lambda *_: 1 / 0)
    assert mondo.invia(chi, f"/app/wine/{vino['id']}/compliance-replays").status_code == 303
    codice, _ = salvato(mondo, vino)
    assert "Integrità: <b>Integra</b>" in whole(mondo, chi, f"/app/compliance-replays/{codice}")
