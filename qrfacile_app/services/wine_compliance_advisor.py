from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Any, Iterable, Mapping

ADVISOR_VERSION = "2026.07.1"

# Rules that talk about each field of publish_routes._publication_missing_fields; every other field is a nutrition value.
GATE_RULES = {"ingredienti": "QRF-ELABEL-ING-001", "allergeni": "QRF-ELABEL-ALL-001", "riciclabilità": "QRF-PACK-001",
              "energia kJ": "QRF-ELABEL-NUT-001", "energia kcal": "QRF-ELABEL-NUT-001"}
# The data in the order of the pages, each one counted once.
_DATA_TITLES = {"ingredients": "Ingredienti", "allergens": "Allergeni", "nutrition": "Valori nutrizionali",
                "recycle": "Riciclabilità", "wine": "Nome del vino"}

_PRIORITY_ORDER = {"BLOCKING": 0, "HIGH": 1, "MEDIUM": 2, "INFO": 3}
_DEFAULT_MINUTES = {"BLOCKING": 20, "HIGH": 15, "MEDIUM": 10, "INFO": 5}


@dataclass(frozen=True)
class AdvisorAction:
    rule_id: str
    priority: str
    title: str
    reason: str
    action: str
    field: str | None
    estimated_minutes: int
    blocking: bool
    human_review_required: bool
    knowledge_ids: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        item = asdict(self)
        item["knowledge_ids"] = list(self.knowledge_ids)
        return item


def gate_rules(missing: Iterable[str]) -> set[str]:
    return {GATE_RULES.get(field, "QRF-ELABEL-NUT-004") for field in missing}


def _data(action: AdvisorAction) -> str:
    return str(action.field or "").split(".")[0]


def _one_for_each_data(actions: list[AdvisorAction]) -> list[AdvisorAction]:
    """What stops the publication, one action for each data: eight nutrition values are one thing to fill in."""
    found: dict[str, list[AdvisorAction]] = {}
    for action in actions:
        if action.priority == "BLOCKING":
            found.setdefault(_data(action), []).append(action)
    order = list(_DATA_TITLES)
    merged = []
    for data in sorted(found, key=lambda name: order.index(name) if name in order else len(order)):
        group = found[data]
        merged.append(group[0] if len(group) == 1 else replace(
            group[0],
            rule_id=", ".join(action.rule_id for action in group),
            title=_DATA_TITLES.get(data, group[0].title),
            reason=" ".join(action.reason for action in group),
            action=" ".join(action.action for action in group),
            estimated_minutes=max(action.estimated_minutes for action in group),
            human_review_required=any(action.human_review_required for action in group),
            knowledge_ids=tuple(dict.fromkeys(value for action in group for value in action.knowledge_ids)),
        ))
    return merged + [action for action in actions if action.priority != "BLOCKING"]


def _priority(item: Mapping[str, Any]) -> str:
    status = str(item.get("status") or "").upper()
    blocking = bool(item.get("blocking"))
    if status == "ERROR" and blocking:
        return "BLOCKING"
    if status == "ERROR":
        return "HIGH"
    if status == "WARNING":
        return "MEDIUM"
    return "INFO"


def _estimated_minutes(item: Mapping[str, Any], priority: str) -> int:
    evidence = item.get("evidence") or {}
    affected = 1
    if isinstance(evidence, Mapping):
        for key in ("invalid_fields", "missing_fields", "components"):
            value = evidence.get(key)
            if isinstance(value, list) and value:
                affected = max(affected, len(value))
    return min(120, _DEFAULT_MINUTES[priority] + max(0, affected - 1) * 5)


def build_compliance_advice(report: Mapping[str, Any]) -> dict[str, Any]:
    """``publication_missing`` in the report are the fields missed by the publication gate.

    Without it (gate not readable, copies archived before) the plan only knows the results of the engine.
    """
    missing = report.get("publication_missing")
    refused = gate_rules(missing or [])
    actions: list[AdvisorAction] = []
    for item in report.get("results") or []:
        status = str(item.get("status") or "").upper()
        if status == "PASS":
            continue
        stops = item.get("rule_id") in refused
        priority = "BLOCKING" if stops else _priority(item)
        actions.append(AdvisorAction(
            rule_id=str(item.get("rule_id") or ""),
            priority=priority,
            title=str(item.get("title") or item.get("rule_id") or "Controllo"),
            reason=str(item.get("explanation") or ""),
            action=str(item.get("remediation") or "Verificare il dato e documentare la revisione umana."),
            field=str(item.get("field")) if item.get("field") else None,
            estimated_minutes=_estimated_minutes(item, priority),
            blocking=stops or bool(item.get("blocking")),
            human_review_required=bool(item.get("human_review_required")),
            knowledge_ids=tuple(str(value) for value in (item.get("knowledge_ids") or [])),
        ))

    actions.sort(key=lambda action: (_PRIORITY_ORDER[action.priority], action.rule_id))
    if missing is not None:
        actions = _one_for_each_data(actions)
    priority_counts = {name: 0 for name in _PRIORITY_ORDER}
    for action in actions:
        priority_counts[action.priority] += 1

    total_checks = sum(int(value or 0) for value in (report.get("counts") or {}).values())
    passed_checks = int((report.get("counts") or {}).get("PASS") or 0)
    completion = 100 if total_checks == 0 else round((passed_checks / total_checks) * 100)

    return {
        "advisor_version": ADVISOR_VERSION,
        "engine_version": report.get("engine_version"),
        "catalog_version": report.get("catalog_version"),
        "knowledge_version": report.get("knowledge_version"),
        "publishable": bool(report.get("publishable")) and not missing,
        "score": int(report.get("score") or 0),
        "completion_percent": completion,
        "total_actions": len(actions),
        "estimated_total_minutes": sum(action.estimated_minutes for action in actions),
        "priority_counts": priority_counts,
        "next_action": actions[0].to_dict() if actions else None,
        "actions": [action.to_dict() for action in actions],
    }
