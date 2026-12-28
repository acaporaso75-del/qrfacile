"""Owner-operated SEC-001 review. Set DATABASE_URL via the existing protected environment.

Print aggregate evidence only. A non-owner may be an authorized delegate.
Missing history, deleted resources and historical ownership cannot be inferred.
"""
import os
import sys

import psycopg
from psycopg import sql

TABLES = ("wine_assets", "wine_ingredients", "wine_allergens",
          "wine_nutrition", "qr_wines", "credit_ledger")


def inspect(conn, table, columns):
    fields = columns.get(table, set())
    if not fields:
        print(table, "tabella assente o non visibile")
        return
    if table == "qr_wines":
        joins = "LEFT JOIN public.wineries w ON w.id=t.winery_id"
    else:
        if table == "credit_ledger":
            if not {"ref_table", "ref_id"} <= fields:
                print(table, "collegamento al vino non ricostruibile")
                return
            link = "t.ref_table='qr_wines' AND t.ref_id=q.id"
        else:
            link = "t.wine_id=q.id"
        joins = ("LEFT JOIN public.qr_wines q ON " + link +
                 " LEFT JOIN public.wineries w ON w.id=q.winery_id")
    sources = []
    for field in ("updated_by", "updated_by_user_id"):
        if field in fields:
            sources.append((field, sql.SQL("t.{}").format(sql.Identifier(field)), sql.SQL("")))
    audit = columns.get("audit_log", set())
    actor = next((f for f in ("actor_user_id", "user_id") if f in audit), None)
    if actor and "id" in fields and {"entity_type", "entity_id", "action"} <= audit:
        sources.append(("audit_log", sql.SQL("a.{}").format(sql.Identifier(actor)), sql.SQL("""
            JOIN public.audit_log a ON a.entity_type = {entity}
             AND a.entity_id::text=t.id::text
             AND lower(a.action) ~ '(^|[^a-z])(insert|create|created|add|added|update|updated|edit|edited|save|saved|delete|deleted|remove|removed|upload|uploaded|debit|debited)([^a-z]|$)'
        """).format(entity=sql.Literal(table))))
    if not sources:
        print(table, "autore non ricostruibile da updated_by o audit_log con ID univoco")
    for source, actor_expr, audit_join in sources:
        query = sql.SQL("""
            SELECT count(*),
                   count(*) FILTER (WHERE {actor} IS NULL OR w.owner_user_id IS NULL),
                   count(*) FILTER (WHERE {actor}::text <> w.owner_user_id::text)
            FROM public.{table} t {joins} {audit}
        """).format(actor=actor_expr, table=sql.Identifier(table),
                    joins=sql.SQL(joins), audit=audit_join)
        total, unknown, different = conn.execute(query).fetchone()
        print(table, source, "righe/eventi", total, "non attribuibili", unknown,
              "autore diverso", different)
        if total == unknown:
            print(table, source, "nessuna attribuzione ricostruibile")


def main():
    print("Solo righe ancora presenti e proprietario attuale. Per il registro si considerano "
          "solo entity_type uguale alla tabella e azioni di modifica riconosciute. "
          "Crediti solo con riferimento qr_wines. Fonti sovrapponibili. "
          "Verificare deleghe e admin. Zero riscontri non esclude incidenti.")
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '30s'")
        conn.execute("SET LOCAL lock_timeout = '2s'")
        conn.execute("SET LOCAL search_path = pg_catalog")
        columns = {}
        for table, field in conn.execute("""
            SELECT table_name, column_name FROM information_schema.columns
            WHERE table_schema='public' AND table_name=ANY(%s)
        """, (list(TABLES) + ["audit_log"],)):
            columns.setdefault(table, set()).add(field)
        for table in TABLES:
            try:
                with conn.transaction():
                    inspect(conn, table, columns)
            except psycopg.Error as error:
                print(table, "verifica incompleta, SQLSTATE", error.sqlstate)
        conn.rollback()


if __name__ == "__main__":
    try:
        main()
    except (KeyError, psycopg.Error, ValueError):
        sys.exit("Verifica incompleta. Controllare DATABASE_URL e privilegi di sola lettura.")
