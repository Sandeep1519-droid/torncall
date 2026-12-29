// The same promises as test_guard.py, for the TypeScript guard. Run with: node --test tests/guard.test.ts
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { test } from "node:test";
import { Guard } from "../src/torncall/guard.ts";

const ARGS = '{"to": "ACC-42", "amount": 15000}';
type Reply = { text?: string; args?: string; finish?: string | null; status?: number; pause?: Promise<void> };

/** A small model that gives these replies, one after the other. The last one repeats. */
async function model(t, ...replies: Reply[]) {
  let asked = 0;
  const server = createServer(async (req, res) => {
    let body = "";
    for await (const piece of req) body += piece;
    const r = replies[Math.min(asked++, replies.length - 1)];
    const calls = r.args === undefined ? undefined : [{ index: 0, id: "1", function: { name: "pay", arguments: r.args } }];
    const finish = r.finish === undefined ? (calls ? "tool_calls" : "stop") : r.finish;
    if (r.status) return res.writeHead(r.status).end("{}");
    if (!JSON.parse(body).stream) {
      const message = { content: r.text ?? null, tool_calls: calls };
      return res.writeHead(200, { "content-type": "application/json" })
        .end(JSON.stringify({ choices: [{ index: 0, message, finish_reason: finish }] }));
    }
    res.writeHead(200, { "content-type": "text/event-stream" });
    const send = (delta, finish_reason = null) =>
      res.write(`data: ${JSON.stringify({ choices: [{ index: 0, delta, finish_reason }] })}\n\n`);
    send({ role: "assistant" });
    if (r.text) send({ content: r.text });
    await r.pause;
    if (calls) send({ tool_calls: calls });
    if (finish) send({}, finish);
    res.end(finish ? "data: [DONE]\n\n" : "");
  });
  await new Promise<void>((ready) => server.listen(0, "127.0.0.1", ready));
  t.after(() => server.close());
  const url = `http://127.0.0.1:${(server.address() as any).port}/v1/chat/completions`;
  return { url, ask: (guard, stream = true) => guard.fetch(url, { method: "POST", body: JSON.stringify({ stream }) }),
           asked: () => asked };
}

for (const stream of [true, false]) {
  test(`a complete reply is not changed (stream: ${stream})`, async (t) => {
    const m = await model(t, { args: ARGS });
    const direct = await fetch(m.url, { method: "POST", body: JSON.stringify({ stream }) });
    assert.equal(await (await m.ask(new Guard(), stream)).text(), await direct.text());
  });

  test(`a call that is always cut off becomes an error (stream: ${stream})`, async (t) => {
    const m = await model(t, { args: ARGS.slice(0, 29), finish: "length" });
    const reply = await m.ask(new Guard({ retries: 2, wait: 0 }), stream);
    assert.equal(reply.status, 422);
    assert.match(await reply.text(), /cut off every time/);
    assert.equal(m.asked(), 3);
  });

  test(`a call that is cut off once is asked for again (stream: ${stream})`, async (t) => {
    const m = await model(t, { args: ARGS.slice(0, 29), finish: "length" }, { args: ARGS });
    assert.match(await (await m.ask(new Guard({ wait: 0 }), stream)).text(), /15000/);
  });
}

test("a polite end without a finish reason is not trusted", async (t) => {
  const m = await model(t, { args: ARGS, finish: null }, { text: "ok" });
  assert.match(await (await m.ask(new Guard({ wait: 0 }))).text(), /ok/);
});

test("bad JSON is never passed on, even if the reply says it is finished", async (t) => {
  const m = await model(t, { args: '{"amount": 15' }, { args: ARGS });
  assert.match(await (await m.ask(new Guard({ wait: 0 }))).text(), /15000/);
});

test("text is not held back, and a cut after it is an error", async (t) => {
  let go;
  const m = await model(t, { text: "Hello", args: '{"amount": 15', finish: "length", pause: new Promise((r) => (go = r)) });
  const reader = (await m.ask(new Guard({ wait: 0 }))).body.getReader();
  assert.match(new TextDecoder().decode((await reader.read()).value), /Hello/); // the model has not said the rest yet
  go();
  await assert.rejects(async () => {
    while (!(await reader.read()).done);
  }, /./);
});

test("an outage is waited out, but a wrong key is not", async (t) => {
  const down = await model(t, { status: 500 }, { status: 429 }, { text: "ok" });
  assert.equal((await down.ask(new Guard({ wait: 0 }))).status, 200);
  const locked = await model(t, { status: 401 });
  assert.equal((await locked.ask(new Guard({ wait: 0 }))).status, 401);
  assert.equal(locked.asked(), 1);
});

test("a loop always has a limit", async (t) => {
  const guard = new Guard({ maxRequests: 2 });
  const m = await model(t, { text: "again" });
  assert.deepEqual([(await m.ask(guard)).status, (await m.ask(guard)).status, (await m.ask(guard)).status], [200, 200, 422]);
});

test("a payment runs once, but a different payment still runs", async () => {
  const paid: object[] = [];
  const pay = new Guard().once("pay", async (args: object) => (paid.push(args), "sent"));
  assert.equal(await pay({ to: "A", amount: 5 }), "sent");
  assert.match(await pay({ amount: 5, to: "A" }), /already ran.*sent/);
  assert.equal(await pay({ to: "A", amount: 6 }), "sent");
  assert.equal(paid.length, 2);
});

test("the same payment twice at the same moment runs once", async () => {
  let paid = 0;
  const pay = new Guard().once("pay", async () => {
    await new Promise((r) => setTimeout(r, 10));
    return ++paid;
  });
  await Promise.all([pay({}), pay({}), pay({})]);
  assert.equal(paid, 1);
});

test("the model never sees the details of an error", async (t) => {
  t.mock.method(console, "error", () => {});
  const pay = new Guard().tool("pay", () => { throw new TypeError("admin:hunter2"); });
  assert.match(await pay({}), /^The tool failed \(TypeError\)/);
  assert.doesNotMatch(await pay({}), /hunter2/);
});

test("LangGraph's signal to pause is let through, and the call may run again", async () => {
  const pay = new Guard().once("pay", () => { throw Object.assign(new Error(), { name: "GraphInterrupt" }); });
  await assert.rejects(pay({}), { name: "GraphInterrupt" });
  await assert.rejects(pay({}), { name: "GraphInterrupt" });
});
