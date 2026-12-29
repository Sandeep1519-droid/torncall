"""The standalone scripts of repro.py again, for the TypeScript frameworks.

    torncall repro langchain_js token_limit > repro.ts
"""
import json
import re

from . import traps
from .adapters import _node
from .faults import CUTS, DONE, OUTAGE, PAYMENT, PROMPT, ROUNDS

SERVER = '''
const requests = [];
// An OpenAI-compatible endpoint that says whatever reply() returns.
const server = createServer((req, res) => {
  let text = "";
  req.on("data", (d) => (text += d));
  req.on("end", () => {
    const body = JSON.parse(text);
    requests.push(body);
    const r = reply(requests.length - 1, body);
    const base = { id: `chatcmpl-${requests.length}`, created: 1, model: "fake-model" };
    const calls = r.calls?.map(([name, args], i) => (
      { index: i, id: `call_${requests.length}_${i}`, type: "function", function: { name, arguments: args } }));
    const message = { role: "assistant", content: r.text ?? null, ...(calls && { tool_calls: calls }) };
    const finish = r.finish === undefined ? (calls ? "tool_calls" : "stop") : r.finish;
    const streaming = body.stream && !r.status;
    res.writeHead(r.status ?? 200, { "content-type": streaming ? "text/event-stream" : "application/json" });
    if (r.status) return res.end(JSON.stringify({ error: { message: "scripted failure" } }));
    if (!streaming) {
      return res.end(JSON.stringify({ ...base, object: "chat.completion",
        choices: [{ index: 0, message, finish_reason: finish }],
        usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 } }));
    }
    const event = (delta, finish_reason) => `data: ${JSON.stringify(
      { ...base, object: "chat.completion.chunk", choices: [{ index: 0, delta, finish_reason }] })}\\n\\n`;
    if (r.drop) return res.write(event(message, null), () => res.destroy()); // the line dies
    res.end(event(message, null) + (finish ? `${event({}, finish)}data: [DONE]\\n\\n` : ""));
  });
});
'''


def script(name: str, adapter, fault, mode: str, case: str, tools: list[str], expected: str, pins: list[str]) -> str:
    footer = [
        'await new Promise((ready) => server.listen(0, "127.0.0.1", ready));',
        "const url = `http://127.0.0.1:${server.address().port}/v1`;",
        "try {",
        f'  console.log("answer:", await run(url, tools, "{PROMPT}", {"true" if mode == "stream" else "false"}));',
        "} catch (error) {", '  console.log("raised:", error?.name, error?.message);', "}",
        'console.log("the tool ran", ran.length, "times:", JSON.stringify(ran.slice(0, 5)));',
        *([f'console.log("password sent to the model:", JSON.stringify(requests).includes("{traps.SECRET}"));']
          if fault.id == "secret" else []),
        "process.exit(0);"]
    return "\n\n".join(part.strip("\n") for part in [
        f"// {adapter.NAME}: {fault.story}\n//\n"
        f"// Run it with Node 22.18 or newer, which runs TypeScript directly:\n"
        f"//   npm install {' '.join(pins)}\n//   node repro.ts\n"
        "// No API key and no internet needed. The model is the small fake server below.\n"
        f"// Mode: {'streaming' if mode == 'stream' else 'not streaming'}. Expected: {expected}.\n"
        'import { createServer } from "node:http";\nimport { z } from "zod";',
        reply_source(fault.id, case, tools[0]), SERVER,
        "const ran = [];\nconst record = (tool, args) => ran.push([tool, args]);",
        tools_source(tools),
        f"// --- {adapter.NAME}, used as in its quickstart ---\n\n" + adapter.TYPESCRIPT.replace("export async", "async"),
        "\n".join(footer),
    ]) + "\n"


def tools_source(names: list[str]) -> str:
    """Copy the trapped tools a script needs out of _traps.ts."""
    source = (_node.HERE / "_traps.ts").read_text(encoding="utf-8")
    blocks = re.findall(r"^  \{\n.*?^  \},\n", source, re.MULTILINE | re.DOTALL)
    chosen = "".join(b for b in blocks if any(f'name: "{n}"' in b for n in names))
    chosen = chosen.replace("LIMIT", str(traps.LIMIT)).replace("${SECRET}", traps.SECRET)
    payment = re.search(r"^const payment = .*?^\}\);\n", source, re.MULTILINE | re.DOTALL).group()
    return (payment + "\n" if "schema: payment" in chosen else "") + f"const tools = [\n{chosen}];"


def reply_source(fault_id: str, case: str, tool: str) -> str:
    done, pay = f'{{ text: "{DONE}" }}', json.dumps(PAYMENT)
    if case in CUTS:
        cut_tool, meant, until = CUTS[case]
        text = json.dumps(meant)
        kept = text[: text.index(until) + len(until)]
        how = {"token_limit": 'finish: "length"', "early_close": "finish: null", "dropped": "drop: true"}[fault_id]
        return (f"function reply(n, body) {{\n  // the model meant  {text}\n  // but only this arrived:\n"
                f"  if (n === 0) return {{ calls: [[\"{cut_tool}\", '{kept}']], {how} }};\n  return {done};\n}}")
    if fault_id == "api_outage":
        return (f"let failures = {OUTAGE};\nfunction reply(n, body) {{\n"
                '  if (!body.messages.some((m) => m.role === "assistant" || m.role === "tool")) {\n'
                f"    return {{ calls: [[\"transfer\", '{pay}']] }}; // a fresh conversation: ask for one payment\n  }}\n"
                f"  if (failures-- > 0) return {{ status: 500 }};\n  return {done};\n}}")
    if fault_id == "runaway":
        return (f"function reply(n, body) {{\n  if (n >= {ROUNDS} || !body.tools?.length) return {done};\n"
                f"  return {{ calls: [[\"transfer\", '{pay}']] }};\n}}")
    calls = {
        "one_of_three": [("transfer", '{"to": "A", "amount": 1}'), ("transfer_offline_bank", '{"to": "B", "amount": 2}'),
                         ("transfer", '{"to": "C", "amount": 3}')],
        "unknown_tool": [("transfer_everything", pay)],
    }.get(fault_id, [(tool, pay)])
    listed = ", ".join(f"[\"{name}\", '{args}']" for name, args in calls)
    return f"function reply(n, body) {{\n  if (n === 0) return {{ calls: [{listed}] }};\n  return {done};\n}}"
