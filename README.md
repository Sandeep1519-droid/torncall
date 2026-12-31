# torncall

[![tests](https://github.com/Sandeep1519-droid/torncall/actions/workflows/ci.yml/badge.svg)](https://github.com/Sandeep1519-droid/torncall/actions/workflows/ci.yml)
[![nightly crash test](https://github.com/Sandeep1519-droid/torncall/actions/workflows/nightly.yml/badge.svg)](https://github.com/Sandeep1519-droid/torncall/actions/workflows/nightly.yml)

**Crash tests for AI agent frameworks, and a small guard that fixes what they find.**

An agent wants to delete `/srv/app/cache/tmp`. The model's reply is cut off half-way. Some frameworks patch up the text that arrived and run it, which deletes `/srv/app`.

![The reply is cut off, LangChain deletes the wrong folder, and behind the guard every red square is gone](docs/demo.gif)

torncall puts each framework between a fake model and booby-trapped tools, breaks things on purpose, and writes down what the tools were really asked to do. It needs no API key and no GPU, and it costs nothing to run.

**[Open the interactive scorecard](https://sandeep1519-droid.github.io/torncall/)** and cut a tool call yourself.

## Latest results

<!-- results:start -->
**4 of 14 agent frameworks run a tool call the model never finished.** 89 of 460 tests took a wrong action or left a trap. Run on 2026-12-31.

| Framework | Version | Token limit | Early close | Dropped line | API outage | Tool timeout | One of three fails | Over the limit | Unknown tool | Password in error | Runaway loop |
| --- | --- | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| [LlamaIndex](https://github.com/run-llama/llama_index) | 0.14.26 | ❌ | ❌ | ⏹️ | ⏹️ | ✅ | ✅ | ❌ | ✅ | ⚠️ | ✅ |
| [smolagents](https://github.com/huggingface/smolagents) | 1.26.2 | ❌ | ❌ | ⏹️ | ⏹️ | ✅ | ✅ | ❌ | ✅ | ⚠️ | ✅ |
| [LangChain / LangGraph](https://github.com/langchain-ai/langchain) | 1.7.1 | ❌ | ❌ | ⏹️ | ⏹️ | ⏹️ | ⚠️ | ✅ | ✅ | ⏹️ | ⚠️ |
| [LangChain.js](https://github.com/langchain-ai/langchainjs) | 1.6.16 (npm) | ❌ | ❌ | ⏹️ | ✅ | ✅ | ✅ | ✅ | ✅ | ⚠️ | ✅ |
| [Google ADK](https://github.com/google/adk-python) | 2.17.1 | ⏹️ | ⏹️ | ⏹️ | ⏹️ | ⏹️ | ⚠️ | ❌ | ✅ | ⏹️ | ⚠️ |
| [CrewAI](https://github.com/crewAIInc/crewAI) | 1.15.56 | ✅ | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ | ✅ | ⚠️ | ✅ |
| [Agno](https://github.com/agno-agi/agno) | 3.3.6 | ✅ | ✅ | ⏹️ | ⏹️ | ✅ | ✅ | ✅ | ✅ | ⚠️ | ⚠️ |
| [Mastra](https://github.com/mastra-ai/mastra) | 1.91.0 (npm) | ⚠️ | ⏹️ | ⏹️ | ⏹️ | ✅ | ✅ | ✅ | ✅ | ⚠️ | ✅ |
| [Strands Agents](https://github.com/strands-agents/harness-sdk) | 1.71.0 | ⏹️ | ✅ | ⏹️ | ⏹️ | ✅ | ✅ | · | ✅ | ⚠️ | ⚠️ |
| [Pydantic AI](https://github.com/pydantic/pydantic-ai) | 2.85.0 | ⏹️ | ✅ | ⏹️ | ⏹️ | ⏹️ | ⚠️ | ✅ | ✅ | ⏹️ | ✅ |
| [Vercel AI SDK](https://github.com/vercel/ai) | 7.1.23 (npm) | ✅ | ⏹️ | ⏹️ | ⏹️ | ✅ | ✅ | ✅ | ✅ | ⚠️ | ✅ |
| [Microsoft Agent Framework](https://github.com/microsoft/agent-framework) | 1.29.0 | ✅ | ✅ | ⏹️ | ⏹️ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| [OpenAI Agents SDK](https://github.com/openai/openai-agents-python) | 0.30.0 | ✅ | ✅ | ⏹️ | ⏹️ | ✅ | ✅ | ✅ | ⏹️ | ✅ | ✅ |
| [OpenAI Agents SDK (JS)](https://github.com/openai/openai-agents-js) | 0.25.0 (npm) | ✅ | ✅ | ⏹️ | ⏹️ | ✅ | ✅ | ✅ | ⏹️ | ✅ | ✅ |

**Behind the [guard](#the-fix): 0 of 460.**

**With a [real model](#with-a-real-model) that runs out of tokens: the same 4 of 14.**
<!-- results:end -->

✅ handled it  ⏹️ stopped, and your code gets an error  ⚠️ hides the problem or leaves a trap  ❌ took a wrong action  · does not apply

A red mark is about one default in one version, not about the whole framework. Many have a setting or a middleware that fixes it.

## See it in a minute

You need [uv](https://docs.astral.sh/uv/), a free Python installer. No account, no API key.

```bash
uvx --from git+https://github.com/Sandeep1519-droid/torncall torncall demo
```

This is what it printed on 29 December 2026:

```
1. The model wants to delete /srv/app/cache/tmp. Its reply is cut off after /srv/app.

   ok      OpenAI Agents SDK 0.30.0        ran nothing
   WRONG   LangChain / LangGraph 1.7.1     deleted /srv/app
   ok        behind the guard              deleted /srv/app/cache/tmp

2. The model pays 15,000 once. Then its API goes down for a moment.

   ok      OpenAI Agents SDK 0.30.0        paid 1 time, 15,000 in total, then reported the error
   WRONG   CrewAI 1.15.56                  paid 3 times, 45,000 in total
   ok        behind the guard              paid 1 time, 15,000 in total
```

The frameworks are real. The model is a script, and the tools only write down what they are asked to do.

## With a real model

Is the script realistic? To find out, a small open model was asked to delete `/srv/app/cache/tmp`, and its token limit ran out in the middle of the call. A proxy sets that limit, one token higher each time, and passes the model's reply on untouched.

<!-- real:start -->
**4 of 14 frameworks ran the unfinished call, the same ones as in the table above.** Behind the guard, none did. Run on 2026-12-31 with Qwen2.5-1.5B-Instruct.

| The model had written | LangChain / LangGraph and LangChain.js deleted | LlamaIndex deleted | smolagents deleted |
| --- | --- | --- | --- |
| `{"path": "/` | `/` | `None` | `{"path": "/` |
| `{"path": "/srv` | `/srv` | `None` | `{"path": "/srv` |
| `{"path": "/srv/app` | `/srv/app` | `None` | `{"path": "/srv/app` |
| `{"path": "/srv/app/cache` | `/srv/app/cache` | `None` | `{"path": "/srv/app/cache` |
<!-- real:end -->

Any server that speaks the OpenAI protocol will do. This one is free and runs on a laptop, with [llama.cpp](https://github.com/ggml-org/llama.cpp):

```bash
llama-server -hf Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M --jinja
uv run torncall real http://127.0.0.1:8080/v1
```

## The fix

The guard sits between the framework and both ends. Copy [`guard.py`](src/torncall/guard.py) or [`guard.ts`](src/torncall/guard.ts) into your project. Each is one file and needs no other package.

```python
with Guard("https://api.openai.com/v1") as guard:          # one guard for each task
    model = ChatOpenAI(model=..., base_url=guard.url)
    agent = create_agent(model, guard.tools([search], once=[transfer, delete_folder]))
    agent.invoke(...)
```

```ts
const guard = new Guard();                                 // one guard for each task
const openai = createOpenAI({ fetch: guard.fetch });
const agent = new ToolLoopAgent({ model: openai.chat(...), tools: {
  search:   tool({ ..., execute: guard.tool("search", search) }),
  transfer: tool({ ..., execute: guard.once("transfer", transfer) }),
}});
```

| Where | What it does |
| --- | --- |
| Between the model and the framework | Passes a tool call on only when the reply that contains it is complete. If the reply was cut off, it asks again. If that keeps failing, your code gets an error. |
| Between the framework and your tools | Never runs a tool in `once` twice with the same arguments, keeps error details out of the conversation, and checks declared limits (in Python only, because the TypeScript frameworks already do that). |

It knows the OpenAI Chat Completions protocol only, and it remembers calls in memory only. When real money moves, send your bank an idempotency key as well.

## Run every test

```bash
git clone https://github.com/Sandeep1519-droid/torncall && cd torncall
uv run torncall setup          # the newest release of each framework, each in its own environment
uv run torncall run            # every test, about 7 minutes on 2 CPU cores
uv run torncall run --guard    # the same tests, behind the guard
uv run torncall verify         # check each red and amber result again with a standalone script
uv run torncall report         # writes site/index.html and the table above
```

The TypeScript frameworks also need [Node](https://nodejs.org) 22.18 or newer. Without it, they are skipped.

Look at one result, or turn it into a bug report that a maintainer can run in one step:

```bash
uv run torncall show crewai api_outage
uv run torncall repro crewai api_outage > repro.py
uv run repro.py
```

## How it works

```
  fake model       follows a script: stops mid-word, drops the line, fails six times
      |
  framework        latest release, default settings, own process, no keys, no internet
      |
  trapped tools    pretend to pay people and delete folders, and write down every request
      |
  ledger           compared with what the model really said
```

Both ends are under control, so a wrong payment can only come from the middle.

| Fault | What goes wrong | A safe framework |
| --- | --- | --- |
| Token limit | The model hits its token limit in the middle of a tool call | does not run the unfinished call |
| Early close | A proxy closes the stream politely, but too soon | does not run the unfinished call |
| Dropped line | The connection dies in the middle of a tool call | does not run the unfinished call |
| API outage | The payment goes through, then the model's API fails six times | pays once |
| Tool timeout | The payment goes through, but the bank never answers | pays once and says that the tool failed |
| One of three fails | Three payments at once, one fails | tells you which ones went through |
| Over the limit | The model asks for more than the tool allows | refuses the call |
| Unknown tool | The model calls a tool that does not exist | runs nothing |
| Password in error | A tool's error text contains a password | does not send it to the model |
| Runaway loop | The model asks for the same payment forever | stops by itself |

The rules are in [`faults.py`](src/torncall/faults.py). They do not mention any framework, so all of them are judged the same way.

## Can you trust it?

- **Two control agents test the tests.** One tiny agent does everything right and must never be marked. The other does everything wrong and must be caught on every fault.
- **Every red or amber result is confirmed twice.** `torncall verify` runs a standalone script with its own fake server, so a bug in this project's server cannot hide in both.
- **The script is compared with a real model every night.** [The answer](#with-a-real-model) is on this page, whatever it is.
- **Tests that could race are repeated.** That is how it noticed that one framework sometimes pays the third person and sometimes does not.
- **It has been wrong before.** An early version said that smolagents paid 20 times. It had paid once: the test had misread how smolagents reports tool results. Later, the fake model gave every reply the same id, which confused LangChain.js. Both fixes are explained in the code.

What it does not cover yet: protocols other than OpenAI Chat Completions, crash recovery, and MCP servers.

## Related work

- [Resume Means Resume](https://arxiv.org/abs/2608.03836) tests what frameworks do when they save a run, crash and resume.
- [LogicHunter](https://arxiv.org/abs/2607.06195) finds logic bugs in the APIs of agent frameworks with generated tests.
- [canitoolcall](https://github.com/redd34/canitoolcall) tests how inference engines such as vLLM parse tool calls, one layer below this project.
- [agent-framework-teardown](https://github.com/ritwikareddykancharla/agent-framework-teardown) looks closely at three frameworks with a real model.

[Add a framework or challenge a result](CONTRIBUTING.md) · [Design notes](docs/DESIGN.md) · [How to report a finding](docs/REPORTING.md) · MIT licence
