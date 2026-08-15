#!/usr/bin/env python3
"""Shared merge-preserving helper for frontend compiler scripts.

Extracted from ``compile_frontend_governance_factsources._merge_preserving`` so
every compiler that re-scaffolds project factsources can preserve human-filled
fields instead of clobbering them on re-run (audit
``doc/pomaster-maintenance-increment-defects-audit.md`` category 1).

Semantics:
- On first run (``existing`` is None) the derived document is returned as-is.
- On re-run, the existing document is the starting point (all human-filled fields
  preserved) and only these are refreshed from ``derived``:

  1. ``schema_version`` / ``document_type`` / ``blueprint_sha256`` (always).
  2. List fields named in ``list_fields``: new derived entries (by their key) are
     ADDED; existing entries are never overwritten or dropped.
  3. Fields named in ``refresh_fields`` (optional): for each entry whose key
     already exists in an existing list, the whitelisted seed-derived fields are
     BACKFILLED from the derived entry only when the existing entry LACKS them
     (e.g. dropped by an older compiler bug). A human's explicit value always
     wins; no existing field is ever overwritten or dropped.

This mirrors ``compile_frontend_governance_factsources._merge_preserving`` so a
new seed entry reaches an existing project while a human's edits always win.
"""

from __future__ import annotations

from typing import Any


def merge_preserving(
    existing: dict[str, Any] | None,
    derived: dict[str, Any],
    list_fields: dict[str, str],
    refresh_fields: dict[str, set[str]] | None = None,
) -> dict[str, Any]:
    """Merge a derived document with an existing one, preserving human decisions.

    See module docstring for the full semantics.
    """
    if not isinstance(existing, dict):
        return derived
    result: dict[str, Any] = dict(existing)
    # Always refresh the blueprint binding + envelope fields.
    result["schema_version"] = derived.get("schema_version", result.get("schema_version"))
    result["document_type"] = derived.get("document_type", result.get("document_type"))
    result["blueprint_sha256"] = derived.get("blueprint_sha256", result.get("blueprint_sha256"))
    # Merge list fields: add new derived entries, preserve existing (and, when
    # requested, refresh whitelisted seed-derived fields on existing entries).
    for field, key in list_fields.items():
        existing_list = list(existing.get(field, []) or [])
        derived_list = derived.get(field, []) or []
        existing_keys: set[Any] = set()
        for entry in existing_list:
            if isinstance(entry, dict):
                existing_keys.add(entry.get(key))
        for entry in derived_list:
            if not isinstance(entry, dict):
                continue
            entry_key = entry.get(key)
            if entry_key in existing_keys:
                if refresh_fields and field in refresh_fields:
                    for existing_entry in existing_list:
                        if isinstance(existing_entry, dict) and existing_entry.get(key) == entry_key:
                            for refresh_field in refresh_fields[field]:
                                # Backfill-if-missing: restore a seed-derived field
                                # only when the existing entry LACKS it (e.g. dropped
                                # by an older compiler bug). A human's explicit value
                                # always wins.
                                if refresh_field not in existing_entry and refresh_field in entry:
                                    existing_entry[refresh_field] = entry[refresh_field]
                continue
            existing_list.append(entry)
            existing_keys.add(entry_key)
        result[field] = existing_list
    return result
