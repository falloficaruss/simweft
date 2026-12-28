import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { createInterface } from "node:readline";
import { openRunner } from "./experiment.mjs";

const runner = await openRunner(await readFile(process.argv[2] ?? ".work/runner.wasm"));
try {
    for await (const line of createInterface({ input: process.stdin })) {
        const reply = runner.call(JSON.parse(line));
        if (!process.stdout.write(reply + "\n")) await once(process.stdout, "drain");
    }
} finally {
    runner.close();
}
