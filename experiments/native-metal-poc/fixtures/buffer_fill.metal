// SPDX-License-Identifier: MIT
#include <metal_stdlib>
using namespace metal;
kernel void buffer_fill(device uint *out [[buffer(0)]],
                        constant uint &value [[buffer(1)]],
                        constant uint &count [[buffer(2)]],
                        uint i [[thread_position_in_grid]]) {
    if (i < count) out[i] = value;
}
