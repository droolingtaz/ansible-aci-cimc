#!/bin/bash
# Run every mock scenario and check each one ends the way it should: either
# all three APICs upgraded, or the rollout stopped in the expected task with
# nothing touched after it. Exit status is the number of scenarios that went
# wrong. Logs go to $LOG_DIR (default: a new temp directory).
#
#   tests/run_all.sh                 all scenarios
#   tests/run_all.sh happy downgrade ...   only the named scenarios
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
LOG_DIR=${LOG_DIR:-$(mktemp -d "${TMPDIR:-/tmp}/cimc_mock_logs.XXXXXX")}
mkdir -p "$LOG_DIR"

# name|mock env|extra ansible-playbook args|expected outcome
# Expected outcome is one of:
#   pass            all three APICs upgraded
#   pass:<text>     same, and <text> appears in the output
#   <task name>     stopped on the first APIC (apic3) in that task, others untouched
#   msg:<text>      stopped before any change with <text> in the error (for the
#                   Validate step, which runs before the role's rescue block)
SCENARIOS=(
  "happy|||pass"
  "HUU_RESULT=fail|HUU_RESULT=fail||HUU | Must have succeeded"
  "SHUTDOWN=hang|SHUTDOWN=hang||Power off | Assert"
  "DOWN_NODE=1|DOWN_NODE=1||APIC gate | Cluster must be fully fit"
  "BAD_PEER=1|BAD_PEER=1||pass:Authentication failed: 401"
  "SAME_FP=1|SAME_FP=1||pass"
  "IDLE_STATUS=NA|IDLE_STATUS=NA||pass"
  "VMEDIA=1|VMEDIA=1||Preflight | No vMedia mappings"
  "COMPONENT_FAIL=MLOM|COMPONENT_FAIL=MLOM||HUU | No component may report a failure"
  "downgrade|START_VER=4.3(1a)||Preflight | No downgrade unless allowed"
  "stuck_version|STUCK_VERSION=1|-e cimc_api_recover_minutes=1|Verify | CIMC must be at target version"
  "standby||-e apic_cluster_check=false|pass:APIC boot | Wait for the APIC to answer"
  "bad_password||-e cimc_password=p&w|msg:free of \" & and <"
)

wanted=" $* "
bad=0
for entry in "${SCENARIOS[@]}"; do
  IFS='|' read -r scenario mock_env extra expect <<<"$entry"
  [ $# -gt 0 ] && [[ "$wanted" != *" $scenario "* ]] && continue
  log="$LOG_DIR/$scenario.log"
  env_args=(); [ -n "$mock_env" ] && env_args=("$mock_env")
  read -r -a play_args <<<"$extra"
  start=$SECONDS
  timeout 600 "$HERE/run_mock.sh" ${env_args[@]+"${env_args[@]}"} -- ${play_args[@]+"${play_args[@]}"} > "$log" 2>&1
  rc=$?
  secs=$((SECONDS - start))
  recap=$(grep -E '^apic[0-9]-cimc +: ' "$log")
  if [[ "$expect" == pass* ]]; then
    must=${expect#pass}; must=${must#:}
    if [ $rc -eq 0 ] && [ "$(grep -c 'failed=0' <<<"$recap")" -eq 3 ] \
       && { [ -z "$must" ] || grep -qF -- "$must" "$log"; }; then
      result=ok
    else
      result="FAILED (expected all 3 APICs upgraded${must:+ and '$must' in the output}, exit $rc)"
    fi
  elif [[ "$expect" == msg:* ]]; then
    must=${expect#msg:}
    if [ $rc -ne 0 ] && grep -qF -- "$must" "$log" && ! grep -q 'Power off | Request' "$log"; then
      result=ok
    else
      result="FAILED (expected a stop before any change with '$must', exit $rc)"
    fi
  else
    # Must fail on the first APIC (apic3) in the expected task, and never
    # reach the other two.
    if [ $rc -ne 0 ] && grep -qF "Upgrade of apic3-cimc FAILED in task: $expect\"" "$log" \
       && [ "$(wc -l <<<"$recap" | tr -d ' ')" -eq 1 ]; then
      result=ok
    else
      result="FAILED (expected a stop in '$expect', exit $rc)"
    fi
  fi
  [ "$result" = ok ] || bad=$((bad + 1))
  printf '%-22s %-4s %s\n' "$scenario" "${secs}s" "$result"
done
echo "logs: $LOG_DIR"
exit $bad
