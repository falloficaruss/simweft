// Shared by Node and Chromium. Keep all u64 values as decimal strings until
// the ABI boundary. Never parse the model's JSON with JS Number.
export async function openRunner(bytes) {
    const capacity = 1024 * 1024;
    const decoder = new TextDecoder("utf-8", { fatal: true });
    const encoder = new TextEncoder();
    let sink;
    const { instance } = await WebAssembly.instantiate(bytes, { env: {
        simweft_sample(ptr, len) {
            if (!sink || !len || (len >>> 0) > capacity) return 0;
            // Growth may have invalidated earlier views of memory.
            const line = decoder.decode(new Uint8Array(api.memory.buffer, ptr >>> 0, len));
            const accepted = sink(line);
            if (accepted?.then) throw Error("a sample writer must be synchronous");
            return accepted === false ? 0 : 1;
        },
    } });
    const api = instance.exports;
    api.__wasm_call_ctors?.();
    const out = api.blood_alloc(capacity, 16) >>> 0;
    if (!out) throw Error("WASM output allocation failed");

    function call(request, onSample) {
        if (sink) throw Error("cannot reenter a sampling run");
        let n;
        if (request.length === 0) {
            n = api.experiment_models(out, capacity) >>> 0;
        } else {
            const [index, root, count, steps, id, text, schedule] = request;
            const params = encoder.encode(text);
            const plan = schedule === undefined ? null : encoder.encode(schedule);
            if (plan && typeof onSample !== "function") throw Error("missing sample writer");
            const size = params.length + (plan?.length ?? 0);
            const input = api.blood_alloc(size, 16) >>> 0;
            if (!input) throw Error("WASM parameter allocation failed");
            try {
                const data = new Uint8Array(api.memory.buffer, input, size);
                data.set(params);
                const args = [index, BigInt(root), BigInt(count), BigInt(steps),
                    BigInt(id), input, params.length];
                if (plan) {
                    data.set(plan, params.length);
                    sink = onSample;
                    n = api.experiment_observed(...args, input + params.length, plan.length, out, capacity) >>> 0;
                } else {
                    n = api.experiment(...args, out, capacity) >>> 0;
                }
            } finally {
                sink = undefined;
                api.blood_free(input, size);
            }
        }
        if (!n || n > capacity) throw Error("invalid runner request, interrupted writer or reply exceeds 1 MiB");
        return decoder.decode(new Uint8Array(api.memory.buffer, out, n));
    }
    return { call, close: () => api.blood_free(out, capacity) };
}
