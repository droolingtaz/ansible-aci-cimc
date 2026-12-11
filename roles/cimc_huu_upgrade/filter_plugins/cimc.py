# -*- coding: utf-8 -*-
"""Helper filters for parsing Cisco IMC (XML API via community.general.imc_rest)
and APIC (cisco.aci.aci_rest) results inside the cimc_huu_upgrade role."""

from __future__ import annotations

import re

# Attributes of huuFirmwareUpdateStatus that change on every poll and must be
# ignored when deciding whether a *new* HUU run has started.
_VOLATILE_HUU_ATTRS = {"currentTime", "dn", "rn", "childAction", "status"}


def cimc_objects(data, class_id):
    """Recursively collect the attribute dicts of every object of ``class_id``
    found in an imc_rest result (Cobra-convention JSON).  Works no matter how
    deeply the objects are nested (outConfigs / outConfig / children ...).
    Returns [] for failed / empty results, which keeps ``until:`` loops simple
    while the CIMC is rebooting."""
    found = []

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == class_id and isinstance(value, dict):
                    found.append(dict(value.get("attributes", {})))
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(data)
    return found


def cimc_norm_version(version):
    """Normalise firmware version strings so '4.2(3e)', '4.2.3e' and
    'ucs-c220m5-huu-4.2.3e.iso'-style fragments compare equal: keep only
    alphanumerics, lower-case."""
    if version is None:
        return ""
    return re.sub(r"[^0-9a-z]", "", str(version).lower())


def _version_key(version):
    """Split a CIMC version into comparable parts: '4.2(3e)' -> 4, 2, 3, 'e'
    and '4.3(2.240009)' -> 4, 3, 2, 240009. Numbers compare numerically and
    sort above letters at the same position."""
    return [
        (1, int(tok)) if tok.isdigit() else (0, tok)
        for tok in re.findall(r"[0-9]+|[a-z]+", str(version or "").lower())
    ]


def cimc_version_cmp(current, target):
    """Compare two CIMC versions: -1 if current is older than target, 0 if
    they are the same, 1 if current is newer (so going to target would be a
    downgrade)."""
    a, b = _version_key(current), _version_key(target)
    return (a > b) - (a < b)


def cimc_huu_fingerprint(status):
    """Stable fingerprint of a huuFirmwareUpdateStatus attribute dict with the
    volatile fields removed.  A change in fingerprint after we trigger HUU
    proves we are looking at the *new* run and not a stale result."""
    if not status:
        return ""
    return "|".join(
        "%s=%s" % (k, status[k]) for k in sorted(status) if k not in _VOLATILE_HUU_ATTRS
    )


def cimc_xml_escape(value):
    """Escape a value for safe use inside a double-quoted XML attribute."""
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def apic_cluster_summary(aci_result, expected_size, healthy_state="fully-fit"):
    """Summarise an aci_rest query of class infraWiNode.

    Every APIC reports its own view of every cluster member, so a 3-node
    cluster returns 9 entries.  The cluster is healthy only if every entry is
    ``fully-fit`` and the number of distinct members equals ``expected_size``.
    """
    nodes = []
    imdata = (aci_result or {}).get("imdata") or []
    for item in imdata:
        if isinstance(item, dict) and "infraWiNode" in item:
            nodes.append(item["infraWiNode"].get("attributes", {}))

    ids = sorted({str(n.get("id")) for n in nodes if n.get("id") is not None})
    unhealthy = sorted(
        {
            "%s(%s)=%s" % (n.get("nodeName", "?"), n.get("id", "?"), n.get("health", "?"))
            for n in nodes
            if n.get("health") != healthy_state
        }
    )
    ok = bool(nodes) and not unhealthy and len(ids) == int(expected_size)
    return {
        "ok": ok,
        "entries": len(nodes),
        "member_ids": ids,
        "unhealthy": unhealthy,
        "expected_size": int(expected_size),
    }


def apic_cluster_from_results(results, expected_size, healthy_state="fully-fit"):
    """Pick the first peer answer in a looped aci_rest result list that actually
    contains infraWiNode objects, and summarise it.

    With ``failed_when: false`` every item reports ``failed: false``, and an
    APIC that rejects the login still returns an ``imdata`` list (holding the
    error), so neither key tells a real answer apart.  Peers that gave no
    cluster data are skipped; every one of them is listed in ``errors``.
    """
    chosen, errors = None, []
    for res in results or []:
        res = res or {}
        summary = apic_cluster_summary(res, expected_size, healthy_state)
        if summary["entries"] > 0:
            if chosen is None:
                chosen = summary
                chosen["source"] = res.get("item", "?")
            continue
        reason = res.get("msg") or res.get("error") or "no infraWiNode data"
        errors.append("%s: %s" % (res.get("item", "?"), str(reason)[:200]))
    if chosen is None:
        chosen = apic_cluster_summary({}, expected_size, healthy_state)
        chosen["source"] = "none"
    chosen["errors"] = errors
    return chosen


class FilterModule(object):
    def filters(self):
        return {
            "cimc_objects": cimc_objects,
            "cimc_norm_version": cimc_norm_version,
            "cimc_version_cmp": cimc_version_cmp,
            "cimc_huu_fingerprint": cimc_huu_fingerprint,
            "cimc_xml_escape": cimc_xml_escape,
            "apic_cluster_summary": apic_cluster_summary,
            "apic_cluster_from_results": apic_cluster_from_results,
        }
