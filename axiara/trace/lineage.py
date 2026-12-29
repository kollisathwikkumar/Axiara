"""Axiara Trace lineage DAG and downstream dependency invalidation.

When a snapshot, artifact, or contract changes or is invalidated, every downstream
claim and evidence record is marked `is_stale = True` so stale proofs are never silently reused.
"""

from __future__ import annotations

import logging
from collections import deque
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from axiara.db.models import Claim, Evidence, LineageEdge

logger = logging.getLogger("axiara.trace.lineage")


def add_lineage_edge(
    db: Session,
    *,
    tenant_id: UUID,
    parent_id: UUID,
    parent_kind: str,
    child_id: UUID,
    child_kind: str,
    relation: str,
) -> LineageEdge:
    existing = db.execute(
        select(LineageEdge).where(
            LineageEdge.tenant_id == tenant_id,
            LineageEdge.parent_id == parent_id,
            LineageEdge.child_id == child_id,
            LineageEdge.relation == relation,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    edge = LineageEdge(
        tenant_id=tenant_id,
        parent_id=parent_id,
        parent_kind=parent_kind,
        child_id=child_id,
        child_kind=child_kind,
        relation=relation,
    )
    db.add(edge)
    db.flush()
    return edge


def get_downstream_lineage(
    db: Session,
    *,
    tenant_id: UUID,
    root_id: UUID,
    max_depth: int = 32,
) -> tuple[list[LineageEdge], bool]:
    visited: set[UUID] = {root_id}
    queue: deque[tuple[UUID, int]] = deque([(root_id, 0)])
    edges_out: list[LineageEdge] = []
    truncated = False
    while queue:
        current, depth = queue.popleft()
        if depth >= max_depth:
            truncated = True
            logger.warning("Lineage traversal truncated at max_depth=%d root_id=%s", max_depth, root_id)
            continue
        children = db.execute(
            select(LineageEdge).where(
                LineageEdge.tenant_id == tenant_id,
                LineageEdge.parent_id == current,
            )
        ).scalars().all()
        for edge in children:
            edges_out.append(edge)
            if edge.child_id not in visited:
                visited.add(edge.child_id)
                queue.append((edge.child_id, depth + 1))
    return edges_out, truncated


def invalidate_downstream(
    db: Session,
    *,
    tenant_id: UUID,
    root_id: UUID,
) -> dict[str, int]:
    """Mark all downstream claims and evidence records stale."""
    edges, truncated = get_downstream_lineage(db, tenant_id=tenant_id, root_id=root_id)
    claim_ids = [e.child_id for e in edges if e.child_kind == "claim"]
    evidence_ids = [e.child_id for e in edges if e.child_kind == "evidence"]

    claims_updated = 0
    evidence_updated = 0
    if claim_ids:
        res = db.execute(
            update(Claim)
            .where(Claim.tenant_id == tenant_id, Claim.id.in_(claim_ids))
            .values(is_stale=True)
        )
        claims_updated = int(getattr(res, "rowcount", 0) or 0)
    if evidence_ids:
        res = db.execute(
            update(Evidence)
            .where(Evidence.tenant_id == tenant_id, Evidence.id.in_(evidence_ids))
            .values(is_stale=True)
        )
        evidence_updated = int(getattr(res, "rowcount", 0) or 0)
    db.flush()
    return {
        "claims_invalidated": claims_updated,
        "evidence_invalidated": evidence_updated,
        "truncated": int(truncated),
    }
