import unittest

from .. import sync_core

FEATURE = """@KPI
Feature: F

@InternalTcId:48767EEF-BDC3-4ADA-9CEE-79B00987BC24
Scenario: Plain_1.2
  When x

@InternalTcId:<TcId>
Scenario Outline: Outline_1.2
  When <A>

Examples:
  | TcId                                 | A |
  | 94DD3294-5997-4763-8A8D-0125121A9F2E | 1 |
  | 7F1F4881-F996-4813-B84F-D9C579E596C1 | 2 |

@Ignore
Scenario: Skipped_1.2
  When y

#Scenario: Commented
"""


class CodebaseTests(unittest.TestCase):
    def test_parse_feature_expands_examples(self):
        cases = sync_core.parse_feature(FEATURE, "f.feature")
        self.assertEqual(len(cases), 4)
        self.assertEqual(cases[1]["runTcid"], "94DD3294-5997-4763-8A8D-0125121A9F2E")
        self.assertEqual(cases[1]["internalTcid"], "94DD3294-5997-4763-8A8D-0125121A9F2E")
        self.assertTrue(cases[3]["ignored"])
        self.assertEqual(len(sync_core.codebase_cases_for(cases, "KPI")), 4)

    def test_attach_codebase_matches_by_tcid(self):
        cases = sync_core.parse_feature(FEATURE, "f.feature")
        report = {"tests": [
            {"name": "Outline_1.2", "allureStatus": "passed", "runTcid": "7f1f4881-f996-4813-b84f-d9c579e596c1", "tcid": None, "state": "MISSING"},
            {"name": "Gone_1.2", "allureStatus": "passed", "runTcid": None, "tcid": None, "state": "MATCH"},
        ]}
        sync_core.attach_codebase(report, cases, "repo@main")
        self.assertTrue(report["tests"][0]["inCodebase"])
        self.assertEqual(report["tests"][0]["codebaseTcid"], "7F1F4881-F996-4813-B84F-D9C579E596C1")
        self.assertFalse(report["tests"][1]["inCodebase"])
        c = report["codebase"]
        self.assertEqual((c["total"], c["ignored"], c["notInPipeline"], c["notInCodebase"]), (3, 1, 2, 1))


if __name__ == "__main__":
    unittest.main()
