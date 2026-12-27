# PanReview

PanReview reviews a paper, proposal or thesis before somebody else does. A panel of language models reads it, argues about it and writes a report, and every finding quotes the passage it rests on. PanReview checks each quote against your document, so you can check the finding too.

It runs on your own machine. The models are yours: a coding agent you are already signed in to, or a model server you run or pay for.

## Install

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.9.2 or newer. It brings Python 3.12 along. The installation takes about 6 GB on Linux, most of it PyTorch, which reads PDFs.

```bash
uv tool install --python 3.12 panreview
panreview serve
```

Open the address it prints. The setup page takes you through connecting a model, choosing it for the panel, and adding your first document.

## Connect a model

| Source | What to do |
| --- | --- |
| Claude Code, Codex, GitHub Copilot, Antigravity | Install the program and sign in to it in a terminal. PanReview starts it over the [Agent Client Protocol](https://agentclientprotocol.com) and uses your own plan. |
| LM Studio, Ollama, vLLM or another local server | **Settings › Connections** finds servers on this machine and adds others by address. |
| A provider with an API key | Add its OpenAI-compatible address and the key in **Settings › Connections**. |

`panreview models` lists every model you can use, as a route such as `claude/sonnet` or `lm-studio/qwen3-8b`. One model can fill every seat; Settings can give single seats another one.

Another agent that speaks ACP can be added by hand in `settings.json` in the data folder (`panreview data` prints where that is):

```json
{"agents": [{"id": "opencode", "name": "OpenCode", "command": ["opencode", "acp"], "locality": "cloud"}]}
```

## Review something

In the web UI, choose **Add papers**, pick a program and upload the file. A program holds the criteria, the scale and the seats; the built-in ones cover a self-check, advisor feedback, conference papers, proposals and course assignments, and you can import a venue's own form. You can chair the review: it stops where you ask it to, and you decide what the panel argues about.

From a terminal:

```bash
panreview review paper.pdf --model claude/sonnet
panreview review paper.pdf --model claude/sonnet --related-work
```

PanReview reads PDF, Markdown, plain text and LaTeX. The report exports as Markdown or PDF.

Two more apps share the panel and the evidence checks. **Write** gives the findings you pick to a coding agent, which edits a copy of your manuscript; your file changes only when you keep an edit. **Decide** (`panreview decide`) weighs the options in a decision record.

## What leaves your machine

- A seat on a cloud model sends what it reads to that provider. A seat on your own server sends nothing outside. The start page of a review says where each seat runs.
- Looking up related work is off until you turn it on. You see the search terms first, and only those terms are sent.
- The server answers this machine only, and only with the token it prints at start.
- Your documents, runs and settings stay in one data folder: `~/.local/share/panreview` on Linux, `~/Library/Application Support/panreview` on macOS, `%LOCALAPPDATA%/panreview` on Windows. Deleting it deletes everything.

A panel of models is not a reviewer you can cite. It misses things and it can be wrong; the quotes are there so you can tell.

## Configure

Command-line options win over environment variables, which win over `~/.config/panreview/config.toml`:

```toml
host = "127.0.0.1"
port = 5002
data_root = "~/Documents/panreview-data"
```

`panreview serve --show-config` prints what is in effect. `PANREVIEW_HOME` or `--data-root` moves the data folder, and `LLM_BASE_URL` with `LLM_API_KEY` adds one model server without Settings. [`.env.example`](https://github.com/panmorphic/panreview/blob/main/.env.example) lists the optional search keys. Listening beyond this machine needs `--allow-remote`.

## Develop

```bash
git clone https://github.com/panmorphic/panreview && cd panreview
uv sync --locked
uv run panreview serve                                 # the app from this checkout
uv run --locked scripts/check.py                       # everything CI checks
uv run --locked scripts/ui.py dev                      # frontend with hot reload
uv run --locked scripts/gen_api.py                     # API types, after changing an endpoint
uv run --locked scripts/ui.py e2e                      # browser tests, after `ui.py build`
uv run --locked scripts/build_package.py               # wheel and sdist, with the UI inside
uv run --locked scripts/check_install.py               # installs both in empty environments
```

Node comes with the scripts; you do not install it. `panreview/` holds the kernel and `panreview/apps/` the apps, which use the kernel only through `panreview.sdk`. `ui/` is the Vue frontend.

## License

PanReview is source-available under the [Panmorphic License 1.0](https://github.com/panmorphic/panreview/blob/main/LICENSE), the Apache License 2.0 with additional conditions. It is free for individuals, for organizations with fewer than 100 people and less than 1,000,000 US dollars in yearly revenue, and for noncommercial research and teaching. Other use needs a separate license, and nobody may sell it.

Copyright 2026 Anthony Kougkas; see [NOTICE](https://github.com/panmorphic/panreview/blob/main/NOTICE). To cite PanReview, use **Cite this repository** on [GitHub](https://github.com/panmorphic/panreview). Questions: contact@pancode.dev
