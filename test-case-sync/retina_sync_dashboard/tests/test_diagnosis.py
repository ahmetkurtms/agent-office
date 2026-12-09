import unittest

from .. import sync_core

FEATURE = """@Map
Feature: Map

  @InternalTcId:TODO
  Scenario Outline: Masking icon opens side view
	Given x
	Examples:
	  | TcId                                 |
	  | 1E4B7D2A-6C9F-4A31-B8E5-0D2C7F9A3B61 |

  @InternalTcId:TODO
  Scenario Outline: Multiple masking opens side view
	Given x
	Examples:
	  | TcId                                 |
	  | 1E4B7D2A-6C9F-4A31-B8E5-0D2C7F9A3B61 |

  @InternalTcId:<TcId>
  Scenario Outline: Never ran
	Given x
	Examples:
	  | TcId                                 |
	  | 7C3E1A52-4B9D-4F1A-8E26-3A5D7B9C1E40 |
"""


def _row(name, run, label, state="MISSING"):
	return {"name": name, "allureStatus": "passed", "retinaStatus": None, "retinaId": None, "runTcid": run, "tcid": label, "state": state}


class DiagnosisTests(unittest.TestCase):
	def setUp(self):
		cases = sync_core.parse_feature(FEATURE, "Map.feature")
		self.report = {"tests": [
			_row("Masking icon opens side view_1.2", "1E4B7D2A-6C9F-4A31-B8E5-0D2C7F9A3B61", "TODO"),
			_row("Multiple masking opens side view_1.2", "1E4B7D2A-6C9F-4A31-B8E5-0D2C7F9A3B61", "TODO"),
		]}
		sync_core.attach_codebase(self.report, cases, "repo@main")
		self.rows = {r["name"]: r for r in self.report["tests"]}

	def codes(self, name):
		return {f["code"] for f in self.rows[name]["findings"]}

	def test_missing_row_reports_duplicate_tcid_and_placeholder_label(self):
		codes = self.codes("Masking icon opens side view_1.2")
		self.assertIn("DUPLICATE_TCID_CODEBASE", codes)
		self.assertIn("DUPLICATE_TCID_PIPELINE", codes)
		self.assertIn("CB_INVALID_GUID", codes)
		self.assertIn("PIPE_INVALID_LABEL", codes)

	def test_row_carries_identity_from_each_source(self):
		row = self.rows["Masking icon opens side view_1.2"]
		self.assertEqual(row["codebase"]["internalTag"], "TODO")
		self.assertEqual(row["codebase"]["runTcid"], "1E4B7D2A-6C9F-4A31-B8E5-0D2C7F9A3B61")
		self.assertTrue(row["codebase"]["file"].startswith("Map.feature:"))

	def test_not_in_pipeline_without_matching_id_is_not_executed(self):
		self.assertEqual(self.codes("Never ran"), {"NOT_EXECUTED"})


if __name__ == "__main__":
	unittest.main()
