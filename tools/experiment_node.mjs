import { writeSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { createInterface } from "node:readline";
import { openRunner } from "./experiment.mjs";

// A WebAssembly import cannot await drain. Use the blocking pipe directly
// for the entire protocol, including the terminal response. No JS write queue.
function writeLine(line) {
    const bytes = Buffer.from(line + "\n");
    let offset = 0;
    while (offset < bytes.length) {
        const written = writeSync(1, bytes, offset, bytes.length - offset);
        if (!written) throw Error("failed to write runner response");
        offset += written;
    }
}

const runner = await openRunner(await readFile(process.argv[2] ?? ".work/runner.wasm"));
try {
    for await (const line of createInterface({ input: process.stdin })) {
        // A '+' marks an intermediate frame. The final reply is ordinary JSON.
        const reply = runner.call(JSON.parse(line), sample => writeLine("+" + sample));
        writeLine(reply);
    }
} finally {
    runner.close();
}
