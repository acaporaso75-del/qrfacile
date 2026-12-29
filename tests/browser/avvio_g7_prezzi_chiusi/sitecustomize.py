"""Avviatore dell'area g7_prezzi_chiusi: quello di g6_vendite_chiuse, con le sue protezioni, esteso alla pagina dei prezzi."""
from pathlib import Path

_chiuse = Path(__file__).resolve().parents[1] / "avvio_g6_vendite_chiuse" / "sitecustomize.py"
exec(compile(_chiuse.read_text(encoding="utf-8"), str(_chiuse), "exec"))
_CAMBI["qrfacile_app.pricing_ui"] = _pagina_di_vendita  # noqa: F821
