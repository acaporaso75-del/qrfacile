"""Il cookie che ricorda l'invito aperto: un valore rovinato vale come nessun invito, mai come errore."""
import pytest
from fastapi import Request

from qrfacile_app import invitations_ui


def richiesta(cookie: bytes) -> Request:
    return Request({"type": "http", "method": "GET", "path": "/", "query_string": b"",
                    "headers": [(b"cookie", b"invite_resume=" + cookie)]})


@pytest.mark.parametrize("cookie", [
    b"", b"7", b"7.", b".firma", b"7.firma", b"-7.firma", "7.firmà".encode("latin-1"), "²³.firma".encode("latin-1"),
    b"9" * 5000 + b".firma", b"9" * 19 + b".firma",
], ids=["vuoto", "senza-firma", "firma-vuota", "senza-numero", "firma-falsa", "negativo", "accento", "apici", "migliaia-di-cifre", "oltre-bigint"])
def test_un_cookie_rovinato_vale_come_nessun_invito(cookie):
    assert invitations_ui._resume_id(richiesta(cookie)) is None


def test_un_numero_troppo_grande_non_vale_neanche_se_firmato():
    valore = invitations_ui._resume_value(10**18).encode()
    assert invitations_ui._resume_id(richiesta(valore)) is None


@pytest.mark.parametrize("numero", [1, 7, 10**18 - 1])
def test_il_cookie_giusto_resta_valido(numero):
    assert invitations_ui._resume_id(richiesta(invitations_ui._resume_value(numero).encode())) == numero
