"""Exercise only the experimental Blood exports from the local build."""

import ctypes as c


class Native:
    def __init__(self):
        self.lib = lib = c.CDLL(".work/lab.so")
        lib.blood_last_trap_msg.restype = c.c_char_p
        lib.probe.argtypes = [c.c_int32, c.c_int32]
        lib.probe_edges.argtypes = []
        lib.probe_edges.restype = c.c_uint64
        lib.simulate.argtypes = [
            c.c_uint32,
            c.c_uint64,
            c.c_uint32,
            c.c_uint32,
            c.c_uint32,
            c.POINTER(c.c_uint8),
            c.c_size_t,
        ]
        lib.simulate.restype = c.c_uint32
        self.buf = (c.c_uint8 * (4 * 1024 * 1024))()
        if lib.probe(20, 22) != 42 or lib.blood_last_trap_code():
            raise RuntimeError("P00 native arithmetic failed")
        if lib.probe_edges() != 5826225210743892911 or lib.blood_last_trap_code():
            raise RuntimeError("P06 native lifecycle and draw probe failed")

    def run(self, model, seed, count, steps, reverse=False):
        n = self.lib.simulate(
            model, seed, count, steps, reverse, self.buf, len(self.buf)
        )
        if self.lib.blood_last_trap_code():
            raise RuntimeError(self.lib.blood_last_trap_msg())
        if not 0 < n <= len(self.buf):
            raise RuntimeError("native trace failed")
        return c.string_at(self.buf, n)
