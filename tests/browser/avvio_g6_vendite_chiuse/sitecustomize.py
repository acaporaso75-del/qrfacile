"""Avviatore dell'area g6_vendite_chiuse: quello di g5_link_spento, con le sue protezioni, senza avvisi di pagamento configurati."""
from pathlib import Path

_vendita = Path(__file__).resolve().parents[1] / "avvio_g5_link_spento" / "sitecustomize.py"
exec(compile(_vendita.read_text(encoding="utf-8"), str(_vendita), "exec"))
del _CAMBI["qrfacile_app.paypal_ui"]  # noqa: F821
