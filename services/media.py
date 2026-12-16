"""Media claims of pages and posts.

The claim itself is owned by the ref fields (``Page.og_image``, ``Post.cover``)
and ``Page.cdn_claim`` / ``Post.cdn_claim`` (models.py): every ``save()`` and
delete re-asserts the working copy, the block trees and every retained revision
under ``cms/<kind>/<pk>``. What the field cannot see is a revision row going
away on its own: pruning one releases the refs only it held.
"""
from __future__ import annotations

from django.db import transaction
from stapel_core.django.cdn.claims import claim_key, claim_refs


def snapshot_refs(snapshot) -> set[str]:
    from ..blocks import media_refs

    snap = snapshot or {}
    refs = media_refs(snap.get("blocks") or [])
    refs.update(snap[name] for name in ("og_image", "cover") if snap.get(name))
    return refs


def release_pruned(obj, pruned_snapshots) -> None:
    """Release, after commit, the refs only the pruned revisions held.

    Call after the revision rows are deleted: ``claim_refs(obj)`` then no longer
    includes them, so the difference is exactly what became unreferenced.
    """
    lost: set[str] = set()
    for snapshot in pruned_snapshots:
        lost |= snapshot_refs(snapshot)
    kept = claim_refs(obj)
    lost -= kept
    if not lost:
        return
    service, entity_type, entity_id = claim_key(obj)

    def _publish():
        from stapel_core.django.cdn.ref_sync import sync_cdn_refs

        sync_cdn_refs(service, entity_type, entity_id, sorted(lost), sorted(kept))

    transaction.on_commit(_publish)


__all__ = ["release_pruned", "snapshot_refs"]
