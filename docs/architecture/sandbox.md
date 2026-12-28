# Local sandbox

Use the sandbox to check a calculation, try a code block or explore a copy of a job comparison. A run uses your device. It never submits a job, calls a model, indexes a note or changes an approval.

![Threadkeep running a synthetic signal through a moving average with the Python source and chart side by side](../assets/sandbox-light.png)

## Open it

- **Browser** — [Open the standalone editor](https://rafifmalikdzaki.github.io/Threadkeep/sandbox/) or [download the offline ZIP](https://rafifmalikdzaki.github.io/Threadkeep/Threadkeep-Sandbox.zip). GitHub Pages serves the app, fonts and interpreters. Scripts and inputs stay in the tab. Save a project to keep your work.
- **Desktop** — Choose **Sandbox** in the sidebar, or **Open sandbox offline** on the connection screen. **Back to workspace** stops active execution and returns to the same job or chat, including unsent text.
- **Chat** — Choose **Open in Sandbox** on a fenced Python or JavaScript example. Only that block's text is copied. Read it before pressing **Run**.
- **Job** — Choose **Explore in Sandbox** on a comparable result. The input contains only the baseline score, candidate score and reporting threshold as decimal strings. The example computes the drop with `Decimal` and checks whether it meets or exceeds the threshold. The original comparison and review stay in the workspace.
- **Standalone** — With Bash, Bun and Python 3 installed, run `./scripts/sandbox` from the repository. Open the printed loopback URL, normally [127.0.0.1:1421](http://127.0.0.1:1421/). Use `--port 0` to choose a free port. Press Ctrl+C in the terminal to stop the server.

The standalone launcher builds only the sandbox. Dependency installation can require a network connection. To prepare a copy for an offline machine, choose a new output path and run the following command.

```bash
./scripts/sandbox --package Threadkeep-Sandbox.zip
```

Extract the entire ZIP and run `python3 run.py` inside the extracted folder, or `py run.py` on Windows. Open the printed URL. Keep the terminal open while you work. The archive includes both interpreters, fonts, dependency notices and a Python standard-library server. It requires no package installation, Docker, database, API or credentials. Opening the HTML directly from disk can prevent module workers from loading.

## Try an experiment

The [product page](https://rafifmalikdzaki.github.io/Threadkeep/) links to the [score comparison](https://rafifmalikdzaki.github.io/Threadkeep/sandbox/#comparison), [memory precision](https://rafifmalikdzaki.github.io/Threadkeep/sandbox/#retrieval), [retry schedules](https://rafifmalikdzaki.github.io/Threadkeep/sandbox/#backoff) and [queue simulation](https://rafifmalikdzaki.github.io/Threadkeep/sandbox/#queue/4). These links select bundled drafts in a new tab. Press **Run** to execute one. The queue link can also set a worker count from 1 to 8. A link cannot supply source code or arbitrary JSON.

1. Open **Signal smoothing**. Its 96 readings are synthetic. Choose **data.json**, change `window` from `6` to `12`, then press Ctrl+Enter or ⌘+Enter.
2. Move over the chart or focus it and use the arrow keys. Click a series to hide it. **Table** shows the original rows with sortable columns. **JSON** shows the result in its original order. On narrow screens, choose **Output**.
3. Open an earlier run in **Run history**. Inspect the output, code or input. **Restore as copy** opens a new, unexecuted script and leaves the current draft intact.
4. Use **Save → Project** or Ctrl/⌘+S to download the current script and input together. Reopen a `.threadkeep.json` project, `.py` script or `.js` script with the folder button. Use **Import JSON data** in the **data.json** tab for a plain input file. **Download result** saves just the returned value.

**Memory precision** uses counts from the [published synthetic retrieval cases](../../site/assets/retrieval-v18.json). It recalculates precision from hits and irrelevant matches. It has no connection to a live Mem0 store. **Retry schedules** and **Queue simulation** calculate local JavaScript examples without scheduling any work.

![Threadkeep in dark mode calculating chat and job precision from the synthetic retrieval cases](../assets/sandbox-dark.png)

## Write a script

[CodeMirror](https://codemirror.net/) provides language-aware editing, search and undo. Choose the language at the bottom left. Ctrl/⌘+F searches the active editor. Press Escape then Tab to move focus out. The editor and the JSON input have separate undo histories.

Each execution sees a fresh copy of `data.json` as `data`. Print messages with `print()` or `console.log()`. End with an expression to return a value. For example, set the input to `{"samples":[8,5,9]}` and run either of these scripts.

```python
values = data["samples"]
print("Peak", max(values))
[{"Index": i, "Value": v} for i, v in enumerate(values)]
```

```javascript
const values = data.samples;
console.log("Peak", Math.max(...values));
values.map((Value, Index) => ({ Index, Value }));
```

A flat list or consistent records with up to 32 scalar columns produce a table. Charts accept 2–512 rows and one to four fully numeric series. The first column labels equally spaced rows. A single column gets an index. Use the table or JSON for exact values and irregular sample intervals. Keep large identifiers and exact decimal inputs in quotes.

## Execution and privacy

The [runner](../../apps/desktop/src/sandbox/run.ts) creates a dedicated worker for each run, transfers only the language, source and JSON input, and terminates the worker after completion, cancellation or timeout. [Monty](https://pydantic.dev/docs/monty/concepts/security/architecture/) runs a subset of Python and its standard library. [QuickJS](https://github.com/justjake/quickjs-emscripten) runs synchronous JavaScript. Both use bundled WebAssembly. There is no shell, package installer, browser DOM, guest network interface, filesystem mount or Threadkeep tool bridge. Only the built-in starter runs on first entry. Choosing an example explicitly runs that bundled example. Imports and restored copies wait for **Run**.

| Limit | Behavior |
|---|---|
| Runtime | 20 seconds to initialize, then 3 seconds to execute. Elapsed time includes startup. **Stop** ends the run. |
| Guest allocation | 16 MiB per interpreter. The browser, worker, WebAssembly module and serialization buffers use additional memory. |
| Source and input | 32 KiB of source and 64 KiB of JSON, measured in UTF-8. |
| Output | 48 KiB of combined console text and serialized result. Results render as text, tables or plots. |
| JSON structure | Up to 8,192 values and 24 levels of nesting. |
| Session | Up to 12 scripts and the latest 20 runs. Closing a script removes its snapshots. |

**Save a project before reloading, closing or switching accounts.** Drafts and history live in the window. Only the appearance preference is stored by the sandbox. A saved project contains code and input in plain text. Use the normal file picker or browser download controls to save it. No run history or credentials are added.

In the connected desktop, ordinary job updates and workspace polling can continue in the background. The standalone version serves local assets on loopback and accepts no uploads. Treat script output as unverified. This design is for local experimentation. Hosting mutually untrusted tenants or running arbitrary native code requires separate isolation and resource controls. See the [Monty threat model](https://pydantic.dev/docs/monty/concepts/security/threat-model/) for interpreter-specific assumptions.
