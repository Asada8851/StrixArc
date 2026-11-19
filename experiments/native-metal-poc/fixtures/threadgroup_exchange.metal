// SPDX-License-Identifier: MIT
#include <metal_stdlib>
using namespace metal;
// Contract: exactly 32 threads per threadgroup, complete groups only.
kernel void threadgroup_exchange(device const uint *input [[buffer(0)]],
                                 device uint *out [[buffer(1)]],
                                 uint i [[thread_position_in_grid]],
                                 uint lane [[thread_index_in_threadgroup]]) {
    threadgroup uint scratch[32];
    scratch[lane] = input[i];
    threadgroup_barrier(mem_flags::mem_threadgroup);
    out[i] = scratch[(lane + 1) % 32];
}
