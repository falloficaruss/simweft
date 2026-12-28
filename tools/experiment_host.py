"""Transport a single registry query or replication at a time to the Blood runner."""

import ctypes as c
import json
import subprocess
from contextlib import contextmanager


class NativeRunner:
    def __init__(self):
        self.lib = lib = c.CDLL(".work/runner.so")
        lib.blood_last_trap_msg.restype = c.c_char_p
        output = [c.POINTER(c.c_uint8), c.c_size_t]
        lib.experiment_models.argtypes = output
        lib.experiment_models.restype = c.c_uint32
        lib.experiment.argtypes = [
            c.c_uint32,
            c.c_uint64,
            c.c_uint64,
            c.c_uint64,
            c.c_uint64,
            c.c_char_p,
            c.c_size_t,
            *output,
        ]
        lib.experiment.restype = c.c_uint32
        self.buf = (c.c_uint8 * (1024 * 1024))()

    def __call__(self, request):
        if request:
            index, root, count, steps, replication, text = request
            params = text.encode()
            n = self.lib.experiment(
                index,
                int(root),
                int(count),
                int(steps),
                int(replication),
                params,
                len(params),
                self.buf,
                len(self.buf),
            )
        else:
            n = self.lib.experiment_models(self.buf, len(self.buf))
        if self.lib.blood_last_trap_code():
            raise RuntimeError(self.lib.blood_last_trap_msg())
        if not 0 < n <= len(self.buf):
            raise RuntimeError("invalid runner request or reply exceeds 1 MiB")
        return c.string_at(self.buf, n)


@contextmanager
def open_runner(backend):
    if backend == "native":
        yield NativeRunner()
        return
    # Keep the same module instance throughout the batch. Lockstep requests
    # bound buffering even if stdout feeds a slow downstream analysis.
    with subprocess.Popen(
        ["node", "tools/experiment_node.mjs"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as node:

        def call(request):
            node.stdin.write(json.dumps(request).encode() + b"\n")
            node.stdin.flush()
            line = node.stdout.readline()
            if not line:
                raise RuntimeError("WASM runner exited without a reply")
            return line.removesuffix(b"\n")

        yield call
        node.stdin.close()
        if node.wait():
            raise RuntimeError("WASM runner failed")
