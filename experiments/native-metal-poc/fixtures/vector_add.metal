// SPDX-License-Identifier: MIT
#include <metal_stdlib>
using namespace metal;
kernel void vector_add(device const uint *a [[buffer(0)]],
                       device const uint *b [[buffer(1)]],
                       device uint *out [[buffer(2)]],
                       constant uint &count [[buffer(3)]],
                       uint i [[thread_position_in_grid]]) {
    if (i < count) out[i] = a[i] + b[i];
}
