import io
import json
import unittest
import zipfile

from .. import sync_core


def make_zip(results, prefix="Allure_Tasks/"):
	buffer = io.BytesIO()
	with zipfile.ZipFile(buffer, "w") as archive:
		for index, result in enumerate(results):
			archive.writestr(f"{prefix}{index}-result.json", json.dumps(result))
		archive.writestr(f"{prefix}abc-container.json", "{}")
	return buffer.getvalue()


def result(name, status="passed", stop=1, **extra):
	return {"uuid": f"{name}-{stop}", "fullName": name, "status": status, "stop": stop, **extra}


class SummarizeZipTests(unittest.TestCase):
	def test_counts_unique_tests_and_statuses(self):
		data = make_zip([result("a"), result("b", "failed"), result("c", "broken"), result("d", "skipped")])
		summary = sync_core.summarize_allure_zip(data)
		self.assertEqual(summary["resultFiles"], 4)
		self.assertEqual(summary["unique"], 4)
		self.assertEqual(summary["byStatus"], {"passed": 1, "failed": 1, "broken": 1, "skipped": 1})

	def test_duplicates_collapse_to_latest_attempt(self):
		data = make_zip([result("a", "failed", stop=1), result("a", "passed", stop=2)])
		summary = sync_core.summarize_allure_zip(data)
		self.assertEqual(summary["unique"], 1)
		self.assertEqual(summary["duplicates"], 1)
		self.assertEqual(summary["byStatus"], {"passed": 1})

	def test_parameters_distinguish_tests(self):
		params = lambda v: [{"name": "p", "value": v}]
		data = make_zip([result("a", parameters=params("1")), result("a", parameters=params("2"))])
		self.assertEqual(sync_core.summarize_allure_zip(data)["unique"], 2)

	def test_unparseable_files_are_reported(self):
		buffer = io.BytesIO()
		with zipfile.ZipFile(buffer, "w") as archive:
			archive.writestr("x-result.json", "not json")
		summary = sync_core.summarize_allure_zip(buffer.getvalue())
		self.assertEqual(summary["unparseable"], 1)
		self.assertEqual(summary["unique"], 0)


class LogParsingTests(unittest.TestCase):
	def test_parse_timeline_maps_categories(self):
		records = [
			{"type": "Task", "name": "Upload Tasks to RETINA API", "result": "succeeded", "log": {"id": 10}},
			{"type": "Task", "name": "Formal Cleanup Tasks", "result": "skipped", "log": None},
			{"type": "Task", "name": "Upload Device_PX12 to RETINA API", "result": "failed", "log": {"id": 11}},
			{"type": "Job", "name": "Upload Tasks to RETINA API"},
		]
		parsed = sync_core.parse_timeline(records)
		self.assertEqual(set(parsed), {"Tasks", "Device_PX12"})
		self.assertEqual(parsed["Tasks"]["upload"], {"result": "succeeded", "logId": 10})
		self.assertEqual(parsed["Tasks"]["cleanup"]["result"], "skipped")

	def test_parse_upload_log(self):
		text = (
			'2025-01-01T00:00:00Z   --formality "Formal" \\\n'
			"2025-01-01T00:00:01Z Status: 200\n"
			'2025-01-01T00:00:01Z   "rootTestRunItemId": 1234567,\n'
		)
		self.assertEqual(sync_core.parse_upload_log(text), {"rootTestRunItemId": 1234567, "httpStatus": 200, "formality": "Formal"})

	def test_parse_cleanup_log(self):
		summary = {"kept": 5, "total_results": 8, "removed_by_status": {"failed": 2, "broken": 1}}
		parsed = sync_core.parse_cleanup_log("2025-01-01T00:00:00Z " + json.dumps(summary, sort_keys=True))
		self.assertEqual(parsed, {"kept": 5, "total": 8, "removedByStatus": {"failed": 2, "broken": 1}})

	def test_formal_detected_from_cleanup_step(self):
		self.assertTrue(sync_core.is_formal({"cleanup": {"result": "succeeded"}}, None))
		self.assertFalse(sync_core.is_formal({"cleanup": {"result": "skipped"}}, {"formality": "Regular"}))
		self.assertTrue(sync_core.is_formal({}, {"formality": "Formal"}))


class CategoryReportTests(unittest.TestCase):
	def setUp(self):
		self.artifact = sync_core.summarize_allure_zip(make_zip([result("a"), result("b"), result("c", "failed")]))
		self.uploaded = {"upload": {"result": "succeeded", "logId": 1}}
		self.upload_log = {"rootTestRunItemId": 99}

	def retina(self, passed, failed=0):
		tests = [{"name": n, "status": "passed"} for n in "ab"[:passed]] + [{"name": "c", "status": "failed"}] * failed
		by_status = {k: v for k, v in {"passed": passed, "failed": failed}.items() if v}
		return {"name": "root", "total": passed + failed, "byStatus": by_status, "tests": tests}

	def test_regular_run_expects_all_tests(self):
		report = sync_core.build_category_report("Tasks", self.uploaded, False, self.artifact, self.upload_log, None, self.retina(2, 1))
		self.assertEqual(report["pipeline"]["expected"], 3)
		self.assertEqual(report["verdict"], sync_core.VERDICT_MATCH)
		self.assertEqual(report["delta"], 0)

	def test_formal_run_expects_only_passed(self):
		cleanup = {"kept": 2, "total": 3, "removedByStatus": {"failed": 1}}
		report = sync_core.build_category_report("Tasks", self.uploaded, True, self.artifact, self.upload_log, cleanup, self.retina(2))
		self.assertEqual(report["pipeline"]["expected"], 2)
		self.assertEqual(report["verdict"], sync_core.VERDICT_MATCH)

	def test_missing_tests_are_a_mismatch(self):
		report = sync_core.build_category_report("Tasks", self.uploaded, False, self.artifact, self.upload_log, None, self.retina(1, 1))
		self.assertEqual(report["verdict"], sync_core.VERDICT_MISMATCH)
		self.assertEqual(report["delta"], -1)
		self.assertEqual(report["missingInRetina"], ["b [passed]"])

	def test_status_difference_with_same_total_is_a_mismatch(self):
		retina = {"name": "root", "total": 3, "byStatus": {"passed": 3}, "tests": []}
		report = sync_core.build_category_report("Tasks", self.uploaded, False, self.artifact, self.upload_log, None, retina)
		self.assertEqual(report["verdict"], sync_core.VERDICT_MISMATCH)

	def test_unreadable_retina_status_compares_totals_only(self):
		retina = {"name": "root", "total": 3, "byStatus": {"unknown": 3}, "tests": []}
		report = sync_core.build_category_report("Tasks", self.uploaded, False, self.artifact, self.upload_log, None, retina)
		self.assertEqual(report["verdict"], sync_core.VERDICT_MATCH)

	def test_upload_states(self):
		cases = [
			({"upload": {"result": "skipped"}}, self.artifact, None, sync_core.VERDICT_NOT_UPLOADED),
			({"upload": {"result": "skipped"}}, None, None, sync_core.VERDICT_NO_ARTIFACT),
			({"upload": {"result": "failed"}}, self.artifact, None, sync_core.VERDICT_UPLOAD_FAILED),
			(self.uploaded, self.artifact, {}, sync_core.VERDICT_NO_ROOT_ID),
			(self.uploaded, self.artifact, self.upload_log, sync_core.VERDICT_RETINA_ERROR),
		]
		for records, artifact, upload, expected in cases:
			with self.subTest(expected=expected):
				report = sync_core.build_category_report("Tasks", records, False, artifact, upload, None, None)
				self.assertEqual(report["verdict"], expected)

	def test_formal_without_passed_is_intentional_skip(self):
		records = {"upload": {"result": "skipped"}, "cleanup": {"result": "succeeded"}}
		report = sync_core.build_category_report("Tasks", records, True, self.artifact, None, {"kept": 0}, None)
		self.assertEqual(report["verdict"], sync_core.VERDICT_SKIPPED_NO_PASSED)

	def test_run_summary(self):
		match = sync_core.build_category_report("A", self.uploaded, False, self.artifact, self.upload_log, None, self.retina(2, 1))
		missing = sync_core.build_category_report("B", {"upload": {"result": "skipped"}}, False, self.artifact, None, None, None)
		summary = sync_core.summarize_run([match, missing])
		self.assertEqual(summary["status"], "ISSUES")
		self.assertEqual(summary["expectedTotal"], 3)
		self.assertEqual(summary["retinaTotal"], 3)


if __name__ == "__main__":
	unittest.main()
