# cimc_huu_upgrade — APIC CIMC/BIOS full-stack firmware upgrade via HUU

This role upgrades the firmware on Cisco APIC servers (UCS C-series underneath) from start to finish: CIMC, BIOS, adapters, storage controllers and drives. It works through the CIMC XML API's Host Upgrade Utility (HUU), so you never need a KVM session or a manual ISO mount. It does one APIC at a time and checks APIC cluster health between them.

## Flow (per APIC, `serial: 1`)

| Step | What happens | Stops the rollout if… |
|---|---|---|
| Validate | Variables are checked, including that the CIMC username and password contain no `"`, `&` or `<` (`imc_rest` puts them into its login XML unescaped). `--check` is refused because `imc_rest` ignores check mode | Anything is missing or invalid |
| Preflight | Reads model, serial, power state, running CIMC/BIOS versions, faults, vMedia mappings and the last HUU status, in one CIMC login | Model isn't allowed, the target is older than the running version (unless `cimc_allow_downgrade`), there are critical faults or vMedia mappings, or HUU looks like it's already running |
| Cluster gate | Queries `infraWiNode` from every **peer** APIC, in inventory order, and uses the first real answer. A peer that is down or rejects the login is skipped and listed in the report. Every APIC's view of every member must be `fully-fit`, and the member count must equal `aci_cluster_size` | Cluster is degraded, or no peer answers |
| Skip | Exits with no changes if already at target or if `cimc_huu_dry_run=true` | — |
| Power off | CIMC `soft-shut-down` (APIC handles ACPI cleanly). Hard off only if you opt in | Host doesn't power off |
| Trigger | `configConfMo` on `sys/huu/firmwareUpdater` (runs `no_log` because it carries the share password) | CIMC rejects the request |
| Monitor | Polls `huuFirmwareUpdateStatus` in two phases. First it confirms a new run has started: the status shows an in-progress state, or differs from the one saved before the trigger. Then it waits for a final status. Tolerates the CIMC API going away while the CIMC reflashes, and never mistakes the result of an earlier run for the new one, even when the two look identical. Finally it checks each component's result, since the overall status can say success when one component failed | No new run within `huu_start_timeout_minutes`, failure status, a failed component, or no result within `huu_max_wait_minutes` |
| Verify | The running CIMC version must equal the target (HUU's word alone isn't trusted). So must the BIOS, if `cimc_target_bios_version` is set. Powers the host on if it's off | Version mismatch |
| Rejoin | Waits until the cluster is `fully-fit` again before the next APIC starts. Each attempt asks every peer, so one unreachable peer can't stall it | Cluster doesn't recover within `apic_rejoin_timeout_minutes` |
| Boot wait | Only when `apic_cluster_check` is off (standby APICs): waits until the APIC answers on its web API at `apic_mgmt_ip`, so the next APIC isn't shut down while this one is still booting | APIC doesn't answer within `apic_rejoin_timeout_minutes` |

The waits stop at real wall-clock deadlines. A poll that hangs on an unresponsive CIMC or APIC can't stretch `huu_max_wait_minutes` or the other limits.

Any failure stops the whole play (`any_errors_fatal`), so the next APIC is never touched. After a failure the role does **not** power the host back on, because HUU may still be flashing components. The rescue message tells you where things were left.

## Requirements

```bash
ansible-galaxy collection install -r requirements.yml
"$(head -1 "$(which ansible-playbook)" | cut -c3-)" -m pip install lxml xmljson
```

The second line installs `lxml` and `xmljson` into the Python that runs Ansible, which is where `imc_rest` needs them. With a Homebrew or pipx install, a plain `pip install` puts them somewhere else. The playbook runs every task with that same Python (`ansible_python_interpreter: "{{ ansible_playbook_python }}"`).

`requirements.yml` caps each collection below its next major version, because a major release can change module behaviour. To move to a new major, raise the cap and run `tests/run_all.sh` first.

## Usage

1. Copy `inventory.example.yml` to `inventory.yml`. Add one host per APIC **CIMC**, plus `apic_mgmt_ip` for each one. Vault the passwords.
2. Set `cimc_target_version` and the HUU ISO from the APIC release notes. Use the recommended CIMC version for **your APIC release and your hardware generation** (M3/L3 on C220 M5, M4/L4 on C225 M6, and so on). Don't just pick the latest UCS release.
3. Host the HUU ISO somewhere the CIMC mgmt interfaces can reach over HTTP(S), NFS or CIFS.
4. Do a dry run first:

   ```bash
   ansible-playbook -i inventory.yml upgrade_apic_cimc.yml -e cimc_huu_dry_run=true --ask-vault-pass
   ```

5. Run the upgrade for real, ideally starting with one APIC: `--limit apic3-cimc`.

## Key variables

See `roles/cimc_huu_upgrade/defaults/main.yml` for the full list.

| Variable | Default | Notes |
|---|---|---|
| `cimc_target_version` | — | CIMC version string as CIMC reports it, e.g. `4.2(3e)` |
| `cimc_target_bios_version` | `""` | Optional. When set, verify also requires this BIOS version |
| `cimc_allowed_models` | `[]` | Substring guard on the `computeRackUnit` model |
| `cimc_fail_on_vmedia_mappings` | true | Stop in preflight if the CIMC has vMedia mappings |
| `huu_share_type/ip/path/username/password` | — | `path` is the full path including the ISO file name |
| `huu_timeout_minutes` | 120 | HUU's own timeout (30–240) |
| `huu_max_wait_minutes` | 180 | Ansible-side wall clock. Must be ≥ HUU timeout |
| `huu_start_timeout_minutes` | 15 | How long to wait for the new HUU run to show up after the trigger. Must be < `huu_max_wait_minutes` |
| `cimc_allow_hard_power_off` | false | Hard power-off if graceful shutdown times out |
| `cimc_force_upgrade` | false | Re-run HUU even if already at the target version |
| `cimc_allow_downgrade` | false | Allow a target older than the running version |
| `aci_api_timeout` | 15 | Seconds per APIC API call. Every peer is asked on each attempt, so a dead peer costs this much each time |
| `aci_apic_mgmt_ips` | — | All active APIC mgmt IPs |
| `apic_mgmt_ip` | — | Host var: this APIC's mgmt IP (excluded from health queries) |
| `huu_success_regex` / `huu_failure_regex` / `huu_idle_regex` | see defaults | Tune these if your CIMC release words `overallStatus` differently. The idle pattern covers a CIMC where HUU has never run (empty, `NA`, `None` …) |

## Before the first production run

The role was exercised against a mock CIMC XML API and APIC REST API, not real hardware. Validate these points on one APIC, a lab box or the standby APIC first:

- **HUU status wording.** On your CIMC release, check that `huuFirmwareUpdateStatus.overallStatus` strings match `huu_success_regex` and `huu_failure_regex`, and that a CIMC which has never run HUU matches `huu_idle_regex`. Otherwise preflight reports a run in progress. To see the strings, run one HUU and watch `https://<cimc>/visore.html`.
- **XML attribute names.** The `huuFirmwareUpdater` attribute names (`mapType`, `timeOut`, `updateComponent`, …) should match the XML API guide for your CIMC version.
- **M4/L4 (C225 M6) APICs.** On these, confirm that HUU can be driven over the XML API. Otherwise switch the trigger to Redfish `UpdateService.SimpleUpdate`.
- **Component status attribute.** The role reads each component's result from `huuUpdateComponentStatus.updateStatus`. Check that your CIMC release uses that attribute name; if it doesn't, the per-component check finds nothing to fail on.
- **vMedia mappings.** HUU mounts the ISO through vMedia, and existing mappings can collide with it. Preflight now stops if it finds any. Remove them, or set `cimc_fail_on_vmedia_mappings: false` if you're sure they're harmless.
- **Certificates.** `cimc_validate_certs` and `aci_validate_certs` default to `false`, because CIMCs and APICs usually have self-signed certificates on an out-of-band network. Set them to `true` if yours have trusted certificates.
- **CIMC login password.** It can't contain `"`, `&` or `<`, because `imc_rest` puts it into the XML login request without escaping it. The role refuses such a password at the start. The share password *is* escaped by the role, so it can contain anything.

## Operational notes

- Don't run this during an APIC software upgrade or while config changes are being made. Each APIC is down for roughly 45–75 minutes.
- Standby APICs aren't part of `infraWiNode`. Upgrade them in a separate run with `apic_cluster_check: false`. Set `apic_mgmt_ip` for them too, so the role waits for each one to boot before moving on.
- Order matters only in that you go one at a time. `order: inventory` follows your inventory list, and the example does APIC3 first so APIC1 is left until last.

## Testing without hardware

`tests/` contains a mock of three CIMCs and three APICs that share simulated state: power, HUU progress, a CIMC API outage partway through, and cluster health. To exercise the role end to end in about a minute, run `tests/run_mock.sh --`. Other scenarios cover an HUU failure, a host that won't shut down, a degraded cluster, a peer APIC that rejects logins, an old HUU result identical to the new one, a CIMC that has never run HUU, a vMedia mapping, a component that fails while HUU reports overall success, a downgrade, a slow CIMC that must hit the verify deadline, standby mode, and a CIMC password with forbidden characters. They're listed in the script's header. The mock binds to 127.0.0.1–127.0.0.3, which works out of the box on Linux. On macOS, add the aliases first: `sudo ifconfig lo0 alias 127.0.0.2` and `sudo ifconfig lo0 alias 127.0.0.3`. They last until reboot.

`tests/run_all.sh` runs every scenario and checks that each ends the way it should: either all three APICs upgraded, or the rollout stopped in the expected task on the first APIC. It exits non-zero if any scenario went wrong. GitHub Actions runs it and `ansible-lint` on every push and pull request ([.github/workflows/ci.yml](.github/workflows/ci.yml)). The workflow pins each action to an exact commit, and Dependabot proposes updates to those pins weekly.

## License

MIT. See [LICENSE](LICENSE).
