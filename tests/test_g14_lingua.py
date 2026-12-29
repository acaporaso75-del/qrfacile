"""Pagina del vino: lingua annunciata nel menu e nella risposta, indicazioni di raccolta anche nell'anteprima della cantina."""
import re

import pytest
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.testclient import TestClient
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa

from qrfacile_app import auth_core
from qrfacile_app.public_recycling_catalog_middleware import (
    PublicRecyclingCatalogMiddleware,
)
from qrfacile_app.shield import wine as copie

NOMI = {"it": "Lingua", "en": "Language"}


@pytest.mark.parametrize("percorso, aggiunte", [
    ("/e/PROVA", True), ("/preview/PROVA", True), ("/app/wine/41/preview", True), ("/app/wine/41/preview/", True),
    ("/app/wine/41/review", False), ("/app/wine/41/export/preview", False), ("/app/wine/abc/preview", False),
    ("/app/wine/41/preview/altro", False), ("/app/link/41/preview", False),
])
def test_indicazioni_di_raccolta_solo_nelle_pagine_del_vino(percorso, aggiunte):
    app = FastAPI()
    app.add_middleware(PublicRecyclingCatalogMiddleware)

    @app.get("/{resto:path}")
    def pagina(resto: str):
        return HTMLResponse("<html><body>vino</body></html>", headers={"Content-Language": "en", "Vary": "Accept-Language"})

    risposta = TestClient(app).get(percorso)
    assert ("qrf-public-recycle-meta" in risposta.text) is aggiunte
    assert risposta.text.startswith("<html><body>vino") and risposta.text.endswith("</body></html>")
    assert (risposta.headers["content-language"], risposta.headers["vary"]) == ("en", "Accept-Language")


def controlla_lingua(risposta, lingua, percorso):
    assert risposta.status_code == 200
    assert f'<html lang="{lingua}">' in risposta.text
    assert risposta.headers["content-language"] == lingua
    assert "accept-language" in risposta.headers["vary"].lower()
    menu = re.search(r"<nav class='languageSwitch' aria-label='([^']*)'>(.*?)</nav>", risposta.text)
    assert menu and menu[1] == NOMI[lingua]
    voci = re.findall(r"<a ([^>]*)>([^<]*)</a>", menu[2])
    assert [testo for _, testo in voci] == ["IT", "EN"]
    for codice, (attributi, _) in zip(NOMI, voci, strict=True):
        assert f"href='{percorso}?lang={codice}'" in attributi and f"hreflang='{codice}'" in attributi
        assert f" lang='{codice}'" in attributi
        assert ("aria-current='page'" in attributi) is (codice == lingua)
        assert ("langLink active" in attributi) is (codice == lingua)


@pytest.mark.integration
def test_lingua_annunciata_nel_menu_e_nella_risposta(mondo):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    mondo.db.execute("UPDATE qr_items SET status='attiva' WHERE id=%s", (vino["qr"],))
    mondo.monkeypatch.setattr(auth_core, "get_current_user", lambda request: None)
    pubblica, anteprima = f"/e/{vino['slug']}", f"/app/wine/{vino['id']}/preview"
    # Il parametro vince sull'intestazione; una lingua che non c'e' porta all'italiano.
    casi = [("", None, "it"), ("", "en-GB,en;q=0.9", "en"), ("", "de", "it"), ("", "en;q=0.5,it;q=0.9", "it"),
            ("?lang=it", "en", "it"), ("?lang=en", "it", "en"), ("?lang=de", "en", "en")]
    for coda, preferite, lingua in casi:
        intestazioni = {"accept-language": preferite} if preferite else {}
        controlla_lingua(mondo.client.get(pubblica + coda, headers=intestazioni), lingua, pubblica)
    for lingua in NOMI:
        risposta = mondo.apre(mondo.mia["titolare"], f"{anteprima}?lang={lingua}")
        controlla_lingua(risposta, lingua, anteprima)
        assert risposta.headers["cache-control"] == "no-store"
        assert "qrf-public-recycle-meta" in risposta.text


@pytest.mark.integration
def test_lingua_della_copia_approvata_e_della_pagina_non_pubblicata(mondo):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    mondo.monkeypatch.setattr(auth_core, "get_current_user", lambda request: None)
    chiusa = mondo.client.get(f"/e/{vino['slug']}?lang=en")
    assert "Etichetta non ancora pubblicata" in chiusa.text and chiusa.headers["content-language"] == "it"
    mondo.db.execute("UPDATE qr_items SET status='attiva' WHERE id=%s", (vino["qr"],))
    mondo.monkeypatch.setattr(copie, "enabled", lambda: True)
    mondo.monkeypatch.setattr(copie, "current", lambda cur, row, lingua: HTMLResponse(f"copia {lingua}", headers={"Cache-Control": "no-store"}))
    for lingua in NOMI:
        risposta = mondo.client.get(f"/e/{vino['slug']}", headers={"accept-language": lingua})
        assert risposta.text == f"copia {lingua}" and risposta.headers["cache-control"] == "no-store"
        assert risposta.headers["content-language"] == lingua and "accept-language" in risposta.headers["vary"].lower()
