import unittest

from .. import sync_core


def _pipe(status, tcid):
	return {"name": "T", "title": "Same title", "status": status, "tcid": tcid, "runTcid": tcid}


def _ret(rid, raw):
	return {"id": rid, "name": "Same title_1.2", "raw": raw, "status": raw.lower()}


class TitleGroupPairingTests(unittest.TestCase):
	def test_same_counts_in_title_group_produce_no_status_diff(self):
		artifact = {"tests": [_pipe("failed", "A"), _pipe("passed", "B"), _pipe("passed", "C")]}
		retina = {"tests": [_ret(1, "Passed"), _ret(2, "Passed"), _ret(3, "Failed")]}
		rows = sync_core.compare_tests(artifact, retina, False)
		self.assertEqual({r["state"] for r in rows}, {"MATCH"})
		self.assertTrue(all(r["pairing"] == "title-group" for r in rows))

	def test_count_difference_is_marked_ambiguous(self):
		artifact = {"tests": [_pipe("failed", "A"), _pipe("passed", "B")]}
		retina = {"tests": [_ret(1, "Passed"), _ret(2, "Passed")]}
		rows = sync_core.compare_tests(artifact, retina, False)
		diff = [r for r in rows if r["state"] == "STATUS_DIFF"]
		self.assertEqual(len(diff), 1)
		self.assertEqual(diff[0]["titleGroupSize"], 2)

	def test_result_with_tcid_on_main_is_not_flagged_not_on_main(self):
		tid = "2ad1b447-cd5f-4de5-a56a-1a8fbeeea5d1"
		case = {"title": "Same title", "file": "f.feature", "line": 1, "tags": [], "internalTcid": tid,
				"internalTag": tid, "runTcid": None, "ignored": False, "creationDate": None, "owner": None}
		report = {"tests": [
			{"name": "Same title", "allureStatus": "passed", "tcid": tid, "runTcid": None, "state": "MATCH"},
			{"name": "Same title", "allureStatus": "failed", "tcid": tid, "runTcid": None, "state": "MATCH"},
		]}
		sync_core.attach_codebase(report, [case], "main")
		self.assertTrue(all(r["inCodebase"] for r in report["tests"]))


if __name__ == "__main__":
	unittest.main()
