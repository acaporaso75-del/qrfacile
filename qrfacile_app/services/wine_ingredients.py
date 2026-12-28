"""Order of the ingredients of one wine, as declared by the winery.

The list must be shown by descending weight, which only the winery knows.
A NULL position keeps the alphabetical order of labels saved before the column
existed. Without the column (code installed before the migration) every page
still works with the previous order.
"""
from __future__ import annotations


def has_positions(cur) -> bool:
    cur.execute(
        """SELECT EXISTS (SELECT 1 FROM pg_attribute
             WHERE attrelid=to_regclass('wine_ingredients')
               AND attname='position' AND NOT attisdropped) AS ready"""
    )
    return bool(cur.fetchone()["ready"])


def order_by(cur, name_expression: str) -> str:
    """ORDER BY terms for wine_ingredients aliased as wi."""
    return f"wi.position NULLS LAST, {name_expression}" if has_positions(cur) else name_expression


def load(cur, wine_id: int) -> list[dict]:
    cur.execute(
        f"""SELECT wi.ingredient_id AS id, im.name
            FROM wine_ingredients wi
            JOIN ingredients_master im ON im.id=wi.ingredient_id
            WHERE wi.wine_id=%s ORDER BY {order_by(cur, "lower(im.name)")}""",
        (int(wine_id),),
    )
    return [dict(row) for row in cur.fetchall() if row.get("name")]


def lock_wine(cur, wine_id: int) -> None:
    cur.execute("SELECT id FROM qr_wines WHERE id=%s FOR UPDATE", (int(wine_id),))


def _store(cur, wine_id: int, ingredient_ids: list[int]) -> None:
    for position, ingredient_id in enumerate(ingredient_ids, 1):
        cur.execute(
            "UPDATE wine_ingredients SET position=%s WHERE wine_id=%s AND ingredient_id=%s",
            (position, int(wine_id), ingredient_id),
        )


def add(cur, wine_id: int, ingredient_id: int) -> None:
    """Append one ingredient without changing the order already shown."""
    lock_wine(cur, wine_id)
    ids = [row["id"] for row in load(cur, wine_id)]
    if ingredient_id in ids:
        return
    cur.execute(
        "INSERT INTO wine_ingredients (wine_id, ingredient_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
        (int(wine_id), int(ingredient_id)),
    )
    if has_positions(cur):
        _store(cur, wine_id, [*ids, int(ingredient_id)])


def move(cur, wine_id: int, ingredient_id: int, direction: str) -> bool:
    lock_wine(cur, wine_id)
    ids = [row["id"] for row in load(cur, wine_id)]
    if not has_positions(cur) or ingredient_id not in ids or direction not in ("up", "down"):
        return False
    old = ids.index(ingredient_id)
    new = old + (1 if direction == "down" else -1)
    if not 0 <= new < len(ids):
        return False
    ids[old], ids[new] = ids[new], ids[old]
    _store(cur, wine_id, ids)
    return True
