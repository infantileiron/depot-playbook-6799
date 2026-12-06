import unittest

from app.domain.contracts import DEMOS, OTHER_POLICY, POLICY, RECORDS
from app.domain.engine import evaluate
from app.domain.workflow import apply


class PlaybookTests(unittest.TestCase):
    def test_demos(self):
        for query, expected in DEMOS:
            result = evaluate(query, RECORDS[::-1], POLICY, {})["items"]
            self.assertEqual(result[0]["id"] if result else None, expected)

    def test_bare_followup_abstains_without_topic(self):
        self.assertEqual(evaluate({"text": "late"}, RECORDS, POLICY, {})["metadata"]["status"], "clarify")

    def test_explicit_current_topic_overrides_history(self):
        result = evaluate({"text": "return late", "history": ["pickup"]}, RECORDS, POLICY, {})
        self.assertEqual(result["items"][0]["id"], "return-late")

    def test_chinese_followup_recovers_topic_without_spaces(self):
        result = evaluate({"text": "如果延误怎么办", "history": ["我想问取件最迟几点"]}, RECORDS, POLICY, {})
        self.assertEqual(result["items"][0]["id"], "pickup-late")

    def test_staff_retrieval_redacts_and_cites_current_version(self):
        row = evaluate({"text": "inspection intake"}, RECORDS, POLICY, {"role": "editor"})["items"][0]
        self.assertEqual(row["citation"], {"source": "GL-INTAKE", "section": "3.1", "document_version": 5})
        self.assertEqual(row["redaction_count"], 2)
        self.assertNotIn("@", row["passage"])

    def test_policy_preview_can_abstain(self):
        result = evaluate({"text": "late", "history": ["pickup"]}, RECORDS, OTHER_POLICY, {})
        self.assertEqual(result["metadata"]["status"], "abstain")

    def test_paragraph_visibility_increments_version_only_for_changed_paragraph(self):
        changed = apply("change-access", {"id": "intake-inspection", "access": "public", "expected_version": 5},
                        RECORDS, POLICY, {"role": "publisher"})["changes"][0]
        rows = [r for r in RECORDS if r["id"] != "intake-inspection"] + [changed]
        row = evaluate({"text": "inspection intake"}, rows, POLICY, {})["items"][0]
        self.assertEqual(row["citation"]["document_version"], 6)
        self.assertEqual(evaluate({"text": "hold"}, rows, POLICY, {})["items"], [])

    def test_review_race_and_editor_access(self):
        change = {"id": "intake-hold", "access": "public", "expected_version": 4}
        with self.assertRaises(ValueError):
            apply("change-access", change, RECORDS, POLICY, {"role": "publisher"})
        with self.assertRaises(ValueError):
            apply("change-access", dict(change, expected_version=5), RECORDS, POLICY, {"role": "editor"})

    def test_redacts_internal_identifier_even_if_contacts_redaction_disabled(self):
        row = evaluate({"text": "inspection hold"}, RECORDS, dict(POLICY, redact_contacts=False),
                       {"role": "publisher"})["items"][0]
        self.assertEqual(row["id"], "intake-hold")
        self.assertNotIn("INV-731-A", row["passage"])

    def test_query_cannot_impersonate_higher_role(self):
        with self.assertRaises(ValueError):
            evaluate({"text": "inspection intake", "role": "publisher"}, RECORDS, POLICY, {})
