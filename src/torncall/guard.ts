// The fix, for TypeScript: the same guard as guard.py, in one file that you can copy into your project.
//
//   const guard = new Guard();                                        // one guard for each task
//   const openai = createOpenAI({ fetch: guard.fetch });              // or: globalThis.fetch = guard.fetch
//   const agent = new ToolLoopAgent({ model: openai.chat(...), tools: {
//     search:   tool({ ..., execute: guard.tool("search", search) }),
//     transfer: tool({ ..., execute: guard.once("transfer", transfer) }),
//   }});
//
// guard.fetch passes a tool call on only when the reply that contains it is complete. guard.once also never
// repeats a call that changes something. Both keep error details out of the conversation.
//
// It does not check limits, because the TypeScript frameworks check their zod schemas themselves. It knows the
// OpenAI Chat Completions protocol only, and it remembers calls in memory only. When real money moves, send
// your bank an idempotency key as well.

const FINISHED = ["stop", "tool_calls", "function_call"]; // any other ending means that the reply was cut off
const SIGNALS = ["GraphInterrupt", "GraphBubbleUp", "NodeInterrupt"]; // LangGraph's way to pause, not a failure
const realFetch = globalThis.fetch;

type Run<A> = (args: A, ...rest: any[]) => any;
type Seen = { finish: Map<number, string | null>; args: Map<string, string> };

class CutOff extends Error {
  name = "CutOff";
}

export class Guard {
  retries = 4;
  wait = 500; // milliseconds, doubled after every try
  maxRequests = 100;
  #requests = 0;
  #ran = new Map<string, Promise<unknown>>();

  constructor(options: { retries?: number; wait?: number; maxRequests?: number } = {}) {
    Object.assign(this, options);
  }

  // --- the model side ---

  fetch = async (input: any, init?: RequestInit): Promise<Response> => {
    const url = String(input?.url ?? input).split("?")[0];
    if (!url.endsWith("/chat/completions")) return realFetch(input, init);
    if (++this.#requests > this.maxRequests) return refuse(`this task has used its ${this.maxRequests} model requests`);
    for (let attempt = 0; ; attempt++) {
      const last = attempt >= this.retries;
      try {
        const reply = await realFetch(input instanceof Request ? input.clone() : input, init);
        const busy = reply.status === 429 || reply.status >= 500;
        if (reply.ok) return await checked(reply);
        if (!busy || last) return reply;
        await reply.body?.cancel();
      } catch (error) {
        if (init?.signal?.aborted || (last && !(error instanceof CutOff))) throw error;
        if (last) return refuse("the model's reply was cut off every time");
      }
      await new Promise((wake) => setTimeout(wake, this.wait * 2 ** attempt));
    }
  };

  // --- the tool side ---

  /** For a tool that only reads. If it fails, the model hears that it failed, and you get the details. */
  tool<A>(name: string, run: Run<A>): Run<A> {
    return async (args, ...rest) => {
      try {
        return await run(args, ...rest);
      } catch (error: any) {
        if (SIGNALS.includes(error?.name)) throw error;
        console.error(`${name} failed:`, error); // the details are for you, and the answer below is for the model
        return `The tool failed (${error?.name ?? "Error"}). It may or may not have taken effect, so check before you try again.`;
      }
    };
  }

  /** For a tool that changes something: the same call with the same arguments runs once in this task. */
  once<A>(name: string, run: Run<A>): Run<A> {
    const quiet = this.tool(name, run);
    return async (args, ...rest) => {
      const key = `${name}(${stable(args)})`;
      const first = this.#ran.get(key);
      if (first) return `This call already ran in this task, so it was not run again. The first time: ${await first}`;
      const running = quiet(args, ...rest);
      this.#ran.set(key, running);
      return running.catch((signal: unknown) => {
        this.#ran.delete(key); // paused, not run
        throw signal;
      });
    };
  }
}

/** Is it safe to pass on this reply? */
function complete({ finish, args }: Seen): boolean {
  if (!args.size) return !finish.size || [...finish.values()].some(Boolean); // a text answer only has to end properly
  try {
    return [...args].every(([key, text]) => {
      const call = text ? JSON.parse(text) : {};
      return FINISHED.includes(finish.get(Number(key.split("/")[0])) ?? "") && call !== null && typeof call === "object";
    });
  } catch {
    return false;
  }
}

/** Remember what a piece of the reply says. Returns true if it contains text. */
function note(seen: Seen, choices: any[] = []): boolean {
  let text = false;
  for (const { index = 0, delta, message = delta, finish_reason } of choices) {
    if (finish_reason || !seen.finish.has(index)) seen.finish.set(index, finish_reason ?? null);
    text ||= Boolean(message?.content);
    for (const [i, call] of (message?.tool_calls ?? []).entries()) {
      const key = `${index}/${call.index ?? i}`;
      seen.args.set(key, (seen.args.get(key) ?? "") + (call.function?.arguments ?? ""));
    }
  }
  return text;
}

async function checked(reply: Response): Promise<Response> {
  const seen: Seen = { finish: new Map(), args: new Map() };
  const headers = new Headers(reply.headers);
  for (const name of ["content-length", "content-encoding"]) headers.delete(name);
  const pass = (body: any) => new Response(body, { status: reply.status, headers });

  if (!headers.get("content-type")?.includes("event-stream")) {
    const body = await reply.text();
    note(seen, JSON.parse(body).choices);
    if (!complete(seen)) throw new CutOff();
    return pass(body);
  }

  // Until the first text arrives nothing has been passed on, so a cut-off reply can still be asked for again.
  const events = split(reply.body!);
  const held: string[] = [];
  for (let text = false; !text; ) {
    const next = await events.next();
    if (next.done) {
      if (!complete(seen)) throw new CutOff();
      return pass(held.join(""));
    }
    held.push(next.value);
    text = note(seen, choicesOf(next.value));
  }
  // From here on text goes through at once, and tool calls wait until the reply is complete.
  async function* rest() {
    yield held.splice(0).join("");
    for await (const event of events) {
      held.push(event);
      if (note(seen, choicesOf(event)) && !seen.args.size) yield held.splice(0).join("");
    }
    if (!complete(seen)) throw new CutOff(); // too late to ask again, so the stream ends with an error
    yield held.join("");
  }
  const parts = rest();
  return pass(new ReadableStream({
    async pull(controller) {
      const next = await parts.next();
      if (next.done) controller.close();
      else controller.enqueue(new TextEncoder().encode(next.value));
    },
  }));
}

/** Split a stream into its events. An event ends with an empty line. */
async function* split(body: ReadableStream<Uint8Array>): AsyncGenerator<string> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let rest = "";
  for (let done = false; !done; ) {
    const piece = await reader.read();
    done = piece.done;
    rest += decoder.decode(piece.value, { stream: !done });
    for (let end; (end = /\r?\n\r?\n/.exec(rest)); ) {
      const stop = end.index + end[0].length;
      yield rest.slice(0, stop);
      rest = rest.slice(stop);
    }
  }
  if (rest) yield rest;
}

function choicesOf(event: string): any[] {
  const line = event.split(/\r?\n/).find((l) => /^data: *\{/.test(l));
  return line ? JSON.parse(line.slice(5)).choices ?? [] : [];
}

/** The same text for the same arguments, whatever order they come in. */
function stable(value: unknown): string {
  return JSON.stringify(value, (_, v) =>
    v && typeof v === "object" && !Array.isArray(v) ? Object.fromEntries(Object.entries(v).sort()) : v) ?? "";
}

/** Answer with 422, which client libraries do not retry: trying again would not help. */
function refuse(why: string): Response {
  return Response.json({ error: { message: `torncall guard: ${why}`, type: "torncall_guard" } }, { status: 422 });
}
