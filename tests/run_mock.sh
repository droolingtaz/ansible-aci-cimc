#!/bin/bash
# Run the role against the local mock CIMC/APIC (no hardware needed).
# usage: tests/run_mock.sh [ENV=val ...] -- [ansible-playbook args]
#   tests/run_mock.sh --                         happy path, 3 APICs
#   tests/run_mock.sh HUU_RESULT=fail --         HUU failure stops the rollout
#   tests/run_mock.sh SHUTDOWN=hang --           APIC won't power off
#   tests/run_mock.sh DOWN_NODE=1 --             degraded cluster blocks start
#   tests/run_mock.sh BAD_PEER=1 --              a peer APIC rejecting logins is skipped
#   tests/run_mock.sh SAME_FP=1 --               new HUU result identical to the old one
#   tests/run_mock.sh IDLE_STATUS=NA --          CIMC that has never run HUU
#   tests/run_mock.sh VMEDIA=1 --                vMedia mapping blocks preflight
#   tests/run_mock.sh COMPONENT_FAIL=MLOM --     one component failed despite overall success
#   tests/run_mock.sh START_VER='4.3(1a)' --     target is older: downgrade refused
#   tests/run_mock.sh STUCK_VERSION=1 -- -e cimc_api_recover_minutes=1
#                                                slow CIMC: verify stops at its real deadline
#   tests/run_mock.sh -- -e apic_cluster_check=false
#                                                standby mode: waits for each APIC to boot
# tests/run_all.sh runs every scenario and checks each ends the way it should.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
envs=(); while [ $# -gt 0 ] && [ "$1" != "--" ]; do envs+=("$1"); shift; done; [ $# -gt 0 ] && shift
MOCK_OUT=$(mktemp "${TMPDIR:-/tmp}/cimc_mock.XXXXXX")
env ${envs[@]+"${envs[@]}"} python3 "$HERE/mock.py" > "$MOCK_OUT" 2>&1 & MP=$!
trap 'kill $MP 2>/dev/null; rm -f "$MOCK_OUT"' EXIT
sleep 1
cd "$HERE/.." && ansible-playbook -i tests/inv.yml upgrade_apic_cimc.yml "$@"
