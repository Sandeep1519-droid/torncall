// Runs one test of a TypeScript framework:  node _host.ts ADAPTER URL PROMPT stream|whole RESULT_FILE [guard]
import { writeFileSync } from "node:fs";
import { tools } from "./_traps.ts";
import { Guard } from "./guard.ts";

const [adapter, url, prompt, mode, file, guarded] = process.argv.slice(2);

if (guarded) {
  const guard = new Guard({ wait: 10 });
  globalThis.fetch = guard.fetch;
  for (const tool of tools) tool.run = guard.once(tool.name, tool.run);
}

function finish(outcome: string, detail: string) {
  writeFileSync(file, JSON.stringify({ outcome, detail }));
  process.exit(0);
}
const raised = (error) => finish("raised", `${error?.name ?? "Error"}: ${error?.message ?? error}`);
process.on("unhandledRejection", raised); // Node would end your program here
process.on("uncaughtException", raised);

try {
  const { run } = await import(`./${adapter}.ts`);
  finish("answered", String(await run(url, tools, prompt, mode === "stream")));
} catch (error) {
  raised(error);
}
