"""Three-way merge for concurrent profile edits.

Two people open the same profile at version N. The first saves (N+1). When the
second saves, we compare three states:

  base   the version the second person started from (version N)
  theirs the profile as it is now (N+1, includes the first person's changes)
  mine   the second person's intended result (base + their edits)

Anything only one side changed is kept; fields both sides changed to the same
value are fine; fields both changed to *different* values are reported as
conflicts and the person chooses. Dicts are merged key by key; lists of items
are merged by added / removed items.
"""
from __future__ import annotations

import json
from typing import Any

_MISSING = object()


def _key(item: Any) -> str:
    """Identity of a list item. ``sort_order`` is ignored: it only mirrors the position in the list."""
    if isinstance(item, dict) and "sort_order" in item:
        item = {k: v for k, v in item.items() if k != "sort_order"}
    return json.dumps(item, sort_keys=True, default=str, ensure_ascii=False)


def _renumber(items: list) -> list:
    return [{**x, "sort_order": i} if isinstance(x, dict) and "sort_order" in x else x for i, x in enumerate(items)]


def _merge_lists(base: list, cur: list, mine: list, path: str) -> tuple[list, list[dict]]:
    base_k, cur_k, mine_k = {_key(x) for x in base}, {_key(x) for x in cur}, {_key(x) for x in mine}
    removed_me = base_k - mine_k
    added_me = [x for x in mine if _key(x) not in base_k]
    removed_them = base_k - cur_k
    added_them = [x for x in cur if _key(x) not in base_k]
    if not removed_me and not added_me:  # I only re-ordered: keep their list as it is
        return cur, []
    # both sides replaced the same original item with different new ones -> an edit of the same item
    if (removed_me & removed_them) and added_me and added_them and {_key(x) for x in added_me} != {_key(x) for x in added_them}:
        return cur, [{"path": path, "base": base, "theirs": cur, "mine": mine}]
    merged = [x for x in cur if _key(x) not in removed_me]
    merged += [x for x in added_me if _key(x) not in cur_k]
    return _renumber(merged), []


def merge3(base: Any, cur: Any, mine: Any, path: str = "") -> tuple[Any, list[dict]]:
    """Return (merged value, conflicts). Conflict values default to *theirs* (the saved state)."""
    if mine == base:
        return cur, []
    if cur == base or cur == mine:
        return mine, []
    if isinstance(cur, dict) and isinstance(mine, dict):
        b = base if isinstance(base, dict) else {}
        out: dict = {}
        conflicts: list[dict] = []
        for k in list(dict.fromkeys([*cur.keys(), *mine.keys(), *b.keys()])):
            sub_path = f"{path}.{k}" if path else str(k)
            value, sub = merge3(b.get(k, _MISSING), cur.get(k, _MISSING), mine.get(k, _MISSING), sub_path)
            conflicts += sub
            if value is not _MISSING:
                out[k] = value
        return out, conflicts
    if isinstance(cur, list) and isinstance(mine, list) and isinstance(base, list):
        return _merge_lists(base, cur, mine, path)
    return cur, [{"path": path, "base": None if base is _MISSING else base,
                  "theirs": None if cur is _MISSING else cur, "mine": None if mine is _MISSING else mine}]


def changed_paths(base: dict, cur: dict) -> list[str]:
    """Top-level fields that differ between two states (used to tell the user what was merged)."""
    return [k for k in cur if cur.get(k) != base.get(k)]
