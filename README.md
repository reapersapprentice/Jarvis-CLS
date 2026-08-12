# Jarvis CLS

**Your voice assistant. Your model. Your voice. Your data. Nothing rented from a vendor.**

<p align="center">
  <img src="https://img.shields.io/badge/platform-macOS%20%7C%20Linux-000000?logo=apple&logoColor=white" alt="macOS | Linux">
  <img src="https://img.shields.io/badge/python-3.11%2B-3776ab?logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT">
  <img src="https://img.shields.io/badge/tests-646%20passing-success" alt="646 tests">
  <img src="https://img.shields.io/badge/works-offline-8957e5" alt="offline capable">
  <img src="https://img.shields.io/badge/run-headless%20%2B%20web%20dashboard-1f6feb" alt="headless + web dashboard">
  <img src="https://img.shields.io/badge/built%20by-C.Studva-ff69b4" alt="built by C.Studva">
</p>

<p align="center">
  <img src="docs/jarvis_demo.png" alt="Jarvis CLS — first-run setup and proactive alerts in the terminal" width="820">
</p>

Jarvis CLS is a local-first, always-on desktop assistant that runs on **your** machine — the JARVIS you were promised, actually under your control. You pick the AI brain (a private local model, your own server, or a frontier cloud API). You pick the voice, and switch it mid-sentence. Every note, embedding, and audit line lives on your disk under `~/.jarvis`. Unplug the internet and it keeps talking — the model chain always ends in an on-device fallback, speech-to-text runs locally on `faster-whisper`, and the default voices are local `piper`/`pyttsx3`.

No account. No forced cloud. No fixed voice. No closed skill set. No *"sorry, I can't reach the server right now."* You own the brain, the ears, the mouth, and the data.

- **~16,000 lines** of application code · **646 passing tests** · **ruff-clean + mypy-clean**, both enforced as failing CI steps
- **43 permission-tiered skills** — every elevated tier off until you turn it on
- Hardened across **five rounds of adversarial multi-agent security review**
- **MIT licensed**, source-available, self-hostable
- **Run it your way** — a native desktop app, **fully headless** (`python -m app.cli run`), or a built-in **web dashboard** at `http://127.0.0.1:8765/dashboard` (overview, live console, the full skill catalog, settings, telemetry)

Everything below is verified against the code — no marketing, no aspirational features dressed up as shipped.

---

## Why it's different

Siri, Alexa, and Google Assistant are thin clients: the intelligence lives on someone else's servers, every utterance leaves your home, and if the vendor has an outage — or you're on a plane — they mostly stop working. Jarvis inverts all of that.

| | Big-tech assistants | **Jarvis CLS** |
|---|---|---|
| **Works offline** | Barely — the brain is in the cloud | Yes — local STT, local model, local TTS, rule-based floor |
| **Choice of model** | One vendor, no substitution | Local Ollama / llama.cpp / any OpenAI-compatible endpoint / Anthropic, with health-aware failover |
| **Where your data lives** | Vendor servers, opaque | Your disk (`~/.jarvis`), exportable and clearable |
| **Permissions** | Coarse on/off, no record | Per-risk tiers, elevated tiers off by default, spoken confirmation codes, local audit log |
| **Proactivity** | Reactive — waits for a wake word | Ambient agent that speaks first on real triggers |
| **Extensibility** | Only what the vendor ships | Add any MCP tool server — still permission-gated and audited |
| **Voice** | Fixed | Runtime-swappable profiles with a code-level consent gate |

---

## What you can actually do

Every scenario below maps to shipped code.

### Talk to it — even fully offline
With no internet and no API keys, you speak, `faster-whisper` transcribes locally, your local Ollama model plans, and `piper` speaks the reply. If even Ollama is down, it degrades to a rule-based responder for core skills like time, date, and notes. *(`app/audio/stt.py`, `app/llm/selector.py`)*

### Barge in like a real conversation
Jarvis is reading a long answer and you cut in. It stops playback immediately, re-arms so your interrupting words get processed, and switches back to listening — full-duplex, with the mic's voice-activity detector suppressed during playback so it doesn't hear itself. *(`app/audio/duplex.py`)*

### Speak one messy request; it decomposes and executes
Say *"draft an email to the team and schedule a review for Friday at 2pm."* The hierarchical planner splits it into steps, dispatches each tool (an email draft plus a real `.ics` calendar event), indexes the exchange for later recall, and learns your tool-sequence habits for future anticipation. *(`app/pipeline.py`, `app/skills/builtin/calendar_write.py`, `app/skills/builtin/email_draft.py`)*

### Let it speak first
A proactive ambient agent runs in the background, evaluating threshold triggers, learned-habit anticipation, and cross-signal fusion on a fixed cycle, then volunteers the single highest-priority item:
- *"'Design review' begins in 8 minutes."* — read from your `.ics` calendar files
- *"You have 3 unread emails."* — IMAP inbox check
- *"Battery is critically low at 8%."* / *"Disk usage is at 96%."* / *"CPU is elevated at 92%."*

It respects per-category cooldowns, stays quiet while you're mid-interaction, and suppresses non-critical alerts in focus mode. *(`app/ambient/agent.py`, `app/ambient/triggers.py`)*

### Run the phone → computer loop
The desktop stays the always-on brain; your phone captures on the go and commands remotely, and the computer picks everything up.
- **Dictate a note on a walk.** Your phone POSTs a voice memo or text; Jarvis transcribes it, writes a Markdown note under `~/.jarvis/notes/captures/`, and indexes it — so later *"search my notes for the idea I had on my walk"* finds it. *(`POST /v1/capture/note`, `/v1/capture/audio`)*
- **Snap a photo.** Jarvis reads EXIF (dimensions, capture time, GPS) with Pillow, writes a searchable human-readable description, and stores the retrievable blob. Content-hash + idempotency-key dedup prevent duplicates. *(`POST /v1/capture/photo`)*
- **Command it remotely.** Send *"remind me in an hour to call the plumber"* from your phone; `POST /v1/remote/ask` runs it through the exact same planner/router/tools pipeline as a spoken request, writes the reminder to SQLite, and returns the confirmation over HTTP. *(`app/bridge/remote.py`)*
- **Offline? No problem.** The reference client queues captures on disk, retries with backoff, and flushes oldest-first once the desktop is reachable — idempotency keys make re-sends safe, and reconnecting devices delta-pull exactly what they missed via a durable sync cursor. Every ingest endpoint is token-authenticated. *(`app/bridge/ingest/client.py`)*

### Read what's on your screen
Ask *"what's on my screen?"* or *"read the text on screen"* and Jarvis captures the display, runs OCR or a vision description, and tells you what it sees — useful for reading an error dialog aloud or pulling text you can't select. Opt-in via `JARVIS_VISION_ENABLED`. *(`app/skills/builtin/screen_capture.py`)*

### Build a local research workspace
Create a workspace, add papers by DOI (Jarvis pulls title/abstract/authors from Semantic Scholar), index them into a local FAISS index, then ask *"what do these say about attention scaling?"* and get the most relevant passages back — all stored on your disk, paths traversal-guarded. *(`app/skills/builtin/research_mode.py`)*

### Get a morning briefing that reflects live state
Say *"give me my morning briefing"* and Jarvis assembles greeting, live CPU/RAM/disk/battery, active background tasks with progress, upcoming reminders, and registered devices — one call, current state. *(`app/skills/builtin/briefing.py`, `app/skills/builtin/situational_awareness.py`)*

### Recall across sessions with real hybrid search
Facts and embeddings are stored locally and retrieved with a genuine hybrid RAG stack: FAISS semantic vectors fused with BM25 keyword search via reciprocal-rank fusion, plus an optional cross-encoder rerank. Export any conversation to Markdown; clear the audit trail whenever you want. *(`app/memory/retrieval.py`, `app/skills/builtin/export_conversation.py`)*

---

## Own your entire stack

**You choose the brain — and it never strands you.** Jarvis builds an ordered adapter chain from whatever you've configured: `Anthropic → OpenAI-compatible → Ollama → llama.cpp → rule-based`. Each tier is added only if it's set up, and the chain *always* ends in a local `RuleBasedAdapter` so core skills work with zero network. If your primary model times out, `ResilientAdapter` catches it, puts that adapter on a 120-second cooldown, and transparently retries the next one — you still get an answer, and the fallback is logged. *(`app/llm/selector.py`)*

**You choose the voice — and the engine enforces consent.** Switch profiles by voice command mid-session (*"switch to the British voice"*) and the very next reply uses it. Local neural (`piper`), system voice, or licensed cloud voices — all runtime-swappable. And the engine hard-blocks synthesizing a cloned real-person voice unless recorded consent exists: it returns nothing and logs a refusal. *(`app/audio/voices/engine.py`, `app/skills/builtin/voice_select.py`)*

**You choose where your data lives — locally, by default.** With no cloud keys set, the model chain, STT, and TTS all run on-device; nothing is transmitted. Your history, facts, and embeddings sit under `~/.jarvis`, exportable and clearable. *(`app/memory/`, `app/skills/builtin/export_conversation.py`)*

**Nothing runs on your behalf without permission.** Every one of the 43 skills is classified by risk. Read-only is always on; **network, file-writes, system-control, and communications are off until you enable them.** Anything that emails, controls your system, or writes files must clear a spoken confirmation code first — and the check rejects the attempt if you slip a "no" or "cancel" into your answer. Every call is appended as JSON to a local audit ledger you can inspect. *(`app/permissions.py`, `app/skills/registry.py`)*

---

## Voices, including celebrity voices — read this

Voices are selected through **voice profiles**. Built-in profiles: `british`, `local-us`, `system`. You add your own (licensed, cloned, or designed) in `~/.jarvis/config.json`. Switch live: say *"switch to the british voice"* or set `TTS_PROFILE`.

Backends a profile can use: `piper` (local neural), `pyttsx3` (offline OS voice), `elevenlabs` (cloud), `openai` (cloud), `http` (any self-hosted service — e.g. a containerized XTTS-v2 / F5-TTS clone).

**On celebrity voices — the truth, not a workaround.** Cloning a real, identifiable person's voice without consent is unlawful in much of the world (right of publicity — *Midler v. Ford*, *Waits v. Frito-Lay*; the Tennessee ELVIS Act; California AB 1836/2602; GDPR treats a voiceprint as biometric data) and violates every major TTS provider's terms. The engine enforces this: a profile that names a real person (`cloned_identity`) is **refused unless you record consent** (`consented: true`). Legal ways to get a distinctive/celebrity-grade voice:

1. **Officially licensed voices** — e.g. ElevenLabs' estate-licensed "iconic" set, used within that product's terms.
2. **Your own voice, or a consenting person's** — clone it (ElevenLabs, or a self-hosted XTTS/F5 service via the `http` backend). Keep the consent record.
3. **Original designed persona voices** — Piper/ElevenLabs designed voices that evoke a tone/accent.

The engine gives you every legal option as a switchable profile; it will not hand you an infringing clone.

---

## Project layout

The application lives in the **`jarvis-unstoppable/`** subdirectory (source, tests, Makefile, `.env.example`). CI (`.github/workflows/ci.yml`) is at the repository root. Run all commands below from `jarvis-unstoppable/`.

---

## Quick start

**macOS:**
```bash
cd jarvis-unstoppable
brew install portaudio
make setup
cp .env.example .env      # add API keys, or leave blank for local/offline
make run                  # GUI: tray + window + bridge
```

**Linux:**
```bash
cd jarvis-unstoppable
bash scripts/install_linux.sh   # PortAudio + volume + screen-capture tools + a menu launcher
make setup
cp .env.example .env            # add API keys, or leave blank for local/offline
scripts/dev_run.sh              # GUI (or: python -m app.cli run for headless)
```
Runs on X11 or Wayland. System skills use native tools — volume via `pactl`/`wpctl`/`amixer`, screen capture via `grim`/`scrot`/`gnome-screenshot`/ImageMagick, app-launch via an allowlist. Build a standalone binary with `bash scripts/package_linux.sh`.

**Windows:** install Python 3.11+ and Visual C++ build tools, then `cd jarvis-unstoppable && make setup && make run`.

**Headless / server mode:** `python -m app.cli run` (or `make run-headless`) runs every subsystem without a GUI — ideal for a home server or Raspberry Pi. However you launch it, a **web dashboard** is served at **`http://127.0.0.1:8765/dashboard`**: a live console you can type commands into, the full skill catalog, permission/voice/model settings, captures, and LLM telemetry.

Python 3.11+ required. Use Python 3.11–3.13 for the desktop app — PySide6's macOS GUI is unstable on 3.14 (the native window fails to initialize there).

**App icon + Dock (macOS):** `bash jarvis-unstoppable/packaging/install_to_dock.sh` builds the app into `/Applications` (or `~/Applications`) and pins **Jarvis CLS** to your Dock — its icon shows in the Dock while running, alongside your other apps. (Use `packaging/build_app.sh [dest]` to only build the `.app`.) Unsigned, so on first launch right-click the icon → **Open** to clear the Gatekeeper prompt. The running app's Dock/window icon is `packaging/icon.png`. On Apple Silicon the launcher runs native arm64 (LaunchServices otherwise starts the universal Python as x86_64, which cannot load arm64 wheels); launch problems are logged to `~/.jarvis/logs/app_launch.log`. If the native Qt window cannot start on your Python/PySide6 build, the app auto-opens the web console instead. In the app window (or console) you can type a command or click Listen / say "Hey Jarvis" to talk.

---

## Capabilities (reference)

### Voice pipeline
- Listening: wake word ("Hey Jarvis") via openwakeword, always-on WebRTC VAD segmentation, or on-demand via the desktop window's **Listen** button. Voice needs macOS microphone permission; typing always works.
- Offline STT with `faster-whisper` — model, compute type, beam size, and language are configurable (`JARVIS_STT_*`).
- Provider-agnostic TTS with switchable voice profiles and consent-gated cloning.
- Streaming TTS: speaks the first sentence while later sentences synthesize (queue-backed, no truncation).
- Barge-in: speaking over Jarvis interrupts playback.

### LLM backends (auto-selected, with resilient fallback)
| Backend | Env | Notes |
|---|---|---|
| Anthropic Claude | `ANTHROPIC_API_KEY` | Model tiers via `ANTHROPIC_MODEL_STRONG` / `_FAST`; prompt caching; token telemetry |
| OpenAI-compatible | `OPENAI_COMPAT_BASE_URL` + `_API_KEY` | Works with a self-hosted vLLM/TGI container; model via `OPENAI_COMPAT_MODEL` |
| Ollama (local) | `OLLAMA_BASE_URL` | Auto-detected at `localhost:11434` |
| llama-cpp-python | `LLAMA_CPP_MODEL_PATH` | Any GGUF model |
| Rule-based | none | Time/date and notes with no model present |

The selector chains these with per-adapter cooldown on failure and records latency/tokens per call to `~/.jarvis/logs/llm_telemetry.jsonl`.

### Reasoning, memory, awareness
- Hierarchical planner (classify → decompose → synthesize), expert-role routing across 14 domains.
- Memory: SQLite history, rolling summary, FAISS semantic recall, BM25 + vector hybrid retrieval, optional cross-encoder rerank, learned behavioral preferences.
- Proactive ambient agent (health/calendar/inbox/CPU triggers, quiet hours, focus suppression), context-fusion engine, 30-second world-state model.
- Opt-in vision: screenshot capture, vision analysis, local OCR fallback, screen-watcher daemon.
- Self-healing supervisor with per-subsystem watchdogs and spoken health narration.
- MCP: external tool servers translated to the skill schema, connected via a live client, surfaced to the planner and dispatched through the same permission tiers (network-gated).

### On-the-go capture (device receiver)
- A token-authenticated capture API is mounted on the bridge — `POST /v1/capture/{note,location,audio,photo,batch}` plus `GET /v1/capture/{sync,{id},{id}/blob}` — that receives audio, photos, notes, and location from phone/watch/glasses clients, files them under `~/.jarvis/captures/` (blobs + a SQLite/JSONL manifest), and documents text/transcripts into searchable notes + memory.
  - **Audio** transcribes from raw PCM and 16-bit PCM WAV (decoded in-process, no external tools); compressed formats (opus/m4a/aac/mp3) transcribe when `ffmpeg` is available (present in the Docker service plane) and are otherwise stored untranscribed rather than failing.
  - **Photos** are read for EXIF (dimensions, capture time, GPS) via Pillow; when present, the location/time is documented into a searchable note. No cloud, no vision model.
  - **Offline sync**: `GET /v1/capture/sync?cursor=` is a cursor-based delta pull backed by a durable AUTOINCREMENT sequence (not the reusable SQLite rowid), so a device that reconnects after a gap gets exactly what it missed even across server-side retention pruning. `GET /v1/capture/{id}/blob` streams stored media back with a blob-root path guard.
  - **Retention**: age- and size-budget pruning unlinks old blobs, run hourly by the scheduler when `JARVIS_CAPTURE_RETENTION_DAYS` / `JARVIS_CAPTURE_MAX_TOTAL_BYTES` are set (both default off). A byte budget only evicts blob-bearing captures, never text notes/locations.
  - Idempotency-key + content-hash dedup; per-upload streaming size cap; JSON body-size guard; per-field length caps; batched uploads capped.
  - **Reference push client** (`app/bridge/ingest/client.py`): a `CaptureClient` any phone/laptop/Pi relay can import — idempotent note/location/audio/photo sends, bounded retry, and an on-disk offline queue that flushes when the receiver is reachable again. The API is device-agnostic; any HTTP client (a native app, a script, or the bundled Python client) can send to it.

### Phone ↔ computer (remote control of the running assistant)
- `POST /v1/remote/ask {text}` runs a command/question through the **full brain** — planner, tools, memory — exactly as a spoken utterance, and returns the reply over HTTP. Every side effect (memory writes, tool dispatch) lands on the computer; the desktop does not speak. `CaptureClient.ask("...")` is the client call. `GET /v1/remote/state` returns status + a world-state snapshot.
- The phone **captures** (audio/photo/note/location) and **commands** (remote ask); the computer transcribes, documents, runs tools, and remembers. One loop, one token.
- The bridge binds to `127.0.0.1` by default. Set `JARVIS_BRIDGE_HOST=0.0.0.0` to reach it from a phone on the LAN (token still required), or expose it through a tunnel. Only put it on a network you trust.

### Desktop app window (native)
Launch it from the **Jarvis CLS** Dock icon (or `make run`). A dark, tabbed PySide6 window:
- **Three ways to talk**: type in the command box — the reply appears as `JARVIS: …` in the Transcript tab (visible even when TTS is silent); click **🎤 Listen** and speak (software push-to-talk, which also re-opens the mic if you granted permission after launch); or say **"Hey Jarvis"**. Voice needs macOS Microphone permission (System Settings → Privacy & Security → Microphone); typing always works.
- **Tabs**: Transcript, Skills (the full registry), Alerts, Tasks, Devices, and **Settings**.
- **Settings tab**: permission toggles (network / system / file-write / communications / push-to-talk), a **Behavior** group of persisted flags — wake word, streaming speech, proactive agent, screen vision, native tools, hybrid retrieval, rerank (applied at next launch) — an active-voice selector, a microphone status line, and the model/retrieval view. Everything persists to `~/.jarvis/config.json`.
- The state indicator, tool-call log, health alerts, ambient triggers, and reminders update live from the event bus.

### Live control console (web dashboard)
- Open **`http://127.0.0.1:8765/dashboard`** for a professional, multi-panel console rendered from the running assistant, with a light/dark theme:
  - **Overview** — live CPU/RAM/disk/battery, bridge state, skills, active voice, reminders/tasks/devices/captures, uptime, and configured model backends.
  - **Console** — a live feed of everything said to Jarvis and his replies, alongside an activity log of what he is doing (tool calls, ambient triggers, state changes, health alerts — tapped from the real event bus), plus a command box that drives the full brain (planner, tools, memory) and shows the reply.
  - **Skills** — the full catalog of all 43 skills, searchable and category-filtered, each card detailing its description, permission tier, examples, and parameters, with a form to run it (elevated skills require an explicit authorize checkbox).
  - **Options** — interactive permission toggles (with descriptions), voice-profile selection, model tiers, retrieval status, and your owner profile (phone number, stored locally as a contact/identity field — no telephony).
  - **Captures / Views** — on-the-go captures (photos rendered inline, note/transcript text, geotags) and on-demand screen capture/OCR/describe.
  - **Telemetry** — LLM call metrics.
- `GET /dashboard` (page) and `GET /dashboard/data` (operational JSON) are open on the loopback bridge and expose no secrets. All control + content endpoints (`/dashboard/{conversation,activity,skills,ask,invoke,options,captures}`) are **loopback-gated**: bound to `127.0.0.1` (default) every caller is local by construction; bound to `0.0.0.0` they require a loopback client, so a LAN phone must use the token-gated `/v1/*` API instead. They also **reject any request whose `Origin` is not loopback**, so a malicious web page or browser extension in your browser cannot drive the console cross-origin, and user-supplied text is HTML-escaped in the client.
- The primary interface is the native desktop window (above) — launch it from the **Jarvis CLS** Dock icon or `make run`. This web console is an alternative/remote view and the automatic fallback when the native Qt window cannot start.

### Skills (43)
Time/date, system/network status, notes, files (read-only), timers, reminders, calendar (read + write), knowledge search (semantic or hybrid), research mode, safe math, unit convert, summarize, translate, clipboard, web fetch (read-only), browser context, **browser automate** (Playwright), safe app/process control, volume, **voice select**, **LLM stats**, settings, screen capture, email draft/send, comms draft, briefings, background tasks, protocols, expert consult, device scan, wireless connect, weather, news, inbox reader, situational awareness, home automation, holographic display. Every skill is permission-tiered (read-only, writes-files, system-control, network, communications).

---

## Docker (optional service plane)

The desktop app runs **natively** — a Linux container on macOS has no microphone, audio, GUI, Metal/GPU, or macOS tools, so voice/UI cannot be containerized there. Docker is for the *backend services*:

- `Dockerfile` — reproducible Python 3.11 image for headless test/lint (CI/devcontainer).
- `docker-compose.mac.yml` — CPU infra that runs fine in Docker Desktop on a Mac: Qdrant (vector DB), a text-embeddings server, and headless Playwright.
- `docker-compose.gpu.yml` — for a Linux/NVIDIA host: vLLM (OpenAI-compatible LLM), faster-whisper STT, GPU embeddings. Point the app's remote backends at that host's URLs; the Mac becomes a thin client.

---

## Configuration

### How JARVIS addresses you

On first run, JARVIS asks how you'd like to be addressed — pick a preset (Sir, Ma'am, Commander, Boss, Chief, Captain, Doctor) or type your own word or name. Change it anytime with `python -m app.cli set-address`, or set `JARVIS_USER_ADDRESS=Commander` in `.env`. Default is **Sir**.

Copy `.env.example` to `.env`. Everything is env-driven; voice profiles and toggles also persist to `~/.jarvis/config.json`. Data locations:

| Path | Contents |
|---|---|
| `~/.jarvis/jarvis.db` | Conversation history, reminders, facts, behaviors, captures |
| `~/.jarvis/faiss/` | Semantic memory index |
| `~/.jarvis/captures/` | On-the-go capture blobs + manifest |
| `~/.jarvis/notes/` | Documented notes (incl. captured audio/photo notes) |
| `~/.jarvis/cache/tts/` | TTS audio cache (incl. `voices/` for profile output) |
| `~/.jarvis/logs/llm_telemetry.jsonl` | Per-call LLM latency/token log |
| `~/.jarvis/logs/audit.jsonl` | Operation audit trail |

**Privacy posture (precise):** with no cloud keys configured, the LLM chain, STT (`faster-whisper`), and TTS (`piper`/`pyttsx3`) all run on-device — nothing is transmitted. Network-touching skills (web fetch, weather, news, email, inbox) are off by default behind the network permission tier and only reach out when you enable and invoke them. PII classification/redaction helpers ship in `app/privacy/redaction.py` for logging and pre-send filtering; they are available to callers but are **not** auto-applied to LLM prompts.

---

## Development

```bash
cd jarvis-unstoppable
make setup     make run     make run-headless     make test     make lint
```

- 646 tests (`pytest`), runnable headlessly with `QT_QPA_PLATFORM=offscreen`.
- CI (`.github/workflows/ci.yml`, at the **repository root** — the app is the `jarvis-unstoppable/` subfolder) runs pytest + ruff + mypy on every push/PR to `main`. The ruff and mypy steps **fail the build** if they regress (not informational), and the codebase is currently clean on both. Branch protection is not enabled, so CI reports status rather than hard-blocking a direct push.

---

## What's implemented

Provider-agnostic voice engine + switchable profiles + consent gate + `voice_select` skill; streaming-TTS truncation fix; Anthropic message-array + prompt caching + model-tier config + LLM telemetry + `llm_stats` skill; configurable STT; OpenAI-compatible/OpenAI-TTS/self-hosted-HTTP backends; Docker service-plane scaffolding; **hybrid retrieval** (BM25 + vector reciprocal-rank fusion, opt-in via `JARVIS_HYBRID_RETRIEVAL`, wired into knowledge search); **configurable embeddings** model/dimension; **native tool use** — skill-spec → Anthropic tool schema, adapter tool-call path, resilient-adapter delegation, and a **router path** that produces plans from native tool calls (opt-in via `JARVIS_NATIVE_TOOLS`), plus a **bounded agentic loop** (`agent_loop.run_agent`: tool → result → re-plan, capped); **model tiering wired in** (planner classification runs on the fast tier via `generate_fast`, planning on the strong tier); a **pluggable reranker** (lexical default + cross-encoder hook, opt-in via `JARVIS_RERANK`); a **token→sentence streaming helper** (`stream_sentences`) — the live streaming path uses `text_to_speech_streaming` (sentence-by-sentence with a playback queue); **MCP tool-schema translation + client + registry** (`app/mcp/` — descriptor → Anthropic/skill schema, live client, and a router that surfaces and dispatches MCP tools, network-gated); **on-the-go capture + offline sync + blob retrieval + retention + photo EXIF** and a **remote-control API** (`POST /v1/remote/ask`) that drives the running assistant from a phone; and **extended diagnostics** (voice-backend availability, retrieval config, LLM telemetry in `run_diagnostics`). The codebase is **ruff-clean and mypy-clean, and CI runs both as failing steps** (clearing mypy also surfaced and fixed 4 latent bugs — calls to nonexistent functions/arguments that were silently swallowed by `try/except`). A **multi-agent adversarial review** of the overhaul found and fixed 7 more confirmed defects (a `supports_tools` regression, voice-cache-key collisions omitting settings, a FAISS `add()` race, a diagnostics `all_ok` error, and unguarded response indexing). A second **multi-agent workflow authored five additional modules in parallel** (each integrated and verified locally): a headless **settings service** (`app/settings_service.py`), a pluggable **VAD backend layer** with a guarded Silero option (`app/audio/vad_backends.py`), an **MCP client + tool registry** (`app/mcp/client.py`), a **cross-encoder reranker hook** (`app/memory/cross_encoder.py`), and a guarded **Playwright `browser_automate` skill**. A **guarded startup hook** (`app/runtime_init.py`, called from `bootstrap`) wires these in: it auto-installs the cross-encoder when reranking is enabled, populates the MCP tool registry from configured servers, and selects the VAD backend (consumed by the live speech segmenter, WebRTC by default) — each a no-op when unconfigured. A second adversarial review of those five modules confirmed 12 findings; 9 were real and fixed (fail-closed gaps in the settings service, an `IndexError` when a reranker scorer returns the wrong count, WebRTC sample-rate validation, MCP env/`str()` edge cases) and 3 were rejected as false positives after reading the code (claimed Playwright page leaks that the `finally: browser.close()` already prevents). A third pass — a **9-reviewer correctness+security audit of the entire codebase** — surfaced 27 confirmed issues; ~20 real ones were fixed with regression tests, including **path-traversal** in notes/calendar/research-workspace, an **`open`-allowlist prefix bypass**, **IMAP-search injection**, a **confirmation-phrase bypass** (`"yes, I disagree"` no longer confirms), an **operator-precedence safety bug** (siren/alarm firing below CRITICAL), uncaught `ZeroDivisionError`/`JSONDecodeError`, a WebSocket left open on auth failure, an unbounded task-future map, and a check-then-act race in the conversation indexer. The rest were rejected or downgraded on inspection (CPython-atomic bool "races", a CORS note behind token auth). A fourth review — of those very fixes — caught that the string-based path checks still allowed a **pre-planted symlink** to escape, so notes/research-workspace paths now resolve symlinks and confirm containment; the safe-math evaluator also now rejects non-numeric/bool constants (`None + 5` no longer returns `5`). A fifth pass — a **20-agent adversarial review of the capture sync/blob/prune code** — reproduced every finding against real SQLite and fixed all four: a durable AUTOINCREMENT sync cursor (the reusable rowid silently dropped captures after prune), a byte-budget prune that no longer destroys text notes, a bounded prune query, and per-field/body size caps on the ingest routes. A follow-up targeted audit fixed four more: AppleScript injection via an unsanitized screen-capture app name (`osascript` → arbitrary shell), SSRF in the read-only web fetch (private/loopback/link-local/metadata addresses blocked and every redirect re-validated), iCalendar injection in written `.ics` files (event fields CR/LF-escaped), and an allowlist on dynamic SQL column names in the capture store. All covered by tests.

---

## Author

Built and maintained by **C.Studva** — developer and author of Jarvis CLS. If it resonates, a ⭐ helps others find it.

---

## License

MIT. You are responsible for complying with the terms of any third-party model, voice, or API you configure, and with voice/likeness law when enrolling any cloned voice.
