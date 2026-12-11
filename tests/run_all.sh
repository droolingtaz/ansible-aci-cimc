#!/bin/bash
# Run every mock scenario and check each one ends the way it should: either
# all three APICs upgraded, or the rollout stopped in the expected task with
# nothing touched after it. Exit status is the number of scenarios that went
# wrong. Logs go to $LOG_DIR (default: a new temp directory).
#
#   tests/run_all.sh                 all scenarios
#   tests/run_all.sh SAME_FP=1 ...   only the named scenarios ("happy" for none)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
LOG_DIR=${LOG_DIR:-$(mktemp -d "${TMPDIR:-/tmp}/cimc_mock_logs.XXXXXX")}
mkdir -p "$LOG_DIR"

# scenario|expected outcome: "pass", or the name of the task that must fail
SCENARIOS=(
  "happy|pass"
  "HUU_RESULT=fail|HUU | Must have succeeded"
  "SHUTDOWN=hang|Power off | Assert"
  "DOWN_NODE=1|APIC gate | Cluster must be fully fit"
  "BAD_PEER=1|pass"
  "SAME_FP=1|pass"
  "IDLE_STATUS=NA|pass"
  "VMEDIA=1|Preflight | No vMedia mappings"
  "COMPONENT_FAIL=MLOM|HUU | No component may report a failure"
)

wanted=" $* "
bad=0
for entry in "${SCENARIOS[@]}"; do
  scenario=${entry%%|*}; expect=${entry#*|}
  [ $# -gt 0 ] && [[ "$wanted" != *" $scenario "* ]] && continue
  log="$LOG_DIR/$scenario.log"
  env_args=(); [ "$scenario" != happy ] && env_args=("$scenario")
  timeout 600 "$HERE/run_mock.sh" ${env_args[@]+"${env_args[@]}"} -- > "$log" 2>&1
  rc=$?
  recap=$(grep -E '^apic[0-9]-cimc +: ' "$log")
  if [ "$expect" = pass ]; then
    if [ $rc -eq 0 ] && [ "$(grep -c 'failed=0' <<<"$recap")" -eq 3 ]; then
      result=ok
    else
      result="FAILED (expected all 3 APICs upgraded, exit $rc)"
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
  printf '%-22s %s\n' "$scenario" "$result"
done
echo "logs: $LOG_DIR"
exit $bad
