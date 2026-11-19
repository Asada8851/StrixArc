// SPDX-License-Identifier: MIT
#include <metal_stdlib>
using namespace metal;
kernel void indexed_copy(device const uint *input [[buffer(0)]],
                         device const uint *indices [[buffer(1)]],
                         device uint *out [[buffer(2)]],
                         constant uint &count [[buffer(3)]],
                         uint i [[thread_position_in_grid]]) {
    if (i < count && indices[i] < count) out[i] = input[indices[i]];
}
