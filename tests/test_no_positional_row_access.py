"""pg() restituisce dizionari: row[0] e l'assegnazione a più nomi non funzionano.

Il controllo segue, dentro ogni funzione, i nomi che ricevono fetchone()/fetchall().
Non segnala le liste (`rows[0]`), né le funzioni che gestiscono da sole le due forme
(`isinstance(row, dict)`) o che chiedono `tuple_row` in modo esplicito. Una funzione che
apre da sé un file SQLite riceve vere tuple: è esclusa solo se non usa anche pg().
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _own_nodes(root):
    stack = list(ast.iter_child_nodes(root))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, FUNCTIONS):
            stack.extend(ast.iter_child_nodes(node))


def _positional(node):
    index = node.slice
    if isinstance(index, ast.UnaryOp):
        index = index.operand
    return isinstance(index, ast.Constant) and type(index.value) is int


def offenders(source: str) -> list[int]:
    tree = ast.parse(source)
    found = set()
    for scope in [tree, *(n for n in ast.walk(tree) if isinstance(n, FUNCTIONS))]:
        nodes = list(_own_nodes(scope))
        if any(isinstance(n, ast.Name) and n.id == "tuple_row" for n in nodes):
            continue
        calls = {ast.unparse(n.func) for n in nodes if isinstance(n, ast.Call)}
        if "sqlite3.connect" in calls and not any(c.split(".")[-1] == "pg" for c in calls):
            continue
        guarded = {n.args[0].id for n in nodes if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                   and n.func.id == "isinstance" and len(n.args) == 2 and isinstance(n.args[0], ast.Name)
                   and "dict" in ast.dump(n.args[1])}
        single, many = {}, {}

        def kind(value):
            while isinstance(value, ast.BoolOp):
                value = value.values[0]
            if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute):
                return {"fetchone": "row", "fetchall": "rows", "fetchmany": "rows"}.get(value.func.attr)
            if isinstance(value, ast.Name):
                return "row" if value.id in single else "rows" if value.id in many else None
            if isinstance(value, ast.Subscript) and _positional(value) and kind(value.value) == "rows":
                return "row"
            return None

        # Un nome usato anche per altro è ambiguo: non viene seguito.
        assigned = [(t, n.value) for n in nodes if isinstance(n, ast.Assign) for t in n.targets]
        assigned += [(n.target, n.value) for n in nodes if isinstance(n, (ast.AnnAssign, ast.NamedExpr)) and n.value]
        loops = [(n.target, n.iter) for n in nodes if isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension))]
        for _ in range(3):
            for target, value in assigned:
                if isinstance(target, ast.Name) and kind(value):
                    (single if kind(value) == "row" else many)[target.id] = True
            for target, value in loops:
                if isinstance(target, ast.Name) and kind(value) == "rows":
                    single[target.id] = True
        ambiguous = {t.id for t, v in assigned if isinstance(t, ast.Name) and not kind(v)
                     and not (isinstance(v, ast.Constant) and v.value is None)}
        ambiguous |= {t.id for t, v in loops if isinstance(t, ast.Name) and kind(v) != "rows"}
        for name in ambiguous | guarded | (single.keys() & many.keys()):
            single.pop(name, None)
            many.pop(name, None)

        for node in nodes:
            if isinstance(node, ast.Subscript) and _positional(node) and kind(node.value) == "row":
                found.add(node.lineno)
        for target, value in assigned:
            if isinstance(target, (ast.Tuple, ast.List)) and kind(value) == "row":
                found.add(target.lineno)
        for target, value in loops:
            if isinstance(target, (ast.Tuple, ast.List)) and kind(value) == "rows":
                found.add(target.lineno)
    return sorted(found)


@pytest.mark.parametrize("body", [
    "row = cur.fetchone(); return row[0]",
    "return cur.fetchone()[0]",
    "rows = cur.fetchall(); return rows[0][1]",
    "return [r[0] for r in cur.fetchall()]",
    "a, b = cur.fetchone(); return a",
    "return {k: v for k, v in cur.fetchall()}",
    "rows = cur.fetchall() or []; return [int(r[-1]) for r in rows]",
])
def test_detects_positional_access(body):
    assert offenders(f"def f(cur):\n    {body}\n") == [2]


@pytest.mark.parametrize("body", [
    "row = cur.fetchone(); return row['id']",
    "rows = cur.fetchall(); return rows[0]['id']",
    "rows = cur.fetchall(); return rows[0]",
    "row = cur.fetchone(); return row['n'] if isinstance(row, dict) else row[0]",
    "parts = text.split(); return parts[0]",
    "return [r[0] for r in PAIRS]",
])
def test_ignores_correct_code(body):
    assert offenders(f"def f(cur):\n    {body}\n") == []


def test_sqlite_rows_are_tuples_but_pg_is_still_checked():
    sqlite = "def f():\n    with sqlite3.connect(p) as db: a, b = db.execute(q).fetchone()\n"
    assert offenders(sqlite) == []
    assert offenders(sqlite + "    with pg() as c: return c.execute(q).fetchone()[0]\n") == [2, 3]


def test_application_reads_rows_by_name():
    bad = {}
    for path in sorted((ROOT / "qrfacile_app").rglob("*.py")):
        lines = offenders(path.read_text(encoding="utf-8"))
        if lines:
            bad[path.relative_to(ROOT).as_posix()] = lines
    assert bad == {}
