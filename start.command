#!/bin/bash
# Starts UltraCU at http://127.0.0.1:8000: the Home page, the VM Dashboard (/vm/) and the Agent Office (/office/).
# macOS/Linux; options are passed on, e.g. ./start.command --port 8080. The server is the VM Dashboard backend.
exec "$(dirname "$0")/vm-dashboard/start.command" "$@"
