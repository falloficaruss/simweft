// Shared by Node and Chromium. Keep all u64 values as decimal strings until
// the ABI boundary. Never parse the model's JSON with JS Number.
export async function openRunner(bytes) {
    const { instance } = await WebAssembly.instantiate(bytes);
    const api = instance.exports;
    api.__wasm_call_ctors?.();
    const capacity = 1024 * 1024;
    const out = api.blood_alloc(capacity, 16) >>> 0;
    if (!out) throw Error("WASM output allocation failed");
    const decoder = new TextDecoder("utf-8", { fatal: true });
    const encoder = new TextEncoder();

    function call(request) {
        let n;
        if (request.length === 0) {
            n = api.experiment_models(out, capacity) >>> 0;
        } else {
            const [index, root, count, steps, id, text] = request;
            const params = encoder.encode(text);
            const input = api.blood_alloc(params.length, 16) >>> 0;
            if (!input) throw Error("WASM parameter allocation failed");
            try {
                new Uint8Array(api.memory.buffer, input, params.length).set(params);
                n = api.experiment(index, BigInt(root), BigInt(count), BigInt(steps),
                    BigInt(id), input, params.length, out, capacity) >>> 0;
            } finally {
                api.blood_free(input, params.length);
            }
        }
        if (!n || n > capacity) throw Error("invalid runner request or reply exceeds 1 MiB");
        // Growth may have invalidated earlier views of memory.
        return decoder.decode(new Uint8Array(api.memory.buffer, out, n));
    }
    return { call, close: () => api.blood_free(out, capacity) };
}
