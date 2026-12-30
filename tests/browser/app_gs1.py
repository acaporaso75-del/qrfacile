"""L'app con la stampa GS1 accesa, per le sole prove dell'area stampa_gs1.

main.py la accende solo nello staging vero, che pretende il suo database: qui l'ambiente
resta "test" e si aggiungono gli stessi due router con le stesse impostazioni.
"""
from qrfacile_app.gs1_ui import router as gs1
from qrfacile_app.main import app
from qrfacile_app.retro_ui import router as retro

app.state.gs1_print = True
prima = len(app.router.routes)
app.include_router(gs1)
app.include_router(retro)
# Le pagine storiche accettano qualunque indirizzo e sono in fondo: i nuovi percorsi vanno prima.
nuovi = app.router.routes[prima:]
del app.router.routes[prima:]
app.router.routes[0:0] = nuovi
