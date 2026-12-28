// Both hosts pass decimal seed strings. Consume each view before the next call
// reuses the buffer. A batch shares one module instance across all its worlds.
export async function runBatch(bytes, requests, consume) {
    const { instance } = await WebAssembly.instantiate(bytes);
    const api = instance.exports;
    api.__wasm_call_ctors?.();
    if (api.probe(20, 22) !== 42) throw Error("P00 WASM arithmetic failed");
    if (api.probe_edges() !== 5826225210743892911n) {
        throw Error("P06 WASM lifecycle and draw probe failed");
    }
    const capacity = 4 * 1024 * 1024;
    const ptr = api.blood_alloc(capacity, 16) >>> 0;
    if (ptr === 0) throw Error("WASM allocation failed");
    try {
        for (const [model, seed, count, steps, reverse] of requests) {
            const n = api.simulate(model, BigInt(seed), count, steps, reverse, ptr, capacity) >>> 0;
            if (!n || n > capacity) throw Error(`WASM trace failed for ${model}/${seed}`);
            // simulate can grow linear memory, invalidating any earlier JS views.
            consume(new Uint8Array(api.memory.buffer, ptr, n));
        }
    } finally {
        api.blood_free(ptr, capacity);
    }
}
