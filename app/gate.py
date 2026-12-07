"""Release gate driven by real, completed question-and-answer feedback.

A case is an impression whose answer actually completed the task (a ``completed``
feedback event) together with the question and role that produced it. Before a
new ranking goes live, each case is replayed against the draft with the same
question and the same role. If the paragraph that was ranked first at the time
of the successful answer no longer ranks first, the release is held back unless
that paragraph has since been withdrawn, in which case the old answer cannot be
re-published anyway and the case is exempt.

The reviewed scope is a fixed prefix of feedback rows, identified by a high-water
mark (the maximum feedback row id in the prefix) and a checksum over that prefix.
A preview captures the prefix known at the time; a publish may re-confirm that
same prefix while later answers are reported separately as unreviewed, instead
of being silently treated as checked.
"""

from app.domain.engine import evaluate
from app.errors import BusinessError
from app.jsoncodec import digest, load

COMPLETED = "completed"


def current_high_water(db):
    """Position of the feedback log; advances on every response row."""
    return db.execute("SELECT COALESCE(MAX(rowid), 0) FROM responses").fetchone()[0]


def completed_high_water(db, limit):
    """Latest completed feedback row id not beyond ``limit``."""
    return db.execute(
        "SELECT COALESCE(MAX(rowid), 0) FROM responses WHERE event = ? AND rowid <= ?",
        (COMPLETED, limit),
    ).fetchone()[0]


def _completed_rows(db, high_water):
    # One row per (impression, item) carrying a completed event; duplicate
    # feedback events are already collapsed by the responses primary key.
    return db.execute(
        "SELECT impressions.id AS impression, responses.item AS item, "
        "impressions.query AS query, impressions.role AS role, responses.rowid AS row_id "
        "FROM responses JOIN impressions ON impressions.id = responses.impression "
        "WHERE responses.event = ? AND responses.rowid <= ? ORDER BY responses.rowid",
        (COMPLETED, high_water),
    ).fetchall()


def _replay(rows, policy, query, role, revision, generation):
    # Mirror search.context_for: the question's identity is its role; minute is
    # the only query field that leaks into the ranking context.
    context = {"actor": "release-gate", "role": role,
               "revision": revision, "generation": generation}
    if "minute" in query:
        context["minute"] = query["minute"]
    result = evaluate(query, [body for _, _, body in rows], policy, context)
    items = result.get("items")
    return items[0]["id"] if items else None


def review(db, rows, policy, revision, generation, high_water=None):
    """Replay completed answers inside a fixed feedback prefix against the draft."""
    response_high_water = current_high_water(db)
    if high_water is None:
        high_water = response_high_water
    head_ids = {key for key, _, _ in rows}
    cases = []
    skipped_legacy = 0
    for row in _completed_rows(db, high_water):
        if row["query"] is None:
            # Feedback recorded before provenance was retained cannot be replayed.
            skipped_legacy += 1
            continue
        try:
            query = load(row["query"])
        except BusinessError:
            skipped_legacy += 1
            continue
        if not isinstance(query, dict):
            skipped_legacy += 1
            continue
        role = row["role"] or "viewer"
        try:
            actual = _replay(rows, policy, query, role, revision, generation)
        except (ValueError, TypeError, KeyError, OverflowError) as error:
            raise BusinessError(f"Stored completed question no longer evaluates: {str(error)[:200]}") from error
        won = row["item"]
        withdrawn = won not in head_ids
        cases.append({
            "impression_id": row["impression"],
            "question": query,
            "role": role,
            "won_item_id": won,
            "draft_top_id": actual,
            "withdrawn": withdrawn,
            "status": "exempt" if withdrawn else ("holds" if actual != won else "confirmed"),
        })
    holding = [case for case in cases if case["status"] == "holds"]
    # Checksum over the reviewed prefix only, so a captured checkpoint stays
    # stable while later answers accumulate beyond the high-water mark. The
    # role is part of the identity: the same question ranks differently per role.
    scope_checksum = digest(
        [[case["impression_id"], case["won_item_id"], case["role"]] for case in cases])
    return {
        "feedback_high_water": high_water,
        "response_high_water": response_high_water,
        "feedback_checksum": scope_checksum,
        "completed_cases": len(cases),
        "confirmed_cases": sum(case["status"] == "confirmed" for case in cases),
        "exempt_cases": sum(case["status"] == "exempt" for case in cases),
        "holding_cases": len(holding),
        "skipped_legacy_cases": skipped_legacy,
        "cases": cases,
    }


def pending_feedback(db, reviewed_high_water):
    """Feedback that arrived after the reviewed checkpoint.

    Only completed answers can move the gate, but every late response row is
    counted so the operator sees what has not been re-checked yet.
    """
    response_head = current_high_water(db)
    late = db.execute(
        "SELECT COUNT(*), COALESCE(SUM(CASE WHEN event = ? THEN 1 ELSE 0 END), 0) "
        "FROM responses WHERE rowid > ?",
        (COMPLETED, reviewed_high_water),
    ).fetchone()
    return {"response_high_water": response_head,
            "unreviewed_responses": late[0],
            "unreviewed_completed": late[1]}
