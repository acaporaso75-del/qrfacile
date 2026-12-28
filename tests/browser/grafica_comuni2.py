"""Bozze di grafica gia' scelte, scritte nel database: nessun modello AI viene chiamato."""
from __future__ import annotations

from passi_comuni2 import migrazioni_di_staging
from psycopg.types.json import Jsonb


def tabelle_della_grafica(dsn):
    migrazioni_di_staging(dsn, "module_plans_trial", "ai_page_bindings", "ai_trials_staging")


def testi_scelti(account, modulo):
    from qrfacile_app.ai_design import sample

    return {**sample(modulo), "company": f"Ditta {account['codice']}", "guided": True, "actions": []}


def proposte():
    from qrfacile_app.ai_design import STYLES

    return list(STYLES)[:3]


def scegli_grafica(db, account, modulo):
    return db.execute(
        """INSERT INTO ai_studio_designs (owner_id, module, model, prompt, proposals, action, selected, reviewer_id)
           VALUES (%s,%s,'prova',%s,%s,'approve_preview',0,%s) RETURNING id""",
        (account["id"], modulo, Jsonb(testi_scelti(account, modulo)), Jsonb(proposte()), account["id"])).fetchone()["id"]


def fascia(modulo, account):
    """Quello che la grafica scelta aggiunge in cima alla pagina pubblica."""
    from qrfacile_app.ai_bindings import banner

    return banner(modulo, {"prompt": testi_scelti(account, modulo), "proposals": proposte(), "selected": 0}, {})


def grafica_applicata(db, account):
    return [(r["module"], r["slug"], r["design_id"]) for r in db.execute(
        "SELECT module, slug, design_id FROM ai_page_bindings WHERE owner_id=%s", (account["id"],))]


def confermate(db, account):
    """Conferme AI consumate dal piano di questo account."""
    return [r["resource"] for r in db.execute(
        """SELECT a.resource FROM module_allocations a JOIN module_passes p ON p.id=a.pass_id
           WHERE p.owner_id=%s AND a.kind='ai'""", (account["id"],))]
