// SPDX-License-Identifier: MIT
#include <metal_stdlib>
using namespace metal;
// out has count+2 words; first and last words are untouched canaries.
kernel void bounds_write(device uint *out [[buffer(0)]],
                         constant uint &count [[buffer(1)]],
                         uint i [[thread_position_in_grid]]) {
    if (i < count) out[i + 1] = i ^ 0xa5a5a5a5u;
}
