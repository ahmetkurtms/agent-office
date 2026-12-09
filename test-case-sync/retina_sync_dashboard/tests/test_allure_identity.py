import importlib.util
import unittest
from pathlib import Path

from ..allure_identity import logical_key

PIPELINE_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "merge_allure_results.py"

SAMPLES = [
	{"fullName": "Feature: Scenario", "parameters": [{"name": "TcId", "value": "A"}, {"name": "x", "value": 1, "excluded": True}]},
	{"fullName": "F: S", "parameters": [{"name": "b", "value": {"k": [1, 2]}}, {"name": "a", "value": None}]},
	{"historyId": "abc123"},
	{"fullName": "", "historyId": "h", "parameters": []},
]


@unittest.skipUnless(PIPELINE_SCRIPT.exists(), "pipeline script not present (dashboard used outside the repo)")
class LogicalKeyParityTests(unittest.TestCase):
	def test_matches_pipeline_merge_script(self):
		spec = importlib.util.spec_from_file_location("merge_allure_results", PIPELINE_SCRIPT)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
		for sample in SAMPLES:
			self.assertEqual(logical_key(sample), module.logical_key(sample))
		with self.assertRaises(ValueError):
			logical_key({"name": "only a title"})
		with self.assertRaises(ValueError):
			module.logical_key({"name": "only a title"})


if __name__ == "__main__":
	unittest.main()
