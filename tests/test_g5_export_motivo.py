"""Ricerca etichette senza niente da scaricare: la pagina dice perche'."""
import pytest

from qrfacile_app.labels_search import _downloads_html

NOTHING = "Nessun QR da scaricare in questi risultati."
PERMISSION = "Per scaricare il QR chiedi il permesso alla cantina."
QR = "Etichette senza un QR collegato a una pagina: {}."


def row(downloadable, qr_opens):
    return {"label_id": 91, "wine_name": "Rosso", "downloadable": downloadable, "qr_opens": qr_opens}


@pytest.mark.parametrize("rows, present, absent", [
    ([row(False, True)], [PERMISSION], ["senza un QR"]),
    ([row(True, False), row(True, None)], [QR.format(2)], [PERMISSION]),
    ([row(False, True), row(True, False)], [PERMISSION, QR.format(1)], []),
    # Senza permesso si parla solo del permesso, non dello stato del QR.
    ([row(False, False)], [PERMISSION], ["senza un QR"]),
], ids=["permesso", "qr", "entrambi", "permesso e qr"])
def test_the_reason_is_shown_without_buttons(rows, present, absent):
    text = _downloads_html(rows)
    assert all(part in text for part in [NOTHING, *present])
    assert not any(part in text for part in [*absent, "<a ", "Rosso", "91"])


def test_no_reason_without_results_or_with_a_downloadable_one():
    assert _downloads_html([]) == ""
    text = _downloads_html([row(True, True), row(False, True)])
    assert NOTHING not in text and text.count("<a ") == 2
