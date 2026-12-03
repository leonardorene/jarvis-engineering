"""Compile explicit criterion mappings from the legacy canonical mission.

No LLM guesses about required coverage, no dispatch. The controller must
provide the mapping, resources, independent evidence requirements and caps.
"""
from copy import deepcopy
import json
from continuity_authority import graph, project
from providers import mission_digest, norm_scope
from validate import validate, ROOT


def compile_plan(mission, activities, resources, caps, environment, *, roles=None, root_failover=None):
    if not isinstance(mission, dict) or validate("mission", mission):
        raise ValueError("canonical mission invalid")
    if not mission["acceptance_criteria"]:
        raise ValueError("empty acceptance criteria")
    if not isinstance(activities, list) or not activities:
        raise ValueError("explicit activity mapping required")
    profiles = json.loads((ROOT / "contracts" / "quality-policy.json").read_text())["profiles"]
    declared = mission["quality_gates"]["profiles"]
    if not declared or any(profile not in profiles for profile in declared):
        raise ValueError("unknown or empty quality profile")
    required_gates = set(mission["quality_gates"]["gates"]) | set(mission["quality_gates"]["spec_required_gates"])
    required_gates |= {gate for profile in declared for gate in profiles[profile]}
    scope = sorted(set(norm_scope(s) for s in mission["scope"]))
    covered_gates, covered_criteria, dag, quality = set(), set(), [], {}
    for activity in activities:
        if (not isinstance(activity, dict) or set(activity) !=
                {"id", "depends_on", "acceptance_indices", "gates", "quality"}):
            raise ValueError("invalid explicit activity mapping")
        indices = activity["acceptance_indices"]
        if (not isinstance(indices, list) or not indices or any(type(i) is not int or
                not 0 <= i < len(mission["acceptance_criteria"]) for i in indices)
                or len(indices) != len(set(indices)) or covered_criteria & set(indices)):
            raise ValueError("missing, duplicate or invalid acceptance mapping")
        gates = activity["gates"]
        if (not isinstance(gates, list) or not all(isinstance(g, str) for g in gates)
                or len(gates) != len(set(gates)) or not set(gates) <= required_gates):
            raise ValueError("activity gate mapping invalid")
        matrix = activity["quality"]
        expected = {"ac-" + str(i + 1) for i in indices} | {"gate:" + g for g in gates}
        if (not isinstance(matrix, list) or any(not isinstance(r, dict) for r in matrix)
                or {r.get("criterion") for r in matrix} != expected or len(matrix) != len(expected)):
            raise ValueError("quality matrix must cover every criterion and gate")
        for row in matrix:
            if (not isinstance(row.get("tests"), list) or not row["tests"]
                    or type(row.get("mutation_required")) is not bool
                    or not isinstance(row.get("invariant"), str) or not row["invariant"].strip()):
                raise ValueError("test or invariant mapping incomplete")
        covered_criteria.update(indices)
        covered_gates.update(gates)
        dag.append({"id": activity["id"], "depends_on": deepcopy(activity["depends_on"])})
        quality[activity["id"]] = deepcopy(matrix)
    if covered_criteria != set(range(len(mission["acceptance_criteria"]))) or covered_gates != required_gates:
        raise ValueError("canonical acceptance or quality gates not fully mapped")
    plan = {"mission_id": mission["mission_id"], "mission_digest": mission_digest(mission),
            "activities": dag, "budget_cap_pp": deepcopy(caps), "environment": environment, "mission_scope": scope,
            "resource_requirements": deepcopy(resources), "quality_requirements": quality}
    if roles is not None:
        plan["roles"] = deepcopy(roles)
    if root_failover is not None:
        plan["root_failover"] = deepcopy(root_failover)
    graph(plan)
    return plan


def next_actions(events, plan):
    """Read-only suggestions, never admission. A blocked branch does not mask independent work."""
    state, deps = project(events, plan), graph(plan)
    ready, blocked = [], {}
    active = any(a["state"] in ("reserved", "running", "paused", "uncertain")
                 or (a["state"] == "failed" and a.get("last_failure", {}).get("effect") == "uncertain")
                 for a in state["activities"].values())
    for aid, activity in sorted(state["activities"].items()):
        if activity["state"] != "pending":
            continue
        stack, seen, unavailable = list(deps[aid]), set(), set()
        while stack:
            dep = stack.pop()
            if dep in seen:
                continue
            seen.add(dep)
            if state["activities"][dep]["state"] != "passed" or dep in state["invalidated"]:
                unavailable.add(dep)
            stack.extend(deps[dep])
        if state["stopped"]:
            blocked[aid] = ["mission_stopped"]
        elif aid in state["invalidated"] or unavailable:
            blocked[aid] = ["invalidated_or_unaccepted:" + d for d in sorted(unavailable | ({aid} if aid in state["invalidated"] else set()))]
        elif active:
            blocked[aid] = ["active_or_uncertain_claim"]
        else:
            ready.append(aid)
    return {"candidates": ready, "blocked": blocked, "authorizes_execution": False,
            "note": "requires fresh controller admission and verified evidence"}
