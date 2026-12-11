#!/bin/bash
# Run the role against the local mock CIMC/APIC (no hardware needed).
# usage: tests/run_mock.sh [ENV=val ...] -- [ansible-playbook args]
#   tests/run_mock.sh --                         happy path, 3 APICs
#   tests/run_mock.sh HUU_RESULT=fail --         HUU failure stops the rollout
#   tests/run_mock.sh SHUTDOWN=hang --           APIC won't power off
#   tests/run_mock.sh DOWN_NODE=1 --             degraded cluster blocks start
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
envs=(); while [ $# -gt 0 ] && [ "$1" != "--" ]; do envs+=("$1"); shift; done; [ $# -gt 0 ] && shift
env "${envs[@]}" python3 "$HERE/mock.py" > /tmp/cimc_mock.out 2>&1 & MP=$!
trap 'kill $MP 2>/dev/null' EXIT
sleep 1
cd "$HERE/.." && ansible-playbook -i tests/inv.yml upgrade_apic_cimc.yml "$@"
