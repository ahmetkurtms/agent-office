"""The scan in the background: progress, the runs as they finish, cancelling, and the codebase read once."""

import json
import threading
import time
import unittest

from .. import server
from ..clients import RetinaClient


class FakeAzdo:
	def __init__(self, n):
		self.builds = [{"id": i, "buildNumber": f"2026.{i}", "queueTime": f"2026-12-09T10:{i:02d}:00Z", "url": None} for i in range(1, n + 1)]

	def list_builds(self, definition_id, top):
		return self.builds[:top]


def service_with(n, analyze):
	settings = server.Settings(managed=True)
	service = server.SyncService(settings)
	service.azdo = FakeAzdo(n)
	service.analyze = analyze
	service.codebase_reads = 0

	def codebase_cases(refresh=False):
		service.codebase_reads += bool(refresh)  # a download; without refresh it comes from memory
		return []
	service.codebase_cases = codebase_cases
	return service, settings


def report(build_id):
	return {"buildId": build_id, "categories": [], "summary": {"status": "EMPTY"}}


def wait(job, state="running", timeout=5.0):
	end = time.time() + timeout
	while job.state == state and time.time() < end:
		time.sleep(.01)


class ScanJobTest(unittest.TestCase):
	def test_progress_then_runs_then_result(self):
		gate = threading.Event()

		def analyze(build_id, refresh=False, progress=server._no_progress, refresh_codebase=None):
			progress("reading the RETINA test runs (5 of 10)", .5)
			gate.wait(2)
			return report(build_id)

		service, settings = service_with(3, analyze)
		started = server.dispatch(service, settings, "POST", "/api/scan", "application/json", b'{"definitionId": 7, "top": 3}')
		self.assertEqual(started.status, 200)
		job_id = json.loads(started.body)["id"]
		time.sleep(.2)
		view = json.loads(server.dispatch(service, settings, "GET", f"/api/scan/status?job={job_id}").body)
		self.assertEqual((view["state"], view["total"], view["done"]), ("running", 3, 0))
		self.assertTrue(0 < view["fraction"] < 1)
		self.assertIn("RETINA", view["active"][0]["step"])
		gate.set()
		wait(service.job(job_id))
		view = json.loads(server.dispatch(service, settings, "GET", f"/api/scan/status?job={job_id}&from=1").body)
		self.assertEqual((view["state"], view["done"], view["fraction"]), ("done", 3, 1.0))
		self.assertEqual(len(view["runs"]), 2)  # from=1: the runs not sent yet
		self.assertEqual(set(view["result"]), {"mapping", "overall"})

	def test_cancel_stops_the_runs_not_started(self):
		def analyze(build_id, refresh=False, progress=server._no_progress, refresh_codebase=None):
			for _ in range(100):
				progress("working", .1)  # raises Cancelled once the scan is cancelled
				time.sleep(.01)
			return report(build_id)

		service, settings = service_with(9, analyze)
		job = service.start_scan(1, 9, False)
		time.sleep(.1)
		reply = server.dispatch(service, settings, "POST", "/api/scan/cancel", "application/json", json.dumps({"job": job.id}).encode())
		self.assertEqual(reply.status, 200)
		wait(job)
		self.assertEqual(job.state, "cancelled")
		self.assertLess(len(job.runs), 9)

	def test_refresh_reads_the_codebase_once(self):
		calls = []

		def analyze(build_id, refresh=False, progress=server._no_progress, refresh_codebase=None):
			calls.append(refresh_codebase)
			return report(build_id)

		service, _ = service_with(4, analyze)
		job = service.start_scan(1, 4, True)
		wait(job)
		self.assertEqual(service.codebase_reads, 1)
		self.assertEqual(calls, [False] * 4)

	def test_a_new_scan_cancels_the_running_one(self):
		def analyze(build_id, refresh=False, progress=server._no_progress, refresh_codebase=None):
			for _ in range(100):
				progress("working", .1)
				time.sleep(.01)
			return report(build_id)

		service, _ = service_with(3, analyze)
		first = service.start_scan(1, 3, False)
		second = service.start_scan(1, 3, False)
		wait(first)
		self.assertEqual(first.state, "cancelled")
		second.cancelled = True
		wait(second)

	def test_errors(self):
		service, settings = service_with(1, lambda *a, **k: report(1))
		service.azdo = None
		reply = server.dispatch(service, settings, "POST", "/api/scan", "application/json", b'{"definitionId": 1}')
		self.assertEqual(reply.status, 502)  # no PAT: said at once
		self.assertEqual(server.dispatch(service, settings, "GET", "/api/scan/status?job=nope").status, 404)
		self.assertEqual(server.dispatch(service, settings, "POST", "/api/scan", "application/json", b"{}").status, 400)


class FakeRetina(RetinaClient):
	"""Root 1 has two folders (2, 3) with 15 test runs each."""

	def __init__(self):
		super().__init__("https://r.example/cb/api/v3", "Basic x", workers=4)

	def item(self, item_id):
		return {"id": item_id, "name": f"run {item_id}"}

	def children(self, item_id):
		return {1: [2, 3], 2: list(range(100, 115)), 3: list(range(200, 215))}.get(item_id, [])


class TreeProgressTest(unittest.TestCase):
	def test_progress_and_stop(self):
		seen = []
		tree = FakeRetina().test_run_tree(1, on_progress=lambda read, known: seen.append((read, known)))
		self.assertEqual(tree["total"], 30)
		self.assertEqual(seen[-1], (30, 30))
		self.assertTrue(all(read <= known for read, known in seen))

		def stop(read, known):
			raise server.Cancelled()
		with self.assertRaises(server.Cancelled):
			FakeRetina().test_run_tree(1, on_progress=stop)


if __name__ == "__main__":
	unittest.main()
