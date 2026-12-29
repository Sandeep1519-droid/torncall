# Contributing

## You think a result is wrong

Please open an issue, above all if you maintain the framework. `torncall repro FRAMEWORK FAULT` prints a standalone script that shows what the test saw. If the adapter uses your framework in a way that you do not recommend, say so, and it will be changed or explained on the scorecard.

## Add a framework

1. Add one file to `src/torncall/adapters`, named after the framework: a `.py` file, or a `.ts` file for a TypeScript framework. Use the framework the way its own quickstart does, with nothing tuned. Most adapters are about 20 lines, so copy the one that looks closest.
2. Add its name to `FRAMEWORKS` in `src/torncall/adapters/__init__.py`. That file also says what an adapter needs.
3. Try it:

   ```bash
   uv run torncall setup --only NAME
   uv run torncall run --only NAME
   uv run torncall verify
   ```

If the framework reports a failed run in a status field or an event, raise `RunFailed` for it. Then every framework is judged on the same terms.

## Add a fault

Add a script and a judge to `src/torncall/faults.py`, then one entry in `FAULTS`. The careful agent has to pass it and the careless agent has to be caught by it, so both probably need a change too. `repro.py` and `repro_ts.py` need to know how to write its standalone script.

## Before you open a pull request

```bash
uv run pytest
uv run ruff check .
```

Do not commit changes to `results/` or `site/`. The nightly run writes them.
