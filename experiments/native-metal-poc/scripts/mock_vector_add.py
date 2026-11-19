#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise first-test acceptance on fabricated observations. No hardware transport."""
import argparse
from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path
import sys

from package_compiler_artifact import MANIFEST, read_bounded, verify

MASK = 0xffffffff
LEFT = (0xcca01234, 0xabb05678)
RIGHT = (0xdeadbabe, 0x8aceb00c)
UNWRITTEN = 0xcafefeed


def make_case(count):
    if type(count) is not int or not 1 <= count <= 65:
        raise ValueError("mock count must be in 1..65; zero is not a dispatch case")
    lanes = ((count + 31) // 32) * 32
    a = tuple((MASK - i * 3) & MASK for i in range(lanes))
    b = tuple(17 + 19 * i for i in range(lanes))
    expected = LEFT + tuple((a[i] + b[i]) & MASK for i in range(count)) + (UNWRITTEN,) * (lanes - count) + RIGHT
    return a, b, expected


def simulate_lanes(count, a, b, groups, predicate=lambda i, n: i < n,
                   index=lambda group, lane: group * 32 + lane,
                   add=lambda x, y: (x + y) & MASK):
    """Independent CPU model; trace logical payload access, not GPU instructions."""
    output = [UNWRITTEN] * len(a)
    trace = []
    for group in range(groups):
        for lane in range(32):
            i = index(group, lane)
            if predicate(i, count):
                if not 0 <= i < min(len(a), len(b)):
                    raise ValueError("mock payload access outside backing")
                trace.extend((slot, i) for slot in ("a", "b", "out"))
                output[i] = add(a[i], b[i])
    return LEFT + tuple(output) + RIGHT, trace


def check_accesses(count, trace):
    expected = Counter((slot, i) for slot in ("a", "b", "out") for i in range(count))
    if Counter(trace) != expected:
        raise ValueError("mock payload access trace differs from oracle")


@dataclass(frozen=True)
class Readiness:
    abi_matches: bool = False
    queue_ready_independently: bool = False
    existing_owner_coordinated: bool = False
    lifetimes_held_through_completion: bool = False
    map_after_ready: bool = False
    owner: str = ""
    queue: str = ""
    generation: int = 0


@dataclass(frozen=True)
class Observations:
    sequence: int
    completed_sequence: int
    wait_busy: bool
    wait_timed_out: bool
    completion_independent: bool
    cpu_visibility_confirmed: bool
    input_a: tuple
    input_b: tuple
    output: tuple
    owner: str = ""
    queue: str = ""
    generation: int = 0
    teardown_attempted: bool = False


def evaluate(count, ready, obs):
    """Return a mock verdict, never a real readiness token or execution result."""
    a, b, expected = make_case(count)
    for key in ("abi_matches", "queue_ready_independently", "existing_owner_coordinated",
                "lifetimes_held_through_completion", "map_after_ready"):
        if getattr(ready, key) is not True:
            return {"status": "refused", "reason": key, "lifetime": "no_mock_submission"}
    if not ready.owner or ready.queue != "compute" or type(ready.generation) is not int or ready.generation <= 0:
        return {"status": "refused", "reason": "invalid_mock_queue_identity", "lifetime": "no_mock_submission"}
    if (obs.owner, obs.queue, obs.generation) != (ready.owner, ready.queue, ready.generation):
        return {"status": "refused", "reason": "queue_identity_changed", "lifetime": "retain_and_quarantine"}
    if (type(obs.sequence) is not int or obs.sequence <= 0 or
            type(obs.completed_sequence) is not int or obs.completed_sequence != obs.sequence or
            obs.wait_timed_out is not False or obs.wait_busy is not False or obs.completion_independent is not True):
        reason = "unsafe_teardown_without_completion" if obs.teardown_attempted else "completion_not_established"
        return {"status": "refused", "reason": reason, "lifetime": "retain_and_quarantine"}
    if obs.cpu_visibility_confirmed is not True:
        return {"status": "refused", "reason": "cpu_visibility_not_established", "lifetime": "retain_and_quarantine"}
    if obs.input_a != a or obs.input_b != b:
        return {"status": "failed", "reason": "input_modified", "lifetime": "diagnostic_only"}
    if obs.output != expected:
        return {"status": "failed", "reason": "output_payload_padding_or_canaries", "lifetime": "diagnostic_only"}
    return {"status": "mock_passed", "lifetime": "mock_only"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    args = parser.parse_args()
    try:
        verify(args.artifact)
        manifest = json.loads(read_bounded(args.artifact / MANIFEST, 65536))
        if manifest["fixture"] != "vector_add":
            raise ValueError("expected the offline vector_add artifact")
        count = 33
        a, b, _ = make_case(count)
        output, trace = simulate_lanes(count, a, b, len(a) // 32)
        check_accesses(count, trace)
        verdict = evaluate(count, Readiness(True, True, True, True, True, "mock-owner", "compute", 1),
                           Observations(7, 7, False, False, True, True, a, b, output, "mock-owner", "compute", 1))
        print(json.dumps({"schema": 1, "scope": "fabricated observations only", "hardware_execution": "not_attempted",
                          "fixture": "vector_add", "count": count, "mock_lanes": len(a),
                          "code_sha256": manifest["code"]["sha256"], **verdict}, indent=2, sort_keys=True))
        return 0 if verdict["status"] == "mock_passed" else 2
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
