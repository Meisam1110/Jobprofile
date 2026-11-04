"""Configurable approval workflow.

Stages come from the 'workflow' setting (admin-editable: enable/disable a
stage, choose the minimum role that may act at it). Fixed states around them:

  Draft -> [enabled stages in order] -> Published -> Archived
"""
from __future__ import annotations

from fastapi import HTTPException

from ..security import ROLE_RANK


def all_stages(cfg: dict) -> list[str]:
    return [s["name"] for s in cfg["stages"]]


def enabled_stages(cfg: dict) -> list[str]:
    return [s["name"] for s in cfg["stages"] if s.get("enabled", True)]


def stage_role(cfg: dict, stage: str) -> str:
    for s in cfg["stages"]:
        if s["name"] == stage:
            return s.get("role", "hr")
    return "hr"


def all_states(cfg: dict) -> list[str]:
    return ["Draft", *all_stages(cfg), "Published", "Archived"]


def next_after(cfg: dict, current: str) -> str:
    names = all_stages(cfg)
    start = names.index(current) + 1 if current in names else 0
    for name in names[start:]:
        if name in enabled_stages(cfg):
            return name
    return "Published"


def first_stage(cfg: dict) -> str:
    stages = enabled_stages(cfg)
    return stages[0] if stages else "Published"


def plan(cfg: dict, status: str, action: str) -> tuple[str, str, bool]:
    """Resolve an action to (target_state, minimum_role, needs_signature).

    Raises 400 when the action is not allowed from the current state."""
    sign_publish = cfg.get("require_signature_on_publish", True)
    stages = all_stages(cfg)

    def bad():
        raise HTTPException(400, f"Action '{action}' is not allowed while the profile is '{status}'")

    if action == "submit":
        if status != "Draft":
            bad()
        target = first_stage(cfg)
        return target, "manager", target == "Published" and sign_publish
    if action == "approve":
        if status not in stages:
            bad()
        target = next_after(cfg, status)
        return target, stage_role(cfg, status), target == "Published" and sign_publish
    if action == "reject":
        if status not in stages:
            bad()
        return "Draft", stage_role(cfg, status), False
    if action == "withdraw":
        if status not in stages:
            bad()
        return "Draft", "manager", False
    if action == "archive":
        if status not in ("Draft", "Published"):
            bad()
        return "Archived", "hr", False
    if action == "restore":
        if status != "Archived":
            bad()
        return "Draft", "hr", False
    if action == "force_publish":
        if status in ("Published", "Archived"):
            bad()
        return "Published", "admin", True
    raise HTTPException(400, f"Unknown action '{action}'")


def role_allows(user_role: str, minimum: str) -> bool:
    return ROLE_RANK.get(user_role, -1) >= ROLE_RANK[minimum]
