# AFO

<img src="app/ui/logo.png" width="96" alt="AFO">

English · [Русский](README.md)

A local AI ecosystem for Windows: a **hub** that knows your projects, processes, terminals and models, and a **light
window** on Qt Quick (QML, drawn by the CPU — the graphics card stays with the models). VS Code, Claude Code and agents
connect to the hub. The window speaks English and Russian (Settings → Look → Язык · Language).

The map of the files and the working rules are in [TechDoc.md](TechDoc.md) (in Russian).

## Install

> **macOS.** [Version 0.1.19 for Mac was withdrawn](https://github.com/WorBHacker/AFO/releases/tag/v0.1.19).
> One MacBook display flickered and went dark during sustained video generation. The cause is unknown.
> We recommend avoiding this version on Mac while the investigation continues.

In this branch, automatic tuning on Mac defaults to off. Your saved choice takes precedence.
For older video models using a CPU decoder, open “Installs” → “Film faster”.
If the video engine cannot confirm a stop, local work waits for the model to unload. Check the engine status.

Download `AFO-Setup-<version>.exe` from [Releases](https://github.com/WorBHacker/AFO/releases) and run it. The usual
Windows wizard (Russian or English) installs AFO for the current user in `%LOCALAPPDATA%\Programs\AFO`, no
administrator rights needed. The installer is not signed yet (see [Code signing policy](#code-signing-policy)), so
Windows shows “Windows protected your PC”: click “More info” → “Run anyway”. Windows 10 or 11, 64-bit. Uninstall in Settings → Apps → Installed apps; your data and
downloaded models stay unless you ask to delete them.

On a Mac: `AFO-<version>.dmg` from the releases that have one — a Mac with Apple's chip, macOS 14 or later. Open the
image and drag `AFO.app` to Applications. AFO.app is signed ad hoc only, not by Apple (see [Code signing
policy](#code-signing-policy)), so macOS will not open it the first time: in System Settings → Privacy & Security,
click “Open Anyway” by the message about AFO — once. Your data and downloaded models are in
`~/Library/Application Support/AFO`. Uninstall: move `AFO.app` to the Trash (turn off starting at login in AFO's
settings first, if you turned it on); your data stays until you delete that folder too.

Updates: Settings → About. AFO looks on GitHub twice a day for a newer version (you can turn that off), downloads
the installer on a click (checking its sha256) and, after asking, installs it over itself: the window closes and
opens again on the new version, your data and models stay. A checkout of the code is updated with `git pull`. On a
Mac an update replaces `AFO.app` whole; when it lies in a folder your account may not write to, AFO opens the new
version's image for you to drag `AFO.app` from it yourself. After every update macOS asks for AFO's permissions again
(access to Documents and Desktop, say, if your projects are there): a program signed ad hoc is known to the Mac by
this build of it only. What AFO
learned about this computer stays too: `computer.json` (the graphics card and memory) and `hf_answers.json` (what
Hugging Face said about the models offered) are in the data folder; deleting them is safe - they are written again.

On a computer with no local models yet, the window opens the setup wizard by itself: it shows the graphics card and
memory, downloads a suitable build of llama.cpp and llama-swap from GitHub (checking their sha256), starts them and
offers a first model for chat, code and images. Open it again with Settings → Models → First-run wizard.

## What it does

- **Local models**: Settings → Models → Install a local model (or the last item of the model picker). In “Picks” each model
  already has the variant that runs best on this computer, with whether it fits in VRAM; “Search Hugging Face” finds
  any GGUF model - by name and by filters: what for (chats, code, pictures), size (“fits in VRAM” among them), order,
  and without the models whose restrictions were removed. The hub downloads it to the fastest disk with room (a big file in pieces over several connections,
  resuming, checking sha256), writes it into llama-swap's `config.yaml` (a copy of the old one next to it) and tries
  to start it. Models already on your drives (LM Studio's, Ollama's, ones you downloaded) are in “On this computer”:
  “Add” writes a model into `config.yaml` right where its file lies, with no copy and nothing loaded; “Trial run”
  checks those added one at a time, in the order they were added, while no chat answers and no tuning measures - one
  model on the graphics card at a time. “Show in Explorer” is beside each; “Remove” takes only its entry away.
- **Cloud models and keys**: API keys (Anthropic, OpenAI, Google Gemini, DeepSeek, OpenRouter, Tavily, Brave Search),
  your own SearXNG and a Telegram bot's token go in Connections (Ctrl+Shift+K), behind a connections password; keys
  live in the Windows Credential Manager (on a Mac — in the Keychain) and never leave the hub.
- **MCP servers**: outside MCP servers connect by command (`npx -y @modelcontextprotocol/server-…`, `uvx …`) or
  address; what only reads runs without a question, everything else needs your approval.
- **The autonomous agent**: works toward a goal on its own; can control the windows of programs you allow
  (Settings → Agent → Programs for the agent) through UI Automation, with your approval as the task's mode says, never
  touching password fields or payments. A frame and a “Stop” bar surround the window while it acts; Ctrl+Alt+End stops
  it from anywhere. Tasks can run on a timer or on an event (a new file in a folder, a message to your Telegram bot);
  nothing starts in the quiet hours. The task's mode says how much it decides itself: “Every step” and “Plan first” —
  you approve the plan (and each step); “Auto” — it works on its own and asks before sending messages, writing to
  projects, commands and the network, and once about a program you have not allowed yet; “Full” — it asks nothing:
  writes, runs commands, goes online, sends messages, controls any program you have not denied, and never does what
  deletes or cannot be undone (git push, rm -r, disks, the registry), AFO's keys and database, passwords or payments.
- **A coordinator and its workers**: an agent whose profile may “give batches of tasks, in parallel” hands parts of a
  task to other agents at once — cloud ones together, local ones one at a time (one graphics card); a task that waits
  for others starts from their result. Each writing agent edits its own copy of the project, and a task may carry
  criteria the Goal mode's judge checks, up to three rounds. A coordinator's run shows a Tasks bar and a board; only
  your “Apply all” puts the changes into the project.
- **The director** (Studio → Director): a short film from your idea - an ad, an opening, a scene -, made on this
  computer. Write what it is about and, if you have one, give a photo of the product. The model of the “Director” role
  (any chat model of yours, local or cloud) writes the storyboard; a video model films the scenes; the director looks at
  each take and films a bad one anew, twice at most - every take lies beside the scene for you to choose. Then the
  sound: a narrator (nine voices), music by a description or your own file, the scenes' sounds, a background,
  subtitles; a sound that came out wrong is heard and made again. Video, voice, music and effects have a model each:
  choose them, or leave “Auto” - it takes one of those installed and says why. A finished film can be enlarged, made
  smoother, given another format, have an object or the background replaced, the lips moved to a voice. A film of 15
  seconds takes from a few minutes to half an hour on a 16 GB card. On a Mac (16 GB of memory or more) a film is up to
  eight seconds: four scenes of two, each filmed for a few minutes.
- **Mail for the agent** (any IMAP/SMTP mailbox; it sends only after your “yes”) and **API keys for the agent** (a key
  goes only to its own site; the model never sees it).
- **Transfer settings**: all settings in one file to load on another computer — no keys, passwords or chats in it.
- **Check the system…** (Settings → Hub and storage): what is fine, what is not and what to do; “Collect logs for support” (no keys,
  no chats).

## Structure

| Folder | What it is |
|---|---|
| `hub/` | the hub — a background process on `127.0.0.1:8765` (another program holds it — on the next free port, the address in `data/hub.json`): API and WebSocket, database, model gateway (llama-swap, Claude, Claude Code, OpenAI, Gemini, DeepSeek, OpenRouter), projects, terminals, approvals, agents, MCP server, OpenAI-compatible server |
| `app/` | the PySide6 window: `app/ui/` — Qt Quick (QML), drawn by the CPU; the hub's client, starts the hub when it is not running |
| `common/` | shared code: data paths, logging, translation (`common/i18n.py`, `common/locale/`) |
| `vscode/` | the VS Code extension: the open file and the terminals' commands — to the hub |
| `installer/` | AFO's installer: the program's folder and the Inno Setup wizard (`afo.iss`); on a Mac — `AFO.app` (its launcher `mac_launcher.c`) and the `.dmg` image |
| `tests/` | tests (pytest) |
| `data/` | the database, its copies, logs, snapshots — made by itself, not in git |

## Development

Python 3.14:

```bash
py -3.14 -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[hub,app,dev]"
.venv/Scripts/python.exe -m pip install -r requirements.lock -e . --no-deps   # exactly the tested versions
```

Checks:

```bash
.venv/Scripts/ruff.exe check .
.venv/Scripts/ruff.exe format --check .
.venv/Scripts/python.exe -m pytest
.venv/Scripts/python.exe -m pytest -m stress        # the stress bench (~3 min)
.venv/Scripts/python.exe -m common.i18n_catalog     # the English catalog: nothing missing, nothing extra
.venv/Scripts/pip-audit.exe -r requirements.lock    # known vulnerabilities of the dependencies
```

Run the window: double-click `AFO.cmd` (no console) or `.venv/Scripts/python.exe -m app`. The window starts the hub
when it is not running; the hub keeps running after the window closes. The hub by hand:
`.venv/Scripts/python.exe -m hub` and `.venv/Scripts/python.exe -m hub stop`.

Build the installer (Inno Setup 6, once):

```bash
winget install --id JRSoftware.InnoSetup -e --scope user
.venv/Scripts/python.exe -m installer.build             # -> build/dist/AFO-Setup-<version>.exe
```

Inside: the embeddable Python from python.org (its sha256 checked against the published one), the libraries exactly
as in `requirements.lock`, and the code of `hub`, `app`, `common`; the built folder is checked
(`python -m app --smoke`) before it is packed.

On a Mac (Apple's chip, macOS 14 or later) the environment runs on the Python 3.14.7 that
[uv](https://docs.astral.sh/uv/) installs: python.org's starts Python.app from a copy of its program, and the hub does
not know that copy for its own (the same in CI):

```bash
xcode-select --install                    # clang: AFO.app's launcher and a part of watchdog (once)
uv python install 3.14.7
uv venv --seed --python "$(uv python find --managed-python 3.14.7)" .venv
.venv/bin/python -m pip install -r requirements-macos.lock -e . --no-deps
.venv/bin/python -m pytest
.venv/bin/python -m app
.venv/bin/python -m installer.build       # -> build/dist/AFO-<version>.dmg
```

The Mac's build is `AFO.app` with its own Python (python-build-standalone, its sha256 checked) and the libraries of
`requirements-macos.lock`, for Apple's chip only; signed ad hoc, the program is checked (`--smoke`, the player,
`codesign --verify`) before it is packed into the `.dmg`.

**Translation.** Russian is the source: the text in the code is the key of the English catalog
`common/locale/en.json`. Python marks texts with `tr()`, `plural()` and `N_()`; QML with `qsTr()`. A new or changed
text needs its English in the catalog — `python -m common.i18n_catalog --sync` adds the missing keys, and the tests
fail until each has a translation.

## Strata

[Strata](https://github.com/Niko1221/Strata) is an engine for Qwen3.8-Flash-Next models in its own packs (Q2_0,
IQ2_XS, IQ3_XXS, IQ3_S and Coder IQ1_M). Such a model has many “experts”: Strata keeps them in RAM, with the ones
needed most often on the graphics card (an MoE expert cache), and guesses words ahead (MTP and DFlash2) — so a big
model answers fast on one graphics card.

AFO installs Strata by itself when its smallest model fits this computer: an NVIDIA graphics card with the CUDA
driver, 8 GB of VRAM or more, and enough RAM for the experts with 3 GB left to Windows (35 GB or more for Coder
IQ1_M). AFO downloads the program and its engine from GitHub (a release checked on a test stand, each file's sha256
checked), and Strata installs the engine itself from its signed feed. Everything lives in AFO's own folder
(`engines\strata`), with folders of its own for settings and data: a Strata you installed yourself
(`%LOCALAPPDATA%\Strata`) is left alone — and then AFO installs none of its own.

Strata's models are in “Picks” of the model installer, marked “through Strata, ≈ N GB, on a click”: nothing is
downloaded until you click. Strata downloads the model from Hugging Face and prepares it without loading it; then
llama-swap runs it (`strata serve --profile …`) and AFO asks it a trial question. While it works, Strata takes almost
the whole graphics card. The context, the conversation memory, requests at once and guessing ahead are changed in the
model's settings: Strata prepares it again, and if the model does not start with the new settings, the previous ones
come back. A plain Qwen3.8-Flash-Next GGUF file still runs with llama.cpp.

Strata is Niko1221's program under the MIT license. Thanks to its author for the engine and for the open code:
[github.com/Niko1221/Strata](https://github.com/Niko1221/Strata).

## Claude Code and your subscription

AFO never signs in to a Claude account and never asks for a password or a token. Chats with the “Claude Code” model
run your own `claude` — Anthropic's official CLI, unmodified, which you signed in to yourself through Anthropic's own
page: it works on your subscription or your API key, and AFO neither reads nor keeps its tokens. Other programs cannot
reach Claude Code through AFO: the hub's OpenAI-compatible server does not offer it, and the hub listens on `127.0.0.1`
only. AFO is not affiliated with or endorsed by Anthropic.

The Pro and Max plans' limits are meant for one person's ordinary use. Scheduled agents, the Goal mode and the models'
exam can run Claude Code often and without you — for that kind of work a Claude model with an API key (Connections) is
the safer choice. Anthropic's terms: [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance),
[Usage Policy](https://www.anthropic.com/legal/aup).

## Your ChatGPT subscription

OpenAI's models on your ChatGPT subscription work through OpenAI's own program, Codex: install it, sign in to your
account there and press “Check” in Connections. The list of models then has those Codex gives your plan. They are
ordinary models of the chat, with AFO's tools and the chat's rights; Codex's own tools (terminal, browser, computer use)
are off for them, and your Codex settings are not changed. The sign-in stays in Codex: AFO neither reads nor keeps it.
Other programs cannot reach these models through AFO. A subscription is meant for one person's ordinary use; for work
that goes on without you an OpenAI model with an API key is the safer choice. AFO is not affiliated with or endorsed by
OpenAI.

## Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org)

Until SignPath Foundation accepts the project, releases are not signed. What gets signed is AFO's own: the installer,
its uninstaller and AFO's own programs, built by GitHub Actions from this repository
([release.yml](.github/workflows/release.yml)). The embedded Python keeps the Python Software Foundation's signature,
and the libraries keep their own. Every release is approved by hand before it is signed.

The Mac's `AFO.app` is signed ad hoc only (`codesign --sign -`: the signature holds, but it is not an Apple Developer ID
signature), and Apple does not vouch for it; SignPath signs only the Windows programs.

- Committers and reviewers: [WorBHacker](https://github.com/WorBHacker)
- Approvers: [WorBHacker](https://github.com/WorBHacker)

Privacy policy: [PRIVACY.md](PRIVACY.md). AFO sends nothing to its author; what goes to the services you connect
yourself is listed there.

## License

AFO is free software: you can use, study, change and share it under the GNU General Public License, version 3 or (at
your option) any later version — see [LICENSE](LICENSE). Whoever shares AFO or a changed AFO shares its source code
under the same license.

The libraries the installer brings along keep their own licenses, all compatible with GPL 3: Qt (PySide6) and pyte —
LGPL 3, FFmpeg in the video player (Qt's build, from PySide6-Addons) — LGPL 2.1 or later, its text and where its
source is in `python\Lib\site-packages\pyside6_addons-*.dist-info\licenses\ffmpeg-license.txt` (on a Mac — in
`AFO.app/Contents/Resources/python/lib/python3.14/site-packages/…`, its own for the Mac's build); the rest — MIT, BSD,
Apache 2.0, MPL 2.0 and PSF; their texts (Qt's — `qt-license.txt`) lie next to them in the program's folder. The
window's fonts, Inter and JetBrains Mono (SIL OFL 1.1), are in `app/ui/fonts`, the Lucide icons (ISC) in
`app/ui/icons`. The engines the setup wizard downloads separately (llama.cpp, llama-swap, ripgrep), Strata (MIT),
which AFO installs by itself where its models fit, and the models are separate programs and data with their own
licenses.
