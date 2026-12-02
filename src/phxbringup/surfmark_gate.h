/* surfmark_gate.h: which of WindowServer's composite marks PhxBringup passes on to PhxAccel (W4), kept apart so
 * tests/test_nvmtl_surfmark.c and the bench's model of the kext run the same rule on Linux. No kernel calls; the includer
 * provides uint64_t.
 *
 * on is debug.phx_surfmark, 0 at every boot: until ws_perf (or a later round) turns it on, the plugin's probe (surface 0)
 * and its pending marks are answered "off" and WindowServer waits for its composites as before. A ready mark always
 * passes: turned off with composites in flight, their surfaces must not stay pending for PhxAccel's 100 ms. */
#ifndef PHX_SURFMARK_GATE_H
#define PHX_SURFMARK_GATE_H

static inline int phx_surfmark_passes(int on, uint64_t surface, uint64_t pending)
{
    return on || (surface != 0 && pending == 0);
}

#endif
