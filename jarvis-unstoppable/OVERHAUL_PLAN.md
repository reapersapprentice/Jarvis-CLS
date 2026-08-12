# Jarvis CLS — Overhaul Plan (v2, with Docker)

Grounded in the current codebase (13,404 LOC). Effort: S <1d, M 1–3d, L 1–2w, XL >2w. Risk: L/M/H.

---

## Current status (execution log)

Implemented and test-covered (545 passing tests; ruff-clean and mypy-clean, both blocking CI gates):
- **Voice**: provider-agnostic engine + switchable `VoiceProfile`s (piper/pyttsx3/elevenlabs/openai/http backends), consent-gated cloning, `voice_select` skill, streaming-TTS truncation fix (queue + sentinel), `stream_sentences` + `synthesize_stream` glue, cache keys corrected to include settings/separator.
- **STT/VAD**: configurable Whisper (model/compute/beam/language); pluggable VAD backend layer (WebRTC default + guarded Silero), now consumed by the live `VADSegmenter`.
- **LLM**: message-array + prompt caching + model tiering (fast/strong, planner classification on fast); telemetry (`llm_stats`); native tool use — schema translation, adapter path, resilient-adapter gating (`supports_tools`), router path, and multi-step planner path (opt-in `JARVIS_NATIVE_TOOLS`); bounded `agent_loop`.
- **Memory**: BM25 keyword index + hybrid retrieval (RRF); pluggable reranker (lexical default + cross-encoder hook); configurable embeddings model/dim; FAISS `add()` now lock-guarded.
- **MCP**: schema translation + `MCPToolRegistry` + guarded live client (real `mcp` SDK), wired at startup into `runtime_init` (no server bundled).
- **Platform**: `settings_service` (non-UI); `browser_automate` Playwright skill; extended `run_diagnostics`; Docker service plane (Dockerfile + mac/gpu compose); guarded `runtime_init` startup hook.
- **Quality**: two multi-agent adversarial reviews of the new code (19 confirmed defects fixed, incl. a `supports_tools` regression and 4 latent bugs surfaced by mypy; 3 false positives rejected on inspection); a full-app correctness+security audit is in progress.

Still pending: make native tool use the default; connect to a live MCP server; wire `synthesize_stream` into the live speak path; ship a larger embedding model; PySide6 settings UI on the settings service; acoustic echo cancellation; MLX/CoreML STT; local VLM + Apple Vision OCR; signed/notarized packaging.

---

## 0. Two constraints that govern the design

### 0a. Celebrity voices — legal, not technical
Cloning a real, identifiable voice without consent is unlawful/tortious.
- Right of publicity covers voice: *Midler v. Ford*, 849 F.2d 460 (9th Cir. 1988); *Waits v. Frito-Lay*, 978 F.2d 1093 (9th Cir. 1992); Cal. Civ. Code §3344.
- AI statutes: Tennessee ELVIS Act (2024-07-01); California AB 1836 / AB 2602 (2024).
- EU: a voiceprint is biometric personal data under GDPR.
- ElevenLabs/OpenAI/Azure/Google/Play.ht all prohibit unauthorized cloning of real people; violation terminates the account.

Legal options, ranked: (1) officially licensed voices (ElevenLabs estate-licensed "iconic" set); (2) your own or a consenting person's voice — clone freely (ElevenLabs, or local XTTS-v2/F5-TTS/StyleTTS2), keep a consent record; (3) original designed persona voices; (4) private soundalike of a living celebrity — gray, ToS-violating, never distribute.

Decision: provider-agnostic voice engine with a `VoiceProfile` abstraction. Every legal option is a switchable profile; arbitrary cloning is consent-gated.

### 0b. Docker on macOS — what it cannot do
Docker Desktop for Mac runs a Linux VM. From a Mac container there is **no microphone/CoreAudio input, no speaker output, no GUI/window server, no Metal/GPU, and no macOS-native binaries** (`screencapture`, AppleScript, Apple Vision, Shortcuts, HomeKit, BLE/serial). `--device` audio passthrough is Linux-only.

Consequence: the voice-capture loop, playback, AEC, PySide6 UI, macOS integrations, and MLX/CoreML acceleration **must run natively on the host and cannot be containerized on the Mac.** Docker's value is confined to the *service plane* below, and is highest when that plane runs on a separate Linux/NVIDIA host (GPU-in-Docker does not exist on Mac; containerized ML on the Mac is CPU-only and slower than native MLX/CoreML).

---

## 1. Architecture split (new organizing principle)

**Host Core (native macOS, never containerized):** audio capture, VAD, wake word, playback, AEC, PySide6 GUI/tray, global hotkeys, macOS tool skills, MLX/CoreML accel, device bridge (BLE/serial), the FastAPI bridge (`:8765`, runs in-process for the Chrome extension).

**Service Plane (containerizable, behind HTTP/WS/gRPC):** STT, TTS, LLM, embeddings, reranker, vector DB, MCP servers, browser automation, web-search backend, metrics. Each is a network endpoint the Host Core calls by URL.

This extends abstractions already in the code. Each provider interface (`TTSBackend`, the LLM adapter chain, embeddings) gets a "remote" implementation that just points at a URL. The existing **OpenAI-compatible LLM adapter already lets you drop in a containerized vLLM/TGI server with near-zero code change.** Local (`localhost`) or remote (LAN/cloud GPU host) is a config switch.

**Docker decision rule.** Same Mac → containerize only non-GPU infra (vector DB, MCP, Playwright, web-search, metrics) + CI/devcontainer; keep STT/TTS/LLM native. Separate Linux/NVIDIA host or cloud → containerize the heavy ML services with GPU and make the Mac app a thin client; cost is a network hop, mitigated by LAN + streaming.

---

## 2. Voice I/O overhaul (highest priority)

### STT (`app/audio/stt.py`) — current: faster-whisper `base`, int8, CPU, `beam_size=1`, English hardcoded
| Upgrade | Why | Effort/Risk |
|---|---|---|
| Configurable model; default → `distil-large-v3`/`large-v3` | `base` misreads names/commands | M / L |
| Apple-Silicon accel: `mlx-whisper` or whisper.cpp CoreML (native host) | 3–8× vs CPU int8 | M / M |
| Silero VAD alongside/replacing WebRTC VAD | cleaner endpointing, better barge-in | M / M |
| Streaming/partial transcription + word timestamps | lower perceived latency, precise interruption | L / M |
| Multilingual auto-detect | removes hardcoded `language="en"` | S / L |
| Optional remote STT service (see §9): containerized faster-whisper on GPU host | offload heavy models; Mac stays light | M / M |

### TTS (`app/audio/tts.py`, `app/audio/elevenlabs.py`) — verified defects
- README claims "plays chunk 1 while synthesizing chunk 2"; code is a serial `for` loop with **no overlap**.
- ElevenLabs pinned to `eleven_monolingual_v1`, buffers whole MP3, no `voice_settings`, no latency opt.
- Voice read from env at call time; no runtime switch, no named profiles.

| Upgrade | Why | Effort/Risk |
|---|---|---|
| `TTSBackend` interface + provider-agnostic engine | plug any backend; basis for profiles | L / M |
| Backends: ElevenLabs, OpenAI, **Cartesia Sonic (~90ms)**, Azure, Play.ht, **XTTS-v2**, **F5-TTS**, StyleTTS2, Piper, pyttsx3 | cloud quality/licensed voices, local privacy/cloning | L–XL / M |
| True synth-ahead streaming: producer worker + audio queue | delivers the latency the README already claims | M / M |
| ElevenLabs `turbo_v2_5`/`flash_v2_5` + streaming + `voice_settings` | latency + control | M / L |
| `VoiceProfile` registry in `config.json`, switch by command | the celebrity/clone/designed switcher | M / M |
| Per-context voices + SSML/emotion | JARVIS-grade delivery | M / L |
| Consent-gated cloning flow | legal safety (§0a) | S / L |
| **Acoustic echo cancellation** (speexdsp / webrtc-audio-processing) | `webrtcvad` is VAD only; mic currently hears its own TTS | M / H |
| Optional remote TTS service (see §9): containerized XTTS/F5 on GPU host | heavy local voices without Mac CPU penalty | M / M |

Latency target: wake → first audio < 1.5s (native or LAN-remote).

---

## 3. LLM / reasoning core (`app/llm/`, `app/router.py`, `app/planner.py`, `app/pipeline.py`)

Current: default `claude-sonnet-4-6` (stale); planning is prompt-engineered JSON + `json_repair` (brittle); `generate()` blocking, single concatenated user string; `stream()` exists but pipeline never calls it; no prompt caching; no native tool use; one-shot decompose.

| Upgrade | Why | Effort/Risk |
|---|---|---|
| Update to current-generation models; verify exact IDs via Anthropic API / `claude-api` reference before hardcoding | `claude-sonnet-4-6` is outdated | S / L |
| Model tiering: fast model routes/classifies, strong model plans | cheaper/faster routing, better hard reasoning | M / L |
| **Native tool use** replacing hand-rolled JSON | removes a whole parse/repair failure class | L / M |
| **Prompt caching** for system prompt + tool specs + persona | large cost/latency cut per turn | M / L |
| Token stream → sentence chunker → streaming TTS (wire existing `stream()`) | true low-latency speech | M / M |
| Multi-turn message array instead of one string | context correctness | M / L |
| Agentic re-plan loop (tool → result → re-plan, capped) | tasks needing intermediate results | L / M |
| Add OpenAI + Gemini adapters; **self-hosted OpenAI-compatible server (vLLM/TGI) via the existing OpenAI-compat adapter** | resilience + private strong local model on GPU host | M / L |
| Per-call cost/latency telemetry | measure to optimize | M / L |

Docker tie-in: the private strong-model path is a containerized `vllm/vllm-openai` or HF TGI endpoint; the app reaches it through `OPENAI_COMPAT_BASE_URL`. On Mac, prefer native Ollama (Metal) over Ollama-in-Docker (CPU-only).

---

## 4. Memory & knowledge (`app/memory/`)

Current: `all-MiniLM-L6-v2` (384-dim) + FAISS + SQLite.

| Upgrade | Why | Effort/Risk |
|---|---|---|
| Embeddings → `bge`/`gte`/`nomic-embed` | better recall than 2021 MiniLM | M / L |
| Hybrid BM25 + vector + cross-encoder rerank | vector-only misses exact terms/IDs | L / M |
| Metadata filter + time-decay weighting | recency/relevance | M / L |
| Episodic vs semantic split + entity graph | durable long-term memory | L / M |
| RAG over your files | answer from your own material | L / M |
| Optional: FAISS → containerized **Qdrant**; embeddings via containerized **HF text-embeddings-inference** | scale, metadata filtering, shared across hosts | M / M |

---

## 5. Vision (`app/vision/`)

| Upgrade | Why | Effort/Risk |
|---|---|---|
| Local VLM (moondream / Qwen2-VL / MLX-VLM) | privacy, no per-frame cloud cost | M / M |
| OCR: tesseract → Apple Vision framework (host) or PaddleOCR | large accuracy gain on screen text | M / L |
| Screen → actionable click targets | "click the submit button" | L / H |
| Continuous scene summarization with cost caps | awareness without burning tokens | M / M |

Note: capture is macOS-native (host). A VLM inference server can be containerized on a GPU host; the screenshot is sent over the network.

---

## 6. Skills / capabilities (`app/skills/`)

| Upgrade | Why | Effort/Risk |
|---|---|---|
| **MCP client/host** — consume any MCP server | largest capability multiplier | L / M |
| Auto-generate tool schemas from skill specs | feeds §3 native tool use | M / L |
| Real web search (API) + **Playwright** browser automation | current `web_readonly` is a fetch only | M / M |
| macOS Shortcuts + expanded AppleScript (host) | deep OS control | M / M |
| HomeKit/Matter for `home_automation` (host) | real smart-home control | L / M |
| Sandboxed code execution | run/verify code safely | M / H |
| Media/SMS bridges | daily-driver parity | M / L |

Docker tie-in: MCP servers, the web-search backend, browser automation (`mcr.microsoft.com/playwright`), and the code-execution sandbox are natural containers (isolation is the point). These run fine in Docker on the Mac (no GPU needed).

---

## 7. Platform / architecture / ops

| Upgrade | Why | Effort/Risk |
|---|---|---|
| Settings UI panel (PySide6): live voice/model/profile switching | config is env-only today | L / M |
| Signed + notarized macOS `.app`, launch-at-login, auto-update | current PyInstaller build is unsigned | L / M |
| Coherent asyncio core for audio + LLM + bridge | fewer races, cleaner barge-in | XL / H |
| Bridge hardening on `:8765` (rate limit, origin check) | open local WS surface | M / M |
| Clear **223 ruff + 72 mypy** findings (`ruff --fix` clears 194), then make CI lint blocking | quality gate is informational only | M / L |
| Coverage gate + audio-fixture e2e + macOS CI runner for packaging | protect the overhaul | M / L |
| MLX acceleration across STT/LLM/embeddings/vision (host) | one platform, big latency wins | L / M |
| Observability dashboard | operate it like a product | M / L |

---

## 8. Docker: where it is used (and where it is not)

**Do not containerize (host-native, macOS):** mic capture, VAD, wake word, playback, AEC, PySide6 UI/tray, hotkeys, `screencapture`/AppleScript/Apple Vision/Shortcuts/HomeKit, MLX/CoreML, BLE/serial device bridge, the in-process `:8765` bridge.

**Containerize (service plane):**

| Service | Image / basis | Runs well on Mac Docker? | GPU benefit (Linux host) |
|---|---|---|---|
| LLM (OpenAI-compatible) | `vllm/vllm-openai` or HF TGI | No (CPU-only, slow) | Large |
| LLM (local) | `ollama/ollama` | No — use native Ollama on Mac (Metal) | Large on NVIDIA |
| STT | faster-whisper server (`onerahmet/openai-whisper-asr-webservice`, or Wyoming `rhasspy/wyoming-faster-whisper`) | CPU-only, slow | Large |
| TTS | custom wrapper around XTTS-v2 / F5-TTS; Piper HTTP | CPU-only, slow | Large |
| Embeddings | `ghcr.io/huggingface/text-embeddings-inference` | CPU works, GPU better | Medium |
| Vector DB | `qdrant/qdrant` | Yes | n/a |
| Browser automation | `mcr.microsoft.com/playwright` | Yes | n/a |
| Web search / MCP servers | task-specific | Yes | n/a |
| Metrics | `prom/prometheus`, `grafana/grafana` | Yes | n/a |
| Optional state | `postgres`, `redis` | Yes | n/a |

**Two deployment shapes:**
- *Mac-only:* one `docker-compose.yml` for the "Yes" rows (Qdrant, Playwright, MCP, web-search, metrics) + a `Dockerfile`/devcontainer that pins Python 3.11 and the known system libs (portaudio, cairo, Qt/EGL, ffmpeg, espeak-ng) for reproducible lint/test — the headless offscreen suite already passes there. Heavy ML stays native.
- *Mac + Linux/NVIDIA host:* a second compose file with GPU services (vLLM/TGI, whisper, XTTS/F5, TEI) using the NVIDIA Container Toolkit; the Mac app points its remote backends at that host's URLs. This is where Docker delivers the GPU acceleration the Mac cannot.

**License note:** XTTS-v2 weights (Coqui Public Model License) and F5-TTS weights (CC-BY-NC) are non-commercial; verify before any non-personal use. No turnkey low-latency streaming-TTS container exists — that wrapper is build work.

---

## 9. Phased roadmap

**Phase 0 — Service interfaces + Docker scaffolding (3–5 d).** Define remote backend interfaces (STT/TTS/LLM/embeddings) as URL-configurable implementations of existing abstractions. Add `docker-compose.mac.yml` (infra) and `docker-compose.gpu.yml` (ML), plus a CI/devcontainer `Dockerfile`. Unblocks everything else and lets heavy work run off-Mac.

**Phase 1 — Voice foundation (2–3 wk).** `TTSBackend` + `VoiceProfile`; fix streaming defect; ElevenLabs modern models; Cartesia + one local clone backend (native on Mac, containerized on GPU host); consent gating; AEC. STT → distil-large-v3 + MLX/CoreML + Silero. Output: runtime-switchable legal celebrity/cloned/designed voices, sub-1.5s.

**Phase 2 — Reasoning core (2–3 wk).** Current models + tiering; native tool use; prompt caching; token-stream → streaming TTS; multi-turn messages; telemetry; optional self-hosted vLLM/TGI via OpenAI-compat adapter.

**Phase 3 — Capabilities (2–4 wk).** MCP host; auto tool schemas; web search + Playwright (containers); Shortcuts/AppleScript; agentic re-plan loop; sandboxed code execution (container).

**Phase 4 — Memory & vision (2–3 wk).** Embedding upgrade + hybrid + rerank (optional Qdrant + TEI containers); RAG; local VLM + Apple Vision OCR.

**Phase 5 — Hardening (2–3 wk).** Settings UI; signed/notarized packaging + auto-update; bridge hardening; clear lint/type debt, make CI blocking; coverage + e2e; metrics stack (containers).

Sequencing: Phase 0 first (interfaces make the ML services relocatable). Schema auto-generation lands early (Phase 2 tool use depends on it). Phases 1 and 2 parallelize.

---

## 10. Discrepancies to fix regardless of scope
Serial (non-overlapped) streaming TTS; ElevenLabs pinned to `eleven_monolingual_v1`; stale default model `claude-sonnet-4-6`; no AEC (mic hears its own output); LLM context is one concatenated string not a message array; planning depends on `json_repair` instead of native tool use.
