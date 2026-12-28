import { readFileSync, writeFileSync } from "node:fs";
import { runBatch } from "./module.mjs";

const requests = JSON.parse(readFileSync(0, "utf8"));
await runBatch(readFileSync(process.argv[2] ?? ".work/lab.wasm"), requests, bytes => writeFileSync(1, bytes));
