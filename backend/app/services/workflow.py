"""Configurable approval workflow.

Stages come from the 'workflow' setting (admin-editable: enable/disable a
stage, choose the minimum role that may act at it). Fixed states around them:

  Draft -> [enabled stages in order] -> Published -> Archived

The step that moves a profile to Published is the *final approval*. It is reserved
for one role (setting ``final_approval_role``, default ``oa`` = OA specialist) and,
with ``final_approval_strict`` (default on), only users with exactly that role may
give it - an administrator or HR user cannot publish on their behalf.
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
    return ["Draft", *all_stages(cfg), "In Approval", "Published", "Archived"]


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


FINAL_ROLES = ("hr", "oa", "admin")


def final_role(cfg: dict) -> str:
    role = cfg.get("final_approval_role", "oa")
    return role if role in FINAL_ROLES else "oa"


def may_act(cfg: dict, user_role: str, role: str, final: bool) -> bool:
    """Can a user with ``user_role`` perform an action that needs ``role``?
    Final approvals are exact-role when ``final_approval_strict`` is on."""
    if final and cfg.get("final_approval_strict", True):
        return user_role == role
    return ROLE_RANK.get(user_role, -1) >= ROLE_RANK[role]


def is_final_stage(cfg: dict, stage: str) -> bool:
    """True when approving at ``stage`` publishes the profile."""
    return stage in all_stages(cfg) and next_after(cfg, stage) == "Published"


def stage_actor_role(cfg: dict, stage: str) -> tuple[str, bool]:
    """(role needed to act at ``stage``, whether that is the final approval)."""
    if is_final_stage(cfg, stage):
        return final_role(cfg), True
    return stage_role(cfg, stage), False


def plan(cfg: dict, status: str, action: str) -> tuple[str, str, bool, bool]:
    """Resolve an action to (target_state, role, needs_signature, is_final_approval).

    Raises 400 when the action is not allowed from the current state."""
    sign_publish = cfg.get("require_signature_on_publish", True)
    stages = all_stages(cfg)

    def bad():
        raise HTTPException(400, f"Action '{action}' is not allowed while the profile is '{status}'")

    if action == "submit":
        if status != "Draft":
            bad()
        target = first_stage(cfg)
        if target == "Published":  # no review stages enabled: submitting is the final approval
            return target, final_role(cfg), sign_publish, True
        return target, "manager", False, False
    if action == "approve":
        if status not in stages:
            bad()
        target = next_after(cfg, status)
        if target == "Published":
            return target, final_role(cfg), sign_publish, True
        return target, stage_role(cfg, status), False, False
    if action == "reject":
        if status not in stages:
            bad()
        role, final = stage_actor_role(cfg, status)
        return "Draft", role, False, final
    if action == "withdraw":
        if status not in stages:
            bad()
        return "Draft", "manager", False, False
    if action == "archive":
        if status not in ("Draft", "Published"):
            bad()
        return "Archived", "hr", False, False
    if action == "restore":
        if status != "Archived":
            bad()
        return "Draft", "hr", False, False
    if action == "force_publish":
        if status in ("Published", "Archived"):
            bad()
        return "Published", final_role(cfg), True, True
    raise HTTPException(400, f"Unknown action '{action}'")


def role_allows(user_role: str, minimum: str) -> bool:
    return ROLE_RANK.get(user_role, -1) >= ROLE_RANK[minimum]
