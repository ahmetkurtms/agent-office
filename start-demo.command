#!/bin/bash
# UltraCU with demo data: a simulated VM fleet, no clusters needed.
exec "$(dirname "$0")/vm-dashboard/start.command" --demo "$@"
