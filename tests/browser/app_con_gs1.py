"""L'app vera con la retroetichetta e la stampa GS1 accese, solo per l'area sito_retro.

``main.py`` le accende soltanto con APP_ENV=staging, che accetta un solo database vero. Qui l'ambiente resta "test"
sul database locale: si accende la stessa opzione e si collegano gli stessi due router, come fa ``main.py``.
"""
from qrfacile_app.gs1_ui import router as gs1_router
from qrfacile_app.main import RUNTIME_CONFIG, app
from qrfacile_app.retro_ui import router as retro_router

assert RUNTIME_CONFIG.environment == "test" and RUNTIME_CONFIG.database_host == "127.0.0.1"
app.state.gs1_print = True
app.include_router(gs1_router)
app.include_router(retro_router)
