import re

from app import gate, inventory, policies, releases
from app.domain.contracts import DEMOS
from app.errors import BusinessError, Conflict
from app.jsoncodec import digest, integer, object_value
from app.search import validate_examples


CHECKSUM = re.compile(r"[0-9a-f]{64}")


def _snapshot(db):
    snapshot = inventory.rows_at_head(db)
    return snapshot, inventory.change_number(db), inventory.snapshot_digest(snapshot)


def _example_report(actor, generation, revision, policy, snapshot, examples):
    rows, high_water, checksum = snapshot
    return validate_examples([body for _, _, body in rows], policy, actor, examples,
                             {"revision": revision, "generation": generation})


def _build_draft(db, actor, generation, revision, policy, snapshot, examples):
    rows, high_water, checksum = snapshot
    report = _example_report(actor, generation, revision, policy, snapshot, examples)
    feedback = gate.review(db, rows, policy, revision, generation)
    # The preview signature binds the draft (policy, snapshot and fixtures). The
    # feedback checkpoint is validated separately so an operator can explicitly
    # re-confirm the reviewed feedback range even after later answers arrive.
    signature = digest({"policy": policy, "revision": revision, "generation": generation,
                        "high_water": high_water, "checksum": checksum,
                        "examples": examples if examples is not None else DEMOS,
                        "checks": report["cases"]})
    return {**report, "generation": generation, "revision": revision, "high_water": high_water,
            "checksum": checksum, "preview_checksum": signature, "feedback_gate": feedback}


def preview(db, actor, payload):
    payload = object_value(payload)
    current = releases.active(db) or {"generation": 0, "revision": 0}
    revision = payload.get("revision", current["revision"])
    policy = policies.get(db, revision)
    return _build_draft(db, actor, current["generation"], revision, policy,
                        _snapshot(db), payload.get("examples"))


def _expect(body, field, actual):
    if field not in body:
        return
    expected = body[field]
    if field in {"expected_high_water", "expected_feedback_high_water"}:
        expected = integer(expected, field)
    elif not isinstance(expected, str) or not CHECKSUM.fullmatch(expected):
        raise BusinessError(f"{field} must be a lowercase SHA-256 digest")
    if actual != expected:
        raise Conflict("Draft changed after preview",
                       details={field.removeprefix("expected_"): actual})


def _feedback_markers(body):
    markers = {"expected_feedback_high_water", "expected_feedback_checksum"}
    provided = markers.intersection(body)
    if provided and provided != markers:
        raise BusinessError(
            "Provide both expected_feedback_high_water and expected_feedback_checksum together")
    return bool(provided)


def publish(db, actor, body):
    current = releases.require_generation(db, body.get("expected_generation")) or {"generation": 0}
    revision = integer(body.get("revision"), "revision", 1)
    require_match = body.get("require_match", False)
    if type(require_match) is not bool:
        raise BusinessError("require_match must be boolean")
    snapshot = _snapshot(db)
    _, high_water, checksum = snapshot
    _expect(body, "expected_high_water", high_water)
    _expect(body, "expected_checksum", checksum)
    policy = policies.get(db, revision)
    # Always exercise the application's supported query shapes. Explicit examples add checks,
    # so a passing custom case cannot promote a policy with unrelated broken query handling.
    default = _build_draft(db, actor, current["generation"], revision, policy, snapshot, None)
    examples = body.get("examples")
    report = default if examples is None else _build_draft(
        db, actor, current["generation"], revision, policy, snapshot, examples)
    _expect(body, "expected_preview_checksum", report["preview_checksum"])
    if require_match and report["matched"] != report["total"]:
        failures = [case for case in report["cases"] if not case["pass"]]
        raise Conflict("Draft failed requested release checks", details={
            "matched": report["matched"], "total": report["total"], "failures": failures,
        })
    # The blocking gate always replays every completed answer currently known,
    # regardless of which checkpoint the operator carries.
    feedback = gate.review(db, snapshot[0], policy, revision, current["generation"])
    reviewed_scope = _feedback_markers(body)
    if reviewed_scope:
        # Re-confirm the exact prefix captured at preview. This is what lets the
        # operator release the already-reviewed range while later answers remain
        # explicitly unreviewed rather than being mistaken as checked.
        reviewed_high_water = integer(body["expected_feedback_high_water"],
                                      "expected_feedback_high_water")
        scoped = gate.review(db, snapshot[0], policy, revision, current["generation"],
                             reviewed_high_water)
        _expect(body, "expected_feedback_checksum", scoped["feedback_checksum"])
    else:
        # No captured checkpoint: the release covers every completed answer known
        # now. Its reviewed boundary is therefore the latest completed row, which
        # makes the reported pending scope honestly empty for this path.
        reviewed_high_water = gate.completed_high_water(db, feedback["response_high_water"])
        scoped = feedback
    if feedback["holding_cases"]:
        raise Conflict("Completed answer dropped out of first place", details={
            "feedback_gate": feedback,
            "message": "原先办成且排首位的段落已掉出首位；撤回段落已豁免，其余须重新核对后再上线",
        })
    pending = gate.pending_feedback(db, reviewed_high_water)
    if pending["unreviewed_completed"] and not reviewed_scope:
        raise Conflict("Late completed feedback arrived after the preview", details={
            "feedback_gate": feedback, "pending": pending,
            "message": "预检后又有办成记录；请重新预检，或携带预检的反馈检查点按已核对范围放行",
        })
    result = releases.publish(db, revision, body["expected_generation"], actor.name)
    result["feedback_gate"] = {
        "scope": "explicit" if reviewed_scope else "current",
        "reviewed_feedback_high_water": reviewed_high_water,
        "reviewed_feedback_checksum": scoped["feedback_checksum"],
        "completed_cases": feedback["completed_cases"],
        "confirmed_cases": feedback["confirmed_cases"],
        "exempt_cases": feedback["exempt_cases"],
        "holding_cases": feedback["holding_cases"],
        "pending": pending,
    }
    return result
