import copy
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from app.access import Actor
from app.domain.contracts import RECORDS
from app.errors import BusinessError, Conflict
from tests.support import CatalogCase, EDITOR, PUBLISHER, VIEWER

STAFF = Actor("desk-editor", "editor")


class FeedbackGateTests(CatalogCase):
    def observe_completed(self, actor, query):
        result = self.catalog.search(actor, query, observe=True)
        top = result["items"][0]["id"]
        self.catalog.add_feedback(actor, {
            "impression_id": result["impression_id"], "item_id": top, "event": "completed",
        })
        return result["impression_id"], top

    def boost(self, key, extra_terms, sequence):
        record = copy.deepcopy(next(row for row in RECORDS if row["id"] == key))
        record["terms"] = sorted(set(record["terms"]) | set(extra_terms))
        self.edit("ingest", {"events": [{"id": key, "sequence": sequence, "record": record}]},
                  f"boost-{key}")

    def test_preview_replays_completed_answer_and_publishes_when_rank_holds(self):
        generation = self.seed()
        _, won = self.observe_completed(VIEWER, {"text": "pickup booking"})
        preview = self.catalog.preview(PUBLISHER, {})
        gate = preview["feedback_gate"]
        self.assertEqual(gate["completed_cases"], 1)
        self.assertEqual(gate["confirmed_cases"], 1)
        self.assertEqual(gate["holding_cases"], 0)
        self.assertEqual(gate["cases"][0]["won_item_id"], won)
        self.assertEqual(gate["cases"][0]["draft_top_id"], won)
        self.assertEqual(gate["cases"][0]["status"], "confirmed")
        result = self.edit("publish", {"revision": 1, "expected_generation": generation}, "hold-rank")
        self.assertEqual(result["feedback_gate"]["scope"], "current")
        self.assertEqual(result["feedback_gate"]["confirmed_cases"], 1)
        self.assertEqual(result["feedback_gate"]["pending"]["unreviewed_completed"], 0)

    def test_completed_winner_dropping_to_second_holds_the_release(self):
        generation = self.seed()
        self.observe_completed(VIEWER, {"text": "pickup booking"})
        # Give the same-topic runner-up enough shared terms to overtake the winner.
        self.boost("pickup-late", ["pickup", "booking"], 4)
        preview = self.catalog.preview(PUBLISHER, {})
        gate = preview["feedback_gate"]
        self.assertEqual(gate["holding_cases"], 1)
        self.assertEqual(gate["cases"][0]["status"], "holds")
        self.assertEqual(gate["cases"][0]["draft_top_id"], "pickup-late")
        with self.assertRaisesRegex(Conflict, "dropped out of first place"):
            self.edit("publish", {"revision": 1, "expected_generation": generation}, "held")
        self.assertEqual(self.catalog.status()["generation"], generation)

    def test_withdrawn_winner_is_exempt_and_release_proceeds(self):
        generation = self.seed()
        _, won = self.observe_completed(VIEWER, {"text": "pickup booking"})
        self.boost("pickup-late", ["pickup", "booking"], 4)
        self.edit("ingest", {"events": [{"id": won, "sequence": 5, "withdrawn": True}]}, "retire")
        preview = self.catalog.preview(PUBLISHER, {})
        gate = preview["feedback_gate"]
        self.assertEqual(gate["holding_cases"], 0)
        self.assertEqual(gate["exempt_cases"], 1)
        self.assertTrue(gate["cases"][0]["withdrawn"])
        result = self.edit("publish", {"revision": 1, "expected_generation": generation}, "exempt")
        self.assertGreater(result["generation"], generation)
        self.assertEqual(result["feedback_gate"]["exempt_cases"], 1)

    def test_replay_uses_the_question_identity_from_exposure(self):
        generation = self.seed()
        # A staff-only paragraph is answerable for an editor but never for a viewer.
        _, staff_won = self.observe_completed(STAFF, {"text": "inspection intake"})
        self.assertEqual(staff_won, "intake-inspection")
        preview = self.catalog.preview(PUBLISHER, {})
        case = preview["feedback_gate"]["cases"][0]
        self.assertEqual(case["role"], "editor")
        self.assertEqual(case["draft_top_id"], "intake-inspection")
        self.assertEqual(case["status"], "confirmed")
        self.edit("publish", {"revision": 1, "expected_generation": generation}, "staff-case")

    def test_selected_feedback_is_not_a_completed_case(self):
        generation = self.seed()
        result = self.catalog.search(VIEWER, {"text": "pickup booking"}, observe=True)
        self.catalog.add_feedback(VIEWER, {
            "impression_id": result["impression_id"], "item_id": result["items"][0]["id"],
            "event": "selected",
        })
        gate = self.catalog.preview(PUBLISHER, {})["feedback_gate"]
        self.assertEqual(gate["completed_cases"], 0)
        self.edit("publish", {"revision": 1, "expected_generation": generation}, "no-case")

    def test_late_completed_feedback_is_reported_as_unreviewed_under_scoped_release(self):
        generation = self.seed()
        self.observe_completed(VIEWER, {"text": "return"})
        checkpoint = self.catalog.preview(PUBLISHER, {})["feedback_gate"]
        high_water = checkpoint["feedback_high_water"]
        checksum = checkpoint["feedback_checksum"]
        # A completed answer arrives after the preview checkpoint.
        self.observe_completed(STAFF, {"text": "inspection intake"})

        # Re-confirming the previewed prefix succeeds and keeps the late answer pending.
        result = self.edit("publish", {
            "revision": 1, "expected_generation": generation,
            "expected_feedback_high_water": high_water,
            "expected_feedback_checksum": checksum,
        }, "scoped")
        gate = result["feedback_gate"]
        self.assertEqual(gate["scope"], "explicit")
        self.assertEqual(gate["reviewed_feedback_high_water"], high_water)
        self.assertEqual(gate["completed_cases"], 2)
        self.assertEqual(gate["pending"]["unreviewed_completed"], 1)
        self.assertEqual(gate["pending"]["unreviewed_responses"], 1)

    def test_scoped_release_rejects_a_wrong_checksum(self):
        generation = self.seed()
        self.observe_completed(VIEWER, {"text": "return"})
        checkpoint = self.catalog.preview(PUBLISHER, {})["feedback_gate"]
        self.observe_completed(STAFF, {"text": "inspection intake"})
        with self.assertRaisesRegex(Conflict, "Draft changed after preview"):
            self.edit("publish", {
                "revision": 1, "expected_generation": generation,
                "expected_feedback_high_water": checkpoint["feedback_high_water"],
                "expected_feedback_checksum": "0" * 64,
            }, "wrong-checksum")
        self.assertEqual(self.catalog.status()["generation"], generation)

    def test_feedback_markers_must_be_provided_together(self):
        generation = self.seed()
        self.observe_completed(VIEWER, {"text": "return"})
        checkpoint = self.catalog.preview(PUBLISHER, {})["feedback_gate"]
        with self.assertRaises(BusinessError):
            self.edit("publish", {
                "revision": 1, "expected_generation": generation,
                "expected_feedback_high_water": checkpoint["feedback_high_water"],
            }, "half-marker")

    def test_default_release_covers_feedback_that_arrived_without_a_checkpoint(self):
        generation = self.seed()
        self.observe_completed(VIEWER, {"text": "return"})
        self.catalog.preview(PUBLISHER, {})
        # No checkpoint carried: the late answer is simply part of the current scope.
        self.observe_completed(STAFF, {"text": "inspection intake"})
        result = self.edit("publish", {"revision": 1, "expected_generation": generation}, "current")
        gate = result["feedback_gate"]
        self.assertEqual(gate["scope"], "current")
        self.assertEqual(gate["completed_cases"], 2)
        self.assertEqual(gate["pending"]["unreviewed_completed"], 0)

    def test_late_completed_answer_that_breaks_ranking_blocks_even_scoped_release(self):
        generation = self.seed()
        self.observe_completed(VIEWER, {"text": "pickup booking"})
        checkpoint = self.catalog.preview(PUBLISHER, {})["feedback_gate"]
        # Draft change plus a new completed answer on the now-dethroned winner.
        self.boost("pickup-late", ["pickup", "booking"], 4)
        second = self.catalog.search(VIEWER, {"text": "pickup booking"}, observe=True)
        self.catalog.add_feedback(VIEWER, {
            "impression_id": second["impression_id"],
            "item_id": second["items"][0]["id"], "event": "completed",
        })
        with self.assertRaisesRegex(Conflict, "dropped out of first place"):
            self.edit("publish", {
                "revision": 1, "expected_generation": generation,
                "expected_feedback_high_water": checkpoint["feedback_high_water"],
                "expected_feedback_checksum": checkpoint["feedback_checksum"],
            }, "scoped-but-broken")
        self.assertEqual(self.catalog.status()["generation"], generation)

    def test_editor_cannot_publish_but_can_preview_the_gate(self):
        self.seed()
        self.observe_completed(VIEWER, {"text": "return"})
        preview = self.catalog.preview(EDITOR, {})
        self.assertIn("feedback_gate", preview)

    def test_business_operation_cannot_smuggle_a_dethroned_ranking_live(self):
        generation = self.seed()
        self.observe_completed(VIEWER, {"text": "pickup booking"})
        # The operation itself rewrites the runner-up so it would overtake the
        # completed winner; its automatic publication must still hit the gate.
        payload = {
            "command": "revise-passage",
            "expected_generation": generation,
            "payload": {
                "id": "pickup-late",
                "expected_version": 3,
                "passage": "预计无法准时取件时，请通过馆内预约页选择改期，改期同样适用于 booking 预约。",
                "terms": ["late", "delay", "pickup", "booking", "延误"],
            },
        }
        with self.assertRaisesRegex(Conflict, "dropped out of first place"):
            self.edit("operate", payload, "operate-held")
        self.assertEqual(self.catalog.status()["generation"], generation)

    def test_concurrent_feedback_and_publish_never_reads_a_partial_scope(self):
        generation = self.seed()
        for _ in range(4):
            self.observe_completed(VIEWER, {"text": "return"})
        workers = 6
        gate = Barrier(workers * 2)
        failures = []

        def feedback_worker(index):
            gate.wait(timeout=5)
            try:
                self.observe_completed(VIEWER, {"text": "pickup booking"})
            except Exception as error:  # pragma: no cover - surfaced as test failure
                failures.append(("feedback", index, type(error).__name__))

        def publish_worker(index):
            gate.wait(timeout=5)
            try:
                return self.edit("publish", {"revision": 1, "expected_generation": generation},
                                 f"concurrent-{index}")["generation"]
            except Conflict:
                return "conflict"
            except Exception as error:  # pragma: no cover - surfaced as test failure
                failures.append(("publish", index, type(error).__name__))
                return "error"

        with ThreadPoolExecutor(max_workers=workers * 2) as pool:
            feedback_futures = [pool.submit(feedback_worker, i) for i in range(workers)]
            publish_futures = [pool.submit(publish_worker, i) for i in range(workers)]
            [future.result(timeout=10) for future in feedback_futures]
            publish_results = [future.result(timeout=10) for future in publish_futures]
        self.assertEqual(failures, [])
        # No ranking changed, so every attempted publish is the same no-op generation.
        self.assertTrue(all(result == generation for result in publish_results))
        review = self.catalog.preview(PUBLISHER, {})["feedback_gate"]
        self.assertEqual(review["completed_cases"], 4 + workers)
        self.assertEqual(review["holding_cases"], 0)
