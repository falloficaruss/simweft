import { readFileSync, writeFileSync } from "node:fs";
import { runBatch } from "./module.mjs";

const requests = JSON.parse(readFileSync(0, "utf8"));
await runBatch(readFileSync(".work/lab.wasm"), requests, bytes => writeFileSync(1, bytes));
