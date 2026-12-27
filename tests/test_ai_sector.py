import pytest

from qrfacile_app.ai_design import SAMPLES, sample
from qrfacile_app.ai_sector import SECTORS, prepare
from qrfacile_app.ai_studio import cards


@pytest.mark.parametrize("module", list(SAMPLES))
@pytest.mark.parametrize("topic", list(SECTORS))
def test_sector(module, topic):
    d = sample(module)
    d.update(company="<script>", brief="test", title="Pagina", cover=True)
    prepare(d, topic)
    html = cards(module, d, ["Forma", "Terra", "Orbita"], 1)
    assert html.count('class="phone premium') == 3
    assert "<script>" not in html and "&lt;script&gt;" in html
    if topic == "solar":
        assert html.count("Pannelli solari") == 3 and "art sample" not in html
    if module not in ("marketing", "link"):
        assert 'class="cta"' not in html
    d.update(photo="a" * 64)
    assert cards(module, d, ["Forma"] * 3, 1).count("/media/" + "a" * 64) == 3


def test_detection():
    d = sample("link")
    d.update(brief="Fotovoltaico per le aziende", title="Energia")
    prepare(d)
    assert d["topic"] == "solar"
    d.update(brief="Fotovoltaico e arredamento")
    prepare(d)
    assert d["topic"] == "auto"
    with pytest.raises(ValueError):
        prepare(d, "../unknown")
