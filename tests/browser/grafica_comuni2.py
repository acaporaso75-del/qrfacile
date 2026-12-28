"""Bozze di grafica gia' scelte, scritte nel database: nessun modello AI viene chiamato."""
from __future__ import annotations

from passi_comuni2 import migrazioni_di_staging
from psycopg.types.json import Jsonb


def tabelle_della_grafica(dsn):
    migrazioni_di_staging(dsn, "module_plans_trial", "ai_page_bindings", "ai_trials_staging")


def scegli_grafica(db, account, modulo):
    from qrfacile_app.ai_design import STYLES, sample

    testi = {**sample(modulo), "company": f"Ditta {account['codice']}", "guided": True, "actions": []}
    return db.execute(
        """INSERT INTO ai_studio_designs (owner_id, module, model, prompt, proposals, action, selected, reviewer_id)
           VALUES (%s,%s,'prova',%s,%s,'approve_preview',0,%s) RETURNING id""",
        (account["id"], modulo, Jsonb(testi), Jsonb(list(STYLES)[:3]), account["id"])).fetchone()["id"]
