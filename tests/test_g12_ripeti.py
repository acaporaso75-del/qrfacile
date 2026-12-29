"""TEMPORANEO, si toglie nel prossimo invio: la misura delle letture ripetuta, con la memoria valida e scaduta."""
import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g11_verifica_affidi import (
    test_reads_do_not_grow_with_the_wines as misura_delle_letture,
)

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("memoria", ["valida", "scaduta"])
@pytest.mark.parametrize("volta", range(20))
def test_la_misura_regge(mondo, monkeypatch, volta, memoria):  # noqa: F811
    misura_delle_letture(mondo, monkeypatch, memoria)
