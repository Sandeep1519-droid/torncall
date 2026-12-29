# Design notes

The decisions behind torncall, and what each one costs.

**Fake the network, not the SDK.** The fake model is a real HTTP server. Mocking the OpenAI client would be easier, but the bugs live in how a framework reads a broken stream, and a mock would hide exactly that. Cost: about 150 lines of server code.

**Control both ends.** The model is a script and the tools only write to a ledger. If the ledger does not match the script, the framework is the only thing left to blame. No judgement by another model is needed, so there is nothing to calibrate.

**Every reply gets its own id.** The first version of the fake model gave them all the same one. LangChain.js merges messages that share an id, so it lost the second reply, and the test nearly blamed it for that. A fake has to be boring in every way that is not the test.

**Check the script against a real model.** A fake is only useful if the real thing would do the same. So one test asks a small open model, on the same free machine, and lets its token limit run out in the middle of the call. Its server sends the unfinished call in the same form as the fake one does, and the same frameworks run it. Cost: about ten minutes each night.

**Test defaults.** Each adapter copies the framework's own quickstart. Most people ship defaults, and a tuned adapter would start an argument about whose tuning is fair. Cost: a framework with a good opt-in setting still gets a red mark, so the page says that a mark is about a default.

**Four verdicts, not two.** "Stopped with an error" is not a failure, but it is not the same as recovering, and "nothing went wrong this time" is not the same as safe. Pass and fail alone would hide both.

**One environment and one process per test.** The frameworks need different versions of the same packages, some leave threads running, and some keep state in memory. A fresh process makes each result independent. Cost: most of the running time is imports.

**No keys and no internet.** Each process gets an empty home folder and a dead proxy. A wrong address cannot reach a paid API, and telemetry goes nowhere.

**The nightly job is split in two.** One job installs and runs other people's newest code and may only read. A second job, which runs none of that code, may write to the repository. A bad release on PyPI cannot reach a token that could change this project.

**Standard library only in the core.** The worker is loaded inside ten different environments. Any dependency would sooner or later clash with one of them.

**One rulebook for two languages.** The TypeScript adapters run in Node, but the fake model, the judges and the scorecard stay in Python. Node only writes the ledger and the outcome to a file. A test checks that both languages have the same traps.

**Repeat what could race.** The script is deterministic, but a framework may race itself when it runs tools in parallel. The test with three calls runs six times per mode and reports every outcome it saw.

## The guard

**A proxy in Python, a fetch function in TypeScript.** Python frameworks reach the model through different HTTP libraries, but all of them accept a base URL. TypeScript frameworks all use `fetch`. Each guard sits at the one place that every framework in its language shares.

**Hold back tool calls, not text.** People watch text arrive, so it goes through at once. A tool call is of no use before it is complete, so waiting for the end costs nothing.

**A cut-off reply is asked for again, then becomes an error.** If nothing has been passed on yet, the guard can ask again without anyone noticing. If some text is already out, it breaks the connection instead, because that is the one failure that every framework on the scorecard handles.

**422, not 500.** When the guard gives up, it answers with a status that client libraries do not retry. Otherwise every retry of the client would start all of the guard's retries again.

**You say which tools run once.** Reading the same file twice is normal, and paying the same bill twice is not. The guard cannot know the difference, so you list the tools that change something.

**One guard for each task.** The same payment may be right in two different tasks. A guard that remembered everything forever would block the second one.
