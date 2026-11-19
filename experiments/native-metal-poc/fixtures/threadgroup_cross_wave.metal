// SPDX-License-Identifier: MIT
#include <metal_stdlib>
using namespace metal;

// Contract: full groups of exactly 64 threads; input and output do not alias.
kernel void threadgroup_cross_wave(device const uint *input [[buffer(0)]],
                                   device uint *out [[buffer(1)]],
                                   uint i [[thread_position_in_grid]],
                                   uint lane [[thread_index_in_threadgroup]]) {
    threadgroup uint scratch[64];
    scratch[lane] = input[i];
    threadgroup_barrier(mem_flags::mem_threadgroup);
    out[i] = scratch[lane ^ 32u];
}
