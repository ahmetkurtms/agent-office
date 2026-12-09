import json
import unittest

from .. import server


def make(managed: bool):
	settings = server.Settings(managed=managed)
	settings.azdo_pat, settings.retina_auth = "", None  # ignore any AZDO_PAT / RETINA_* of the machine running the tests
	return server.SyncService(settings), settings


class DispatchTest(unittest.TestCase):
	def test_standalone_takes_credentials(self):
		service, settings = make(False)
		reply = server.dispatch(service, settings, "POST", "/api/credentials", "application/json", json.dumps({"azdoPat": "pat"}).encode())
		self.assertEqual(reply.status, 200)
		self.assertTrue(json.loads(reply.body)["azdoConfigured"])
		self.assertFalse(json.loads(reply.body)["managed"])

	def test_managed_refuses_credentials(self):
		service, settings = make(True)
		reply = server.dispatch(service, settings, "POST", "/api/credentials", "application/json", b'{"azdoPat": "pat"}')
		self.assertEqual(reply.status, 403)
		self.assertEqual(settings.azdo_pat, "")
		self.assertEqual(server.dispatch(service, settings, "POST", "/api/credentials/clear", "application/json", b"{}").status, 403)

	def test_set_connections_replaces_everything(self):
		service, settings = make(True)
		service.set_connections(azdo_org="https://dev.azure.com/x/", azdo_project="P", azdo_pat="pat",
								retina_api="https://r.example/cb/api/v3/", retina_auth="Basic abc", cf_access_token="cf",
								code_repo="repo", code_branch="dev", code_path="/t")
		self.assertIsNotNone(service.azdo)
		self.assertEqual(settings.retina_web, "https://r.example/cb")
		self.assertTrue(json.loads(server.dispatch(service, settings, "GET", "/api/config").body)["retinaConfigured"])
		service.set_connections(azdo_org="https://dev.azure.com/x", azdo_project="P", azdo_pat="",
								retina_api="https://r.example/cb/api/v3", retina_auth=None, cf_access_token="",
								code_repo="repo", code_branch="dev", code_path="/t")
		self.assertIsNone(service.azdo)
		self.assertIsNone(service.retina)

	def test_routes(self):
		service, settings = make(True)
		self.assertIn(b"<title>Allure", server.dispatch(service, settings, "GET", "/").body)
		self.assertEqual(server.dispatch(service, settings, "GET", "/api/nope").status, 404)
		missing = server.dispatch(service, settings, "GET", "/api/pipelines?filter=e2e")
		self.assertEqual(missing.status, 502)  # no PAT: a readable error, not a crash
		self.assertIn("PAT", json.loads(missing.body)["error"])
		self.assertEqual(server.dispatch(service, settings, "DELETE", "/").status, 405)


if __name__ == "__main__":
	unittest.main()
