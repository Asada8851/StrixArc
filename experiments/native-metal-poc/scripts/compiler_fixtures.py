# SPDX-License-Identifier: MIT
"""Closed set of authored fixtures supported by the restricted compiler."""
LAYOUTS = {
    "vector_add": (("SSBO", "read"), ("SSBO", "read"), ("SSBO", "write"), ("UBO", "read")),
    "buffer_fill": (("SSBO", "write"), ("UBO", "read"), ("UBO", "read")),
    "threadgroup_exchange": (("SSBO", "read"), ("SSBO", "write")),
    "threadgroup_cross_wave": (("SSBO", "read"), ("SSBO", "write")),
}
LDS_BYTES = {"threadgroup_exchange": 128, "threadgroup_cross_wave": 256}


def suite_for(fixture):
    return "cross-wave" if fixture == "threadgroup_cross_wave" else "default"


def group_for(fixture):
    return [64 if suite_for(fixture) == "cross-wave" else 32, 1, 1]
