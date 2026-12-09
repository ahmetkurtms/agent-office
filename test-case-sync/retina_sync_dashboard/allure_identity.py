"""Allure result identity.

Copy of ``logical_key`` from devops/scripts/merge_allure_results.py so the
dashboard is self-contained. tests/test_allure_identity.py keeps both in sync
while the dashboard lives in this repository.
"""

from __future__ import annotations

import json
from typing import Any


def logical_key(result: dict[str, Any]) -> str:
	parameters = sorted(
		(parameter["name"], json.dumps(parameter.get("value"), sort_keys=True))
		for parameter in result.get("parameters", [])
		if not parameter.get("excluded", False)
	)
	full_name = result.get("fullName")
	history_id = result.get("historyId")
	if isinstance(full_name, str) and full_name:
		identity = ("fullName", full_name, parameters)
	elif isinstance(history_id, str) and history_id:
		identity = ("historyId", history_id, parameters)
	else:
		raise ValueError("Result requires fullName or historyId; display names and UUIDs are not stable identities")
	return json.dumps(identity, sort_keys=True)
