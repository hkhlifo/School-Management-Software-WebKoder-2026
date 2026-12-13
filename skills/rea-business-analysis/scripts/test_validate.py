import copy
import json
import unittest
from pathlib import Path
from validate import validate


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((Path(__file__).resolve().parents[1] / "examples/sample-run.json").read_text(encoding="utf-8"))

    def test_valid(self):
        self.assertEqual(validate(self.data), [])

    def test_missing_evidence(self):
        self.data["claims"][0]["evidence_ids"] = []
        self.assertTrue(validate(self.data))

    def test_dangling_reference(self):
        self.data["claims"][0]["evidence_ids"] = ["E-999"]
        self.assertTrue(validate(self.data))

    def test_inference_without_reasoning(self):
        self.data["claims"][0]["status"] = "INFERRED"
        self.assertTrue(validate(self.data))

    def test_unknown_without_question(self):
        self.data["unknowns"] = []
        self.assertTrue(validate(self.data))

    def test_duplicate(self):
        self.data["claims"].append(copy.deepcopy(self.data["claims"][0]))
        self.assertTrue(validate(self.data))

    def test_missing_scope(self):
        self.data["scope"]["authorization"] = ""
        self.assertTrue(validate(self.data))

    def test_malformed(self):
        self.data["claims"][0]["module_id"] = []
        self.assertTrue(validate(self.data))

    def test_checkpoint_reference(self):
        self.data["checkpoint"]["next_module"] = "M-999"
        self.assertTrue(validate(self.data))


if __name__ == "__main__":
    unittest.main()
