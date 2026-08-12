# Jarvis CLS — Wearables & On-the-Go Plan

Detailed design for using Jarvis on Meta glasses, Apple Watch, Wear OS, and a
generic phone client, so that on the go everything (audio, photos, video, notes,
location) is captured, transcribed, documented into searchable notes + memory,
and made available to the assistant.

**This is a plan, not shipped code.** The in-repo ingest layer (Section:
"Capture & Ingest Backend") is buildable and unit-testable now; the native
device clients require separate toolchains (Swift/Xcode, Kotlin/Android Studio,
the Meta toolkit SDK) and are specified here for a platform developer.

## Verified platform reality (2025-2026) — governs everything below

- **Meta glasses are not directly programmable.** The *Meta Wearables Device
  Access Toolkit* is in **public developer preview since Dec 2025**. It exposes
  the glasses' camera (photo + video), microphone, speaker, and — on Ray-Ban
  Display — the display, but the developer app runs on a **paired iOS/Android
  phone** that relays sensor data and pushes output back. Supported: Ray-Ban
  Meta Gen 1/2, Ray-Ban Meta Display, Oakley Meta HSTN/Vanguard. **Public
  distribution is blocked during preview** (personal/org test channels only;
  select partners for GA in 2026). Gestures are a fixed set (swipes + pinches);
  no custom gestures. A lighter "Web Apps" model also exists.
- **Apple Watch / Wear OS need native apps; no Python on-device.** Apple Watch:
  `AVAudioRecorder` (watchOS) + background-audio mode + `NSMicrophoneUsage-
  Description` → transfer to the paired iPhone via WatchConnectivity
  (`transferFile`/`sendMessage`) → iOS companion forwards to Jarvis. Requires
  Swift/Xcode + an Apple Developer account. Wear OS: Kotlin `AudioRecord` +
  Wearable Data Layer → Android companion forwards.
- **Reachability is the real blocker.** Off the home LAN, devices can't reach
  the host's `:8765`. Default: **Tailscale** (private WireGuard mesh);
  alternatives: Cloudflare Tunnel or a cloud VPS — all containerizable (uses the
  user's Docker).

Sources: Meta — *Introducing the Wearables Device Access Toolkit*
(developers.meta.com/blog/introducing-meta-wearables-device-access-toolkit/);
Meta Wearables FAQ (developers.meta.com/wearables/faq/); UploadVR — toolkit
public preview; Apple — Voice Memos on Apple Watch; WatchConnectivity docs.

---

## 1. Overview

## On-the-Go Capture for Jarvis CLS — Executive Summary

**Goal.** Let Jarvis be used away from the desk. Audio, photos, video, notes, and location captured on Meta glasses, an Apple Watch, a Wear OS watch, or a generic phone are ingested into Jarvis, transcribed locally, documented as searchable notes + memory, and made available to the assistant — reusing the existing bridge, STT, memory, redaction, and audit code rather than redesigning the core.

**The one reality that shapes everything: every device is phone-mediated.** None of the four surfaces is a general-purpose programmable computer that can hold a queue and POST to Jarvis on its own. In every case a paired phone (or, for the generic client, the phone itself) is the actual HTTP client:

| Surface | Who runs code | How capture reaches the phone | Language / gate |
|---|---|---|---|
| **Meta glasses** (Ray-Ban / Ray-Ban Display) | The **paired iOS/Android phone** app (glasses are **not** directly programmable) | Meta Wearables Device Access Toolkit relays camera photo/video-stream, mic, speaker, and (Display model) display between glasses and phone | Public **developer preview** (Dec 2025). Fixed pinch/swipe gestures only (Neural Band); **no custom gestures**; **no public publishing** — personal/org test channels only. Native iOS/Android app. |
| **Apple Watch** | watchOS app captures; **paired iPhone** is network egress | `AVAudioRecorder` → WatchConnectivity `transferFile` (background) / `sendMessage` (live) | Swift/SwiftUI, Xcode, **paid Apple Developer Program** required. **No Python on watchOS.** |
| **Wear OS** | Wear app captures; **paired Android phone** is network egress | `AudioRecord`/`MediaRecorder` → Wearable Data Layer (`ChannelClient` for audio, `DataClient`/`MessageClient` for meta/sensors) | Kotlin, Android Studio. **No Python on Wear OS.** |
| **Generic phone** | The phone **is** the client | Direct capture (mic/camera/GPS) | Native or PWA; the reference HTTP client for the contract. |

**Consequence for this repo.** The only thing we build in Python here is the **server side**: a new ingest surface on the existing FastAPI bridge (port 8765, same `Config.bridge_token`) that receives blobs/JSON over HTTP, decodes audio to PCM, calls the existing `transcribe_bytes`, redacts with `redact_pii`, writes a note into `~/.jarvis/notes/`, embeds into FAISS, records an utterance, and audits the event. Everything after `POST` is device-agnostic and unit-testable headlessly with `httpx`/`pytest` and a WAV/PCM fixture — no phone, watch, or glasses required. The native apps (Swift/Kotlin/Meta-toolkit) are separate deliverables that only implement the wire contract; they cannot be built or tested in this repo.

**Reachability.** The bridge binds `127.0.0.1:8765` today (verified in `app/supervisor.py`), so it is reachable from a device **only on the home LAN**. Off-LAN, a phone on cellular cannot route to a private address. Three transports close that gap, all compatible with the identical ingest API: **Cloudflare Tunnel** (public HTTPS, valid cert, zero inbound ports, `cloudflared` container — the only option that reaches all four surfaces including background watch uploads and the Meta preview relay, and keeps audio processing on the home Mac), **Tailscale** (WireGuard mesh, fully E2E-encrypted but only works for surfaces you can enroll — realistically the generic phone client), and a **cloud VPS** (works everywhere but moves raw capture off your hardware, breaking local-first — documented, not recommended).

**Privacy posture, unchanged.** Transcription is local (faster-whisper, CPU); audio bytes never need a cloud round-trip to become text. Capture-derived text passes through the existing `redact_pii` before it is written or sent to any cloud LLM. Every ingest is written to the append-only audit log. The single `bridge_token` is the MVP credential; per-device tokens, encryption-at-rest, consent gating, and retention/purge are the hardening layer (security-privacy facet) that lands in a later phase.

**One reconciliation the reader must know up front.** The six facet designs were written independently and do **not** all agree on two details: (a) the endpoint prefix — proposals use `/v1/capture/*`, `/v1/ingest/*`, and `/ingest/*`; and (b) the auth/credential model — most reuse the shared `bridge_token`, while the security-privacy facet adds a `device_tokens` table for per-device revocation. This plan **picks one of each** so implementation is unambiguous (see Architecture), and flags the choice as a decision, not a contradiction in the underlying facts.

---

## 2. End-to-end architecture

## End-to-End Architecture

### One pipeline, four device front-ends

```
 CAPTURE (phone-mediated)          SYNC (resumable, idempotent)        INGEST (this repo, port 8765)         DOCUMENT / MEMORY (existing stores)       ASSISTANT
 ─────────────────────────        ────────────────────────────        ──────────────────────────────        ──────────────────────────────────       ─────────
 Meta glasses ──toolkit──┐
   (cam/mic/spkr/display) │
 Apple Watch ──WatchConn──┤        on-device outbox queue (SQLite)      FastAPI bridge  app/bridge/api.py       transcribe_bytes(pcm,sr)  app/audio/stt   retrieval.py
   (AVAudioRecorder)      │        per-item client_item_id + seq        create_app() + NEW ingest router        → (text, confidence)      (faster-whisper)  surfaces
 Wear OS ──DataLayer──────┤  ───►  content_sha256, backoff+jitter  ───► Authorization: Bearer <bridge_token>  ─► redact_pii(text)        app/privacy       captures in
   (AudioRecord)          │        Wi-Fi gating for video               validate_token() (existing)             → note ~/.jarvis/notes/*.md (NotesWrite)   the same
 Generic phone ───────────┘        session→chunk→commit / batch         media decode (ffmpeg) → PCM16 16k mono   → embed_text + faiss add  (facts.py pair)  semantic
   (mic/cam/GPS)                    → cursor / manifest reconcile        idempotency + content dedup             → add_utterance(role,text,meta)           search the
                                                                        202+poll for large/video                → log_audit_event(...)    (append-only)     assistant
       │                                  │                                    │                                      │                    already uses
       │  LAN: http://<host>:8765         │  reachability transport            │  same process, same port,            │
       └──────────────────────────────────┴─►  off-LAN: Cloudflare Tunnel  ────┘  same token — one include_router     │
                                              (or Tailscale / VPS)                                                   ~/.jarvis/jarvis.db + faiss/ + notes/
                                              cloudflared container, public HTTPS, no inbound ports                  (shared with the native desktop app)
```

### Stage 1 — Capture (native apps, out of this repo)
Each capture is produced on the wearable and handed to its paired phone over the vendor transport (WatchConnectivity, Wearable Data Layer, or the Meta toolkit relay). The phone owns the durable outbox. This is Swift/Kotlin/Meta-toolkit work; the glasses run no code of ours.

### Stage 2 — Sync (offline-first contract, implemented server-side here, client-side in native apps)
Every item has a client-generated `client_item_id` (ULID/UUID) and a monotonic per-device `seq`. The dedup/idempotency key is `sha256(device_id | client_item_id)`. Small items (notes, location, tiny audio) go in one `POST …/batch`; blobs (audio/photo/video) use resumable `session → chunk (PUT) → commit`, with per-chunk SHA verification and any-order retry. A `manifest`/cursor endpoint returns `acked_through_seq` so the client knows what it may prune, plus server-pushed backpressure and battery/data policy (defer large video to Wi-Fi). Retries are safe because duplicates collapse on the idempotency key: **at-least-once delivery, exactly-once effect** on memory. The server side of this contract (tables, chunk assembler, dedup, cursor) is pure Python and testable here; the client outbox is reimplemented in Swift and Kotlin against the same wire spec.

### Stage 3 — Ingest API (built in THIS repo)
A new router package (`app/bridge/ingest/`) is mounted in the existing `create_app()` with a single `app.include_router(...)` — **same process, same port 8765, same `bridge_token`**, so `supervisor.start_bridge()` is otherwise unchanged. Auth is an HTTP wrapper over the existing `validate_token`: accept `Authorization: Bearer <token>` (friendlier for iOS/Android/Meta HTTP stacks than the WS handshake JSON), 401 on miss. CORS is not widened for native clients (they send no browser `Origin`; CORS is browser-enforced) — only a real HTTPS PWA origin would be added.

**Decisions this plan fixes (facets disagreed; these are the canonical choices):**
- **Endpoint prefix:** use **`/ingest/*`** (`POST /ingest/audio`, `/ingest/photo`, `/ingest/video`, `/ingest/note`, `/ingest/location`, `GET /ingest/health`, plus the resumable `/ingest/session…/chunk…/commit` and `/ingest/batch` from offline-sync). Rationale: three of the six facets already use `/ingest`; it reads as one surface. (The `/v1/capture/*` naming from the ingest-backend facet is dropped as an alias; keep `/v1` only if versioning is desired, applied uniformly.)
- **Credential:** **MVP reuses the single `bridge_token`** for all `/ingest/*` routes. The per-device `device_tokens` table (security-privacy facet) is the Phase-4 hardening upgrade — additive, swapping `validate_token` for `validate_device_token` at the ingest boundary without touching the extension path.
- **`add_utterance` returns `None` today** (verified). Facets that want the new row id must add a `RETURNING id`/`lastrowid` return — a one-line change, called out as a prerequisite, not assumed to already work.

**Per-request server flow (e.g. `POST /ingest/audio`):** validate token → enforce size/rate limits (413/429) → dedup on idempotency key (return stored result with `duplicate=true` if replayed) → persist raw blob → decode container to **PCM16 mono 16 kHz** via ffmpeg (WAV/raw-PCM pass through; `transcribe_bytes` expects raw little-endian s16, confirmed in `stt.py`) → `transcribe_bytes(pcm, 16000)` → `(text, confidence)` → `redact_pii(text)` → write note (frontmatter + body, via the `NotesWrite` `_safe_title`/`_within_notes` convention) → `embed_text` + `faiss_index.add` (the exact pair `facts.py` uses) → `add_utterance(role="capture", text, meta={device_id, device_type, kind, geo, capture_id})` → `log_audit_event("capture_ingest", action=kind, detail=…, metadata=…)`. Photos store the blob and index a filename/geo note (caption only if `Config.vision_enabled()`); video demuxes its audio track and always processes async (202 + poll). Location is manifest-only unless it carries a label/tags.

### Stage 4 — Document + memory (existing stores, unchanged)
The note lands under `~/.jarvis/notes/` exactly like a locally-authored note; the FAISS embedding and the utterance enter the **same** index and history the desktop assistant already reads via `app/memory/retrieval.py`. No separate retrieval code: "what did I note at the studio?" surfaces on-the-go captures automatically.

### Stage 5 — Reachability plumbing
For off-LAN use, a `docker-compose.ingest.yml` runs the bridge headless (`uvicorn app.bridge.api:create_app --factory --host 0.0.0.0 --port 8765`, **not published to the host**) beside a `cloudflared` container that exposes it at a public HTTPS hostname with a valid cert and no open inbound ports. The `~/.jarvis` directory is bind-mounted so on-the-go captures appear in the same DB/notes/FAISS the native desktop app uses. Tailscale (E2E, phone-client-only) and VPS (not recommended) are documented alternatives behind the identical API and token.

---

## 3. What is buildable now (in this Python repo) vs external

## Buildable Now in This Python Repo (headlessly unit-testable) vs. Needs Native Toolchains

### Fully buildable today — no device, phone, or external SDK required
The server is device-agnostic: it just receives HTTP. Everything below can be written against the verified code in this repo and tested with `httpx`/`pytest`, mirroring the existing `tests/test_bridge_ws.py` and `tests/test_privacy.py`.

- **Ingest router package** `app/bridge/ingest/` mounted via `app.include_router(...)` in `create_app()` (`app/bridge/api.py`), with a Bearer-header dependency wrapping the existing `validate_token` (`app/bridge/auth.py`). Same process, same port 8765, same token — `supervisor.start_bridge()` unchanged.
- **Text/JSON endpoints** `POST /ingest/note`, `/ingest/location`, `/ingest/batch`, `GET /ingest/health`, and the status/poll `GET /ingest/{id}` — pure Python, no audio hardware.
- **Capture data model:** a `captures` manifest table added to `sqlite_store.ensure_schema()` (+ the offline-sync `ingest_sessions`/`ingest_items`/`ingest_cursors` tables), `CAPTURES_DIR = JARVIS_HOME/"captures"` added to `app/config.py` and `_ensure_dirs()`, plus an append-only `manifest.jsonl` mirror. Store helpers (`insert_capture`, `update_capture`, `find_by_idem`, `find_by_sha`) follow the thread-local `_get_conn()` pattern already in `sqlite_store.py`.
- **Transcription hook:** the audio pipeline against `transcribe_bytes(pcm, 16000)` (verified signature; expects raw LE s16 PCM) using a **local WAV/PCM fixture** — no phone needed. Confidence is the avg-logprob proxy `stt.py` returns (a value ≤ 0).
- **Documentation + memory wiring:** note write via the `NotesWrite` `_safe_title`/`_within_notes` convention (`app/skills/builtin/notes.py`); FAISS embed via the exact `embed_text` + `faiss_index.add` pair proven in `app/memory/facts.py`; `add_utterance(role="capture", …)`; `redact_pii` (`app/privacy/redaction.py`); `log_audit_event` (`app/privacy/audit.py`, which already auto-redacts `detail`).
- **Idempotency + content dedup:** unique index on `(device_id, idempotency_key)` + `content_sha256`, with an in-memory LRU on the hot path; replay returns the stored result with `duplicate=true`.
- **Resumable-upload server:** `session/chunk/commit` assembly into `~/.jarvis/ingest/blobs/`, per-chunk SHA check, assembled-hash verification, and the `manifest`/cursor advance logic — all exercisable with `curl`/`pytest`, no client app.
- **Reachability config plumbing:** new `Config` getters (STT-offload URL, max bytes, rate limit, queue depth, dedup window) in the existing static-getter style; a `docker-compose.ingest.yml` + `deploy/Dockerfile.ingest` (Docker is available and permitted).

**Prerequisite change to call out:** `add_utterance` currently returns `None` (verified). Endpoints that must return a new row id need a one-line `RETURNING id`/`lastrowid` addition.

### Buildable now with one host dependency (still Python, still testable)
- **Container decode** (`media.py`): opus/m4a/mp4 → PCM16 via **ffmpeg** (present in the Docker image; on a bare host, guard with a clear 415/422 "install ffmpeg" error). WAV/raw-PCM pass through with a header strip and need no ffmpeg.
- **Photo captioning:** only when `Config.vision_enabled()` is true; otherwise it degrades to a filename/geo note. Tests mock the vision path.
- **STT offload (optional):** POST to a `whisper` container instead of local `transcribe_bytes`; that webservice returns no logprob, so `confidence` is a documented sentinel when offloaded.

### Cannot be built or tested in this repo — needs external native toolchains
These implement only the wire contract; they are separate deliverables.
- **Meta glasses companion app** (iOS + Android, Meta Wearables Device Access Toolkit): runs on the paired phone; fixed pinch/swipe gestures only; distributed via TestFlight / internal track (no public publish during preview).
- **Apple Watch + iPhone companion** (Swift/SwiftUI, Xcode, **paid Apple Developer Program**): `AVAudioRecorder`, HealthKit HR/steps, `NSMicrophoneUsageDescription`, `UIBackgroundModes: audio`, WatchConnectivity `transferFile`/`sendMessage`, `URLSession` background upload. **No Python on watchOS.**
- **Wear OS + Android companion** (Kotlin, Android Studio): `AudioRecord`/`MediaRecorder`, foreground-service (microphone), `SensorManager` HR/steps, Wearable Data Layer (`ChannelClient`/`DataClient`/`MessageClient`), WorkManager + OkHttp upload. **No Python on Wear OS.**
- **Generic phone client** (native or PWA): the reference implementation of the outbox + wire contract.
- **The reachability transport itself** (Cloudflare account + domain, or a tailnet, or a VPS): an operational/deployment step, not repo code — though the compose files that wire it up are buildable here.

---

## 4. Roadmap

## Phased Roadmap

Each phase is shippable and testable on its own. Phases 1–3 are entirely inside this Python repo; 4–7 add hardening and the external native clients.

**Phase 0 — Foundations (prep, ~0.5 day).**
Add `CAPTURES_DIR` (and the ingest blob dirs) to `app/config.py` + `_ensure_dirs()`; add the `captures` manifest table to `sqlite_store.ensure_schema()`; make `add_utterance` return the new row id. No behavior change yet; unit test schema creation and the id return.

**Phase 1 — Text ingest MVP (in-repo).**
Ingest router mounted in `create_app()`; Bearer dependency over `validate_token`; `POST /ingest/note`, `/ingest/location`, `GET /ingest/health`. Each note → `redact_pii` → note file → `embed_text`+`faiss add` → `add_utterance` → `log_audit_event`. Idempotency on `(device_id, idempotency_key)`. **Exit test:** post a note over `httpx`, assert it is retrievable by the existing semantic search and appears in the audit log; 401 on bad token.

**Phase 2 — Audio ingest + transcription (in-repo).**
`POST /ingest/audio` (multipart), `media.py` decode (WAV/PCM passthrough now, ffmpeg for opus/m4a), `transcribe_bytes`, confidence, note+memory documentation, content dedup on `content_sha256`. Size limits (413), unsupported media (415), undecodable audio (422). **Exit test:** transcribe a checked-in WAV/PCM fixture end-to-end; replay returns `duplicate=true`.

**Phase 3 — Offline-sync protocol + resumable uploads (in-repo).**
`ingest_sessions`/`ingest_items`/`ingest_cursors` tables; `session → chunk → commit`, `/ingest/batch`, `GET /ingest/manifest` (cursor + backpressure + policy); background STT queue with 202/poll for large audio and video; per-device `seq` and cursor advance. **Exit test:** chunked assembly with out-of-order + retried chunks, hash-mismatch rejection, cursor advances only over contiguous terminal seq.

**Phase 4 — Remote reachability (deployment + thin in-repo code).**
`deploy/Dockerfile.ingest`, `docker-compose.ingest.yml` (ingest-api not host-published + `cloudflared`), optional `whisper` offload service, `.env.ingest.example`, QR/deep-link enrollment (`jarvis://enroll?base=…&token=…`). Harden `validate_token` to `hmac.compare_digest`. **Exit test:** `curl` the tunnel hostname from off-LAN → `/ingest/health` 200 with token, 401 without; a real upload lands in `~/.jarvis/notes` on the Mac.

**Phase 5 — Security & privacy hardening (in-repo).**
`device_tokens` table (BLAKE2b hashes, per-device revoke/rotate, scopes) swapped in at the ingest boundary; `require_secure_transport` TLS guard; encryption-at-rest for blobs (AES-256-GCM, keychain-backed master key) with a `captures` index of pointers/transcripts; consent gate (`409 consent_required` unless `capture_consent && capture_indicator_shown`); local-only mode short-circuiting cloud adapters in `selector.py`; retention/auto-purge job on the existing scheduler; standardized audit event types; the recording-law acknowledgment. **Exit test:** revoked token rejected immediately; ingest without consent flags rejected; expired blobs purged, metadata + audit retained.

**Phase 6 — Generic phone client (first native/PWA client).**
Reference implementation of the outbox + wire contract on the one surface fully under our control; validates the protocol end-to-end against real cellular/Wi-Fi transitions before investing in watch/glasses SDKs.

**Phase 7 — Wearable clients (parallel native tracks, gated on external toolchains).**
(a) Apple Watch + iPhone companion (Swift, paid Developer Program); (b) Wear OS + Android companion (Kotlin); (c) Meta glasses companion (Meta toolkit, TestFlight/internal-track, personal deployment only). Each maps its vendor transport into the same `POST /ingest/*` and is provisioned via the QR enrollment from Phase 4. These run in parallel and each ships independently once its platform gate is cleared.

---

## 5. Risks & unknowns

## Honest Risks, Unknowns, and Platform Gates

**Platform gates (hard external dependencies — no code change removes these):**
- **Meta glasses are in developer preview and cannot be published publicly.** The companion app is a personal/org test-channel install only; wider distribution waits on select-partner GA (later 2026). The glasses run no code of ours — all logic is on the paired phone, and only the **fixed** Neural Band pinch/swipe gestures exist (no custom gestures). The hardware capture LED is Meta's; we cannot control it.
- **Apple Watch requires a paid Apple Developer Program membership** ($99/yr) for on-device install, background audio, App Groups, HealthKit, and mic permission. The 7-day free-provisioning path cannot ship reliable background audio. **No Python on watchOS** — it is Swift/Xcode, and it never talks to the bridge directly (the iPhone is egress).
- **Wear OS is Kotlin/Android Studio; no Python.** The watch relays through the paired Android phone via the Wearable Data Layer.
- **These three tracks cannot be built or tested in this repo at all.** Only the shared wire contract keeps them interoperable; a spec drift between the Python server and any native client surfaces only at integration time.

**Reachability / transport trade-offs (choose consciously):**
- **Cloudflare Tunnel terminates TLS at Cloudflare's edge** — Cloudflare *could* see decrypted transcript/audio bytes. The Bearer token authenticates the device but does not hide payloads from Cloudflare. Mitigations (optional client-side payload encryption) are awkward on the watch/glasses SDKs and are off by default. If that is unacceptable, **Tailscale** is the only E2E-private transport — but it does **not** work for the Meta relay or background watch uploads, so it covers only the generic phone client.
- **VPS deployment breaks local-first:** raw audio/photos/video would be transcribed and stored off your hardware. Documented, not recommended.
- Background upload from watches strongly prefers a **stable public HTTPS URL with a CA-signed cert**; self-signed certs are painful-to-impossible in iOS/Android background transfer, which pushes the default toward Cloudflare Tunnel over ad-hoc LAN HTTP.

**Server-side correctness risks (inside our control):**
- **STT is CPU-bound and serialized.** faster-whisper on CPU means a single-worker queue; without the 202/poll + bounded-queue backpressure (429 + `Retry-After`), a burst of long clips or video demux will stall ingest. This must ship with the audio phase, not after.
- **`transcribe_bytes` expects raw 16-bit LE PCM** (verified). Any container (opus/m4a/mp4) must be decoded first; ffmpeg is present in Docker but not guaranteed on a bare host — the decode path must fail loudly (415/422) rather than feed garbage to STT.
- **Confidence is an avg-logprob proxy (≤ 0), not a 0–1 score**, and it is **absent when STT is offloaded** to the whisper webservice (sentinel value). Downstream consumers must not treat it as a probability.
- **`add_utterance` returns `None` today** — a real prerequisite change, not an existing capability. Skipping it silently breaks any endpoint that echoes the new id.
- **FAISS `add` is single-writer under a lock and rewrites the index each call**; a high-rate capture stream (e.g. frequent location pings) embedded naively would thrash it. Location is manifest-only by default and near-empty transcripts are skipped for exactly this reason — keep those guards.
- **Redaction is best-effort and regex-based.** It reduces leakage to cloud LLMs; it is **not** anonymization — it misses names, addresses, spoken account numbers, and anything in images/audio. Photos/video must not go to a cloud LLM without explicit per-capture opt-in.

**Design reconciliation risk (must be resolved before coding, not during):**
- The facets disagree on **endpoint prefix** (`/ingest/*` vs `/v1/capture/*` vs `/v1/ingest/*`) and on **credential model** (shared `bridge_token` vs a `device_tokens` table). This plan picks `/ingest/*` and shared-token-for-MVP-then-per-device-later, but if implementers follow different facets verbatim they will build incompatible surfaces. Freeze these two choices first.

**Privacy/legal that is policy, not code:**
- Always-on ambient capture is deliberately **not** supported (background limits + consent design); every capture is user-initiated with a visible indicator. Recording others in **two-party-consent jurisdictions** may be unlawful without all-party consent — surfaced as a product acknowledgment, but the operator remains legally responsible. The app cannot determine bystander consent; short raw-media retention + audit trail + the erasure flow are the good-faith mitigations, not a guarantee.
- **DB-at-rest is not encrypted by the blob-GCM scheme** — transcripts/metadata in `jarvis.db` are only as protected as the host filesystem (FileVault/LUKS or SQLCipher would be a separate effort). Do not imply the DB is encrypted.

---

# Detailed facet designs



## A. Capture & Ingest Backend

: "# Capture & Ingest Backend

Design owner: `ingest-backend`. This section specifies the REST surface that receives audio/photos/video/notes/location from the Meta glasses phone app, Apple Watch (via its paired iPhone app), Wear OS (via its paired Android app), and a generic phone client, then turns each capture into a raw blob + manifest row + searchable note + FAISS memory entry.

Everything here is grounded in the existing repo. Verified integration points I build on:
- Bridge app factory: `app/bridge/api.py::create_app()` (FastAPI, adds `/health` and `/ws`), started by `app/supervisor.py::start_bridge()` on `127.0.0.1:8765`.
- Auth: `app/bridge/auth.py::validate_token(token)` / `get_token()`, backed by `Config.bridge_token` (`app/config.py`, auto-generated `secrets.token_urlsafe(32)`, persisted to `~/.jarvis/config.json`).
- STT: `app/audio/stt.py::transcribe_bytes(pcm_bytes, sample_rate) -> (text, confidence)` and `transcribe_audio(samples, sample_rate)`. Note: `transcribe_bytes` expects **raw 16-bit little-endian PCM mono** (`struct.unpack("<h")`), not WAV/opus. The ingest pipeline is responsible for decoding container formats down to PCM before calling it.
- Memory write path (mirrors `app/memory/facts.py`): `embed_text(text)` from `app/memory/embeddings.py` → `add(text, vector)` from `app/memory/faiss_index.py`. SQLite via `app/memory/sqlite_store.py` (thread-local conns, WAL, `ensure_schema()`).
- Notes: `app/skills/builtin/notes.py` writes `~/.jarvis/notes/<title>.md` (`NotesWriteSkill`, with `_safe_title` path-traversal guard). New captures become notes under this same dir.
- Privacy: `app/privacy/redaction.py::redact_pii(text)` and `app/privacy/audit.py::log_audit_event(...)`.
- Paths: `app/config.py` defines `JARVIS_HOME` (`~/.jarvis`), `DB_PATH`, `FAISS_DIR`, `LOGS_DIR`. I add `CAPTURES_DIR = JARVIS_HOME / \"captures\"`.

## 1. Where this lives (new sibling router on the existing bridge)

Add a new package `app/bridge/ingest/` and mount its router inside the existing `create_app()`. **Same process, same port 8765, same token** — no new server, so `start_bridge()` is unchanged except for one `include_router` call.

```
app/bridge/ingest/
  __init__.py
  router.py         # APIRouter, all /v1/capture/* endpoints
  auth.py           # HTTP header/bearer wrapper over bridge.auth.validate_token
  schemas.py        # Pydantic request/response models
  store.py          # blob writer + manifest (SQLite table + JSONL mirror)
  pipeline.py       # capture -> decode -> transcribe -> note -> memory
  idempotency.py    # idempotency-key cache + content-hash dedup
  media.py          # container decode (opus/m4a/wav -> PCM16 mono 16k)
```

Wire-up in `app/bridge/api.py::create_app()`:
```python
from app.bridge.ingest.router import router as ingest_router
app.include_router(ingest_router)   # prefix \"/v1/capture\" set on the APIRouter
```

CORS note: the existing middleware only allows `localhost`/`127.0.0.1`/`chrome-extension://`. Native phone/watch clients send no browser `Origin`, so CORS does not block them (CORS is browser-enforced). Do **not** widen `allow_origins` for native clients. For a browser-based phone PWA client, add its exact HTTPS origin.

### Auth (HTTP, reuses the bridge token)
`app/bridge/ingest/auth.py`:
```python
from fastapi import Header, HTTPException
from app.bridge.auth import validate_token

async def require_token(authorization: str = Header(default=\"\")) -> str:
    # Accept \"Bearer <token>\" or bare token; also allow X-Jarvis-Token.
    token = authorization[7:] if authorization.startswith(\"Bearer \") else authorization
    if not validate_token(token):
        raise HTTPException(status_code=401, detail=\"invalid_token\")
    return token
```
Every `/v1/capture/*` route depends on `require_token`. Missing/invalid token → **401**. This is the same shared secret the WS handshake already uses; on-device it is provisioned once via QR/paste (see the pairing story in the transport section, out of scope for this router).

## 2. On-disk data model under `~/.jarvis/captures/`

Add to `app/config.py`:
```python
CAPTURES_DIR = JARVIS_HOME / \"captures\"
CAPTURES_DB_PATH = JARVIS_HOME / \"jarvis.db\"     # reuse the existing DB
CAPTURES_MANIFEST_JSONL = CAPTURES_DIR / \"manifest.jsonl\"   # append-only mirror
```
Register `CAPTURES_DIR` in `_ensure_dirs()`.

Layout (blobs sharded by UTC date to keep directories small):
```
~/.jarvis/captures/
  blobs/
    2026-07-01/
      cap_01J8Z...  .opus        # raw uploaded bytes, unmodified
      cap_01J8Z...  .jpg
      cap_01J8Z...  .pcm16       # normalized PCM produced by media.py (audio only)
  manifest.jsonl                 # append-only, one JSON object per capture (mirror/export)
  tmp/                           # in-progress chunked uploads (see §7)
```

### Manifest — SQLite table (source of truth) in the existing `jarvis.db`
Added to `sqlite_store.ensure_schema()`:
```sql
CREATE TABLE IF NOT EXISTS captures (
    id            TEXT PRIMARY KEY,        -- \"cap_\" + ULID
    idempotency_key TEXT,                  -- client-supplied; unique per device
    device_id     TEXT NOT NULL,
    device_type   TEXT NOT NULL,           -- meta_glasses|apple_watch|wear_os|phone|unknown
    type          TEXT NOT NULL,           -- audio|photo|video|note|location|batch_child
    ts            REAL NOT NULL,           -- capture time (client), unix seconds UTC
    received_ts   REAL NOT NULL,           -- server receive time
    mime          TEXT,                    -- e.g. audio/opus, image/jpeg
    bytes         INTEGER,                 -- blob size
    blob_path     TEXT,                    -- absolute path under blobs/, NULL for note/location
    content_sha256 TEXT,                   -- hex digest of raw blob (dedup)
    geo_lat       REAL,
    geo_lon       REAL,
    geo_accuracy_m REAL,
    geo_label     TEXT,                    -- optional reverse-geocode/name from client
    transcript    TEXT,                    -- filled by pipeline for audio/video
    transcript_confidence REAL,            -- avg_logprob proxy from stt.py
    tags          TEXT,                    -- JSON array of strings
    note_path     TEXT,                    -- ~/.jarvis/notes/<title>.md once documented
    faiss_indexed INTEGER DEFAULT 0,       -- 1 once embedded into FAISS
    status        TEXT NOT NULL DEFAULT 'received',  -- received|processing|indexed|failed|duplicate
    error         TEXT,
    meta          TEXT                     -- JSON: client app version, codec, sample_rate, duration_ms, etc.
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_captures_idem
    ON captures(device_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_captures_sha ON captures(content_sha256);
CREATE INDEX IF NOT EXISTS idx_captures_ts ON captures(ts);
CREATE INDEX IF NOT EXISTS idx_captures_type ON captures(type);
```
The **JSONL mirror** (`manifest.jsonl`) is written append-only after each successful commit (same object shape as the row) so captures are exportable/greppable without opening SQLite and survive DB loss. SQLite is authoritative; JSONL is a mirror.

`store.py` helpers (thread-local conn via existing `sqlite_store._get_conn()` pattern):
`insert_capture(row: dict) -> None`, `update_capture(id, **fields) -> None`, `get_capture(id) -> dict|None`, `find_by_idem(device_id, key) -> dict|None`, `find_by_sha(sha) -> list[dict]`, `append_manifest_jsonl(row)`.

## 3. Common field names & envelope

All JSON bodies (and multipart metadata parts) share these field names:

| field | type | notes |
|---|---|---|
| `device_id` | str (required) | stable per-device id, e.g. `wearos-pixelwatch-abcd` |
| `device_type` | enum (required) | `meta_glasses` \\| `apple_watch` \\| `wear_os` \\| `phone` \\| `unknown` |
| `idempotency_key` | str (optional but recommended) | client-generated (ULID/UUID); also accepted as `Idempotency-Key` header |
| `ts` | float (optional) | client capture time, unix seconds UTC; server fills `received_ts` |
| `tags` | list[str] (optional) | free-form labels; used as note frontmatter + memory metadata |
| `geo` | object (optional) | `{lat, lon, accuracy_m, label}` |
| `meta` | object (optional) | codec/sample_rate/duration_ms/app_version passthrough |

Standard success envelope:
```json
{ \"ok\": true, \"capture_id\": \"cap_01J8Z...\", \"status\": \"indexed\", \"duplicate\": false }
```
Standard error envelope: `{ \"ok\": false, \"error\": \"<code>\", \"detail\": \"<human msg>\" }`.

## 4. Endpoints

All under prefix `/v1/capture`. All require `require_token`. All accept an `Idempotency-Key` header (or `idempotency_key` body field).

### 4.1 `POST /v1/capture/audio`  (short/complete clips ≤ 25 MB)
`multipart/form-data`:
- `file`: the audio blob (`audio/opus`, `audio/m4a`, `audio/wav`, or `audio/l16` raw PCM).
- `metadata`: JSON string with the common envelope + `mime`, `meta.sample_rate`, `meta.duration_ms`, `meta.channels`.

Behavior: persist raw blob → `media.py` decodes to **PCM16 mono 16 kHz** → `stt.transcribe_bytes(pcm, 16000)` → `transcript` + `transcript_confidence` → documented as note + FAISS entry (§5).

Response **201 Created**:
```json
{ \"ok\": true, \"capture_id\": \"cap_...\", \"type\": \"audio\",
  \"transcript\": \"...\", \"transcript_confidence\": -0.21,
  \"note_path\": \"/Users/.../.jarvis/notes/capture-2026-07-01-1530-cap_....md\",
  \"status\": \"indexed\", \"duplicate\": false }
```
- **200 OK** (not 201) when returned from the idempotency/dedup cache (`\"duplicate\": true`).
- **202 Accepted** if transcription is deferred to the background worker (large clip / worker busy): body has `status: \"processing\"` and no transcript yet; client polls `GET /v1/capture/{id}`.

### 4.2 `POST /v1/capture/photo`  and  `POST /v1/capture/video`
`multipart/form-data`: `file` (`image/jpeg`,`image/png`,`image/heic` / `video/mp4`) + `metadata`.
- Photo: stored, manifested. If `Config.vision_enabled()` (existing flag) a caption is requested via the existing vision path and stored in `transcript` (reused as the searchable text); otherwise the note text is `\"[photo] <geo_label/tags/filename>\"`. Photo never blocks on vision — caption is best-effort, note is written either way.
- Video: stored; audio track is demuxed by `media.py` (ffmpeg) to PCM16 and transcribed exactly like audio. Video always returns **202** and processes in the background (transcription is slow); poll `GET /v1/capture/{id}`.
- Meta glasses reality check: the developer app runs **on the paired phone**; the phone relays photo/video-stream frames and audio. This endpoint receives those relayed blobs from the phone app — it does not talk to the glasses directly. Continuous video *streaming* from glasses should be chunked (§7), not sent as one giant file.

Response 201 (photo) / 202 (video), same envelope.

### 4.3 `POST /v1/capture/note`  (JSON, no blob)
```json
{ \"device_id\":\"...\", \"device_type\":\"phone\",
  \"idempotency_key\":\"01J...\", \"ts\":1751385600.0,
  \"title\": \"optional — else auto\", \"text\": \"buy cable for the studio\",
  \"tags\": [\"todo\",\"studio\"], \"geo\": {\"lat\":..,\"lon\":..,\"label\":\"Home\"} }
```
`text` required. Straight to note + memory (no STT). Response **201**.

### 4.4 `POST /v1/capture/location`  (JSON, no blob)
```json
{ \"device_id\":\"...\", \"device_type\":\"apple_watch\", \"ts\":...,
  \"geo\": {\"lat\":37.77,\"lon\":-122.41,\"accuracy_m\":8.0,\"label\":\"Ferry Building\"},
  \"tags\":[\"checkin\"] }
```
`geo.lat`/`geo.lon` required. Stored as a `type=location` manifest row. By default location pings are **manifest-only** (not embedded into FAISS, to avoid flooding memory). A location row *is* embedded when it carries `tags` or a `label` (documented as `\"At <label> (lat,lon)\"`). Response **201**.

### 4.5 `POST /v1/capture/batch`  (offline flush from watch/glasses)
Watches and glasses buffer while off-network, then flush. Body:
```json
{ \"device_id\":\"...\", \"device_type\":\"wear_os\",
  \"items\": [ {\"type\":\"note\", ...}, {\"type\":\"location\", ...}, {\"type\":\"audio\",\"upload_ref\":\"cap_tmp_...\"} ] }
```
- Inline note/location items are processed directly. Audio/photo/video in a batch reference a prior chunked/binary upload via `upload_ref` (you cannot embed large binaries in JSON). Each item carries its own `idempotency_key`; the batch itself is **not** atomic — per-item results are returned.
- Max 500 items per batch; oversized → **413**.
Response **207 Multi-Status**:
```json
{ \"ok\": true, \"results\": [
   {\"idempotency_key\":\"..\",\"capture_id\":\"cap_..\",\"status\":\"indexed\",\"duplicate\":false},
   {\"idempotency_key\":\"..\",\"error\":\"unsupported_media\",\"detail\":\"...\"}
]}
```

### 4.6 Chunked upload for long audio (streaming)
- `POST /v1/capture/audio/init` → JSON `{device_id, device_type, idempotency_key, mime, total_bytes?, meta}` → **201** `{ \"upload_id\": \"cap_tmp_01J...\", \"chunk_size\": 1048576 }`.
- `PUT /v1/capture/audio/{upload_id}/chunk/{n}` → raw binary body, headers `Content-Range` and `X-Chunk-Sha256`. Appends to `captures/tmp/<upload_id>.part`. Idempotent per `n` (re-PUT of same `n` with same sha is a no-op → **200**). Bad sha → **422**; gap in `n` on complete → **409**.
- `POST /v1/capture/audio/{upload_id}/complete` → seals `.part` → moves to `blobs/<date>/<id>.<ext>` → runs the pipeline (transcribe long audio) → **202** then poll, or **201** if fast.
- `DELETE /v1/capture/audio/{upload_id}` → abort, delete temp. **204**.

### 4.7 `GET /v1/capture/{id}`  (status/poll) and `GET /v1/capture?since=&type=&limit=`
- `GET /v1/capture/{id}` → **200** full manifest row (incl. `status`, `transcript`, `note_path`), **404** if unknown.
- `GET /v1/capture?since=<unix>&type=audio&limit=100` → **200** list, newest first, for client reconciliation / \"what did I capture today\".

### 4.8 `GET /v1/capture/health`
Lightweight readiness (STT model loadable? captures dir writable? DB reachable?) → **200** `{ \"ok\": true, \"stt_ready\": true, \"pending\": 3 }`. Separate from the bridge's existing `/health`.

### Status codes summary
`201` created & fully processed · `200` served from idempotency/dedup cache or GET · `202` accepted, processing async (poll) · `204` deleted/aborted · `207` batch per-item · `401` bad/missing token · `409` idempotency-key reused with a *different* body, or chunk gap · `413` blob/batch too large · `415` unsupported media type · `422` validation / bad chunk sha / undecodable audio · `429` too many in-flight uploads (backpressure) · `500` internal, `503` STT/embeddings model not ready.

## 5. Capture → searchable note → FAISS memory (`pipeline.py`)

The core `ingest(capture_row, pcm_or_none)` steps, run inline for small/text captures and on the background worker for large ones:

1. **Persist raw blob** (already done by the route before pipeline) and set `status='processing'`.
2. **Decode** (audio/video only): `media.py.to_pcm16_mono16k(blob_path, mime) -> bytes`. Uses `ffmpeg` (already available in the Docker image) for opus/m4a/mp4; passes WAV/PCM through with a lightweight header strip. If decode fails → `status='failed'`, `error='decode'`, **422** to caller (or record on the row for async).
3. **Transcribe**: `text, conf = app.audio.stt.transcribe_bytes(pcm, 16000)`. Store `transcript`, `transcript_confidence`. (For photos with vision enabled, `transcript` = caption instead.)
4. **Redact for documentation**: run `redact_pii(text)` from `app/privacy/redaction.py` to produce the **note body and the embedded text**. The raw un-redacted transcript stays only in the local `captures` row/blob; anything that could later be sent to a cloud LLM goes through redaction first. This matches the repo's existing \"redact before cloud\" posture.
5. **Document as a note** — reuse the existing notes convention (write directly into `~/.jarvis/notes/`, honoring `notes._safe_title`):
   - Title: client `title` if valid, else `capture-<YYYY-MM-DD-HHMM>-<capture_id>`.
   - Body (Markdown with frontmatter so it's greppable and human-readable):
     ```markdown
     ---
     capture_id: cap_01J...
     device: wear_os (wearos-pixelwatch-abcd)
     ts: 2026-07-01T15:30:00Z
     type: audio
     geo: 37.77,-122.41 (Ferry Building)
     tags: [meeting, studio]
     confidence: -0.21
     ---
     <redacted transcript / note text>
     ```
   - Set `note_path` on the manifest row.
6. **Embed into FAISS memory** (mirrors `app/memory/facts.py`):
   ```python
   from app.memory.embeddings import embed_text
   from app.memory.faiss_index import add as faiss_add
   mem_text = f\"[{device_type} {type} {geo_label}] {redacted_text}\"  # tags appended
   faiss_add(mem_text, embed_text(mem_text))
   ```
   Set `faiss_indexed=1`. This makes the capture retrievable by the existing `app/memory/retrieval.py` semantic search the assistant already uses, so \"what did I note at the studio?\" surfaces it. Skip embedding for bare location pings (§4.4) and for empty/near-empty transcripts (`len(redacted_text.strip()) < 3`).
7. **Also record an utterance** so it enters conversational memory/summarization: `sqlite_store.add_utterance(role=\"capture\", text=redacted_text, meta={\"capture_id\":..., \"device_type\":..., \"type\":...})`. (`role` is a free-text column, so `\"capture\"` is safe.)
8. **Audit**: `log_audit_event(\"capture_ingest\", action=type, detail=f\"{device_type}:{capture_id}\", risk_tier=\"data_ingest\", metadata={\"bytes\":.., \"duplicate\":..})`.
9. `status='indexed'`, `update_capture(...)`, `append_manifest_jsonl(row)`.

Failures at any step set `status='failed'` + `error=<step>`; the row and raw blob are retained for retry (`POST /v1/capture/{id}/retry` — optional, thin wrapper re-running from step 2).

## 6. Idempotency & dedup (`idempotency.py`)

Two independent layers:

**A. Idempotency key (exactly-once for retried requests).** Keyed on `(device_id, idempotency_key)`, enforced by the unique index. On `POST`:
- No prior row → process normally.
- Prior row with the **same** request fingerprint (`sha256` of blob for binary, or `sha256` of canonical JSON for note/location) → return the **stored result** with `duplicate=true`, **200**. Safe for flaky mobile networks and batch re-flush.
- Prior row with a **different** fingerprint (key reused for different content) → **409** `idempotency_key_conflict`. Keys are cached in the `captures` table itself (no separate store); a short in-memory LRU (`{(device_id,key): capture_id}`, ~10k entries) fronts it to avoid a DB hit on the hot path.

**B. Content dedup (same clip captured twice, different keys).** `content_sha256` over raw blob bytes (streamed, so no full in-memory load). Before running the pipeline, `find_by_sha(sha)`:
- Exact blob match within a **48h window** and same `device_id` → mark new row `status='duplicate'`, point it at the existing `note_path`/FAISS entry (no re-transcribe, no re-embed), return `duplicate=true`, **200**.
- Outside the window or different device → treated as a new capture (same content can legitimately be recaptured later).
Note/location dedup uses `sha256` of the normalized text+geo instead of a blob.

## 7. Size limits & backpressure

- Single-request `POST /audio|/photo`: **25 MB**; `/video`: **100 MB**; over → **413**. Longer audio/video must use the chunked path (§4.6), which has no fixed total cap but a per-chunk cap of **1 MB** and a `tmp/` disk-usage ceiling (default 2 GB; **507** when exceeded).
- `/note` text: 64 KB; `/batch`: 500 items / 4 MB JSON.
- Concurrency: transcription is CPU-bound (`faster-whisper` on CPU per `stt.py`). A single-worker `asyncio`-offloaded queue (thread executor) serializes STT; a bounded queue (default depth 32) returns **429** with `Retry-After` when full, and clips are accepted as **202** and drained by the worker. Config via new env `JARVIS_INGEST_MAX_INFLIGHT`, `JARVIS_INGEST_QUEUE_DEPTH`, `JARVIS_CAPTURE_MAX_AUDIO_MB`.

## 8. New config keys (`app/config.py`, env-driven like the rest)

```python
CAPTURES_DIR                          # ~/.jarvis/captures (add to _ensure_dirs)
Config.capture_max_audio_mb()         # JARVIS_CAPTURE_MAX_AUDIO_MB     default 25
Config.capture_max_video_mb()         # JARVIS_CAPTURE_MAX_VIDEO_MB     default 100
Config.capture_chunk_size()           # JARVIS_CAPTURE_CHUNK_BYTES      default 1048576
Config.ingest_queue_depth()           # JARVIS_INGEST_QUEUE_DEPTH       default 32
Config.ingest_dedup_window_s()        # JARVIS_INGEST_DEDUP_WINDOW_S    default 172800
Config.capture_embed_locations()      # JARVIS_CAPTURE_EMBED_LOCATIONS  default false
```
No new secret is needed — reuse `Config.bridge_token`.

## 9. What can be built now, in-repo (honest scope)

**Fully buildable today, no external device required** (server-side is device-agnostic — it just receives HTTP):
- The entire `app/bridge/ingest/` package, the `captures` table in `sqlite_store.ensure_schema()`, `CAPTURES_DIR`, and the JSONL manifest.
- `POST /note`, `/location`, `/batch`, `GET /{id}`, `GET /`, `/health`, idempotency + dedup — all pure-Python, testable with `httpx`/`pytest` (the repo already has a `tests/` suite incl. `test_bridge_ws.py`).
- The audio pipeline against `transcribe_bytes` using a local WAV/PCM fixture (no phone needed). Chunked upload can be exercised with `curl`/pytest.
- Note-writing and FAISS embedding reuse `notes`, `embeddings.embed_text`, `faiss_index.add`, `sqlite_store` verbatim — proven paths (`facts.py` already does the embed+add pair).
- `redact_pii` + `log_audit_event` wiring — already present.

**Needs a small dependency, still in-repo:** `media.py` container decode relies on **ffmpeg** for opus/m4a/mp4 → PCM. It is present in the Docker image; for host runs, guard with a clear **415/422** \"install ffmpeg\" error. Photo captioning depends on the existing `Config.vision_enabled()` path — optional, degrades to a filename/geo note.

**Cannot be built in this repo (out of scope for `ingest-backend`, they are the clients):**
- The Meta glasses phone app (Wearables Device Access Toolkit — public developer *preview*, runs on the paired iOS/Android phone, **no publishing to the public** during preview; personal/org test channels only). It POSTs relayed audio/photo/video to these endpoints.
- The Apple Watch → iPhone app (Swift/SwiftUI, `AVAudioRecorder`, `WatchConnectivity` `transferFile`/`sendMessage`; **no Python on watchOS**). The iPhone app is the HTTP client.
- The Wear OS → Android app (Kotlin, `AudioRecord`/`MediaRecorder`, Wearable Data Layer). The Android phone is the HTTP client.
- **On-the-go reachability:** these clients reach `:8765` on the home LAN only when local. Off-LAN requires Tailscale (WireGuard mesh), a Cloudflare Tunnel (`cloudflared` container, public HTTPS, no open ports), or deploying this ingest backend to a cloud VPS via the existing Docker service plane. That transport layer is separate from this router — the router is identical regardless of how the request arrives, and the bridge token is the only auth boundary it enforces.

## 10. Minimal build order (checklist)
1. Add `CAPTURES_DIR` + config getters to `app/config.py`; register in `_ensure_dirs()`.
2. Add the `captures` table + indexes to `sqlite_store.ensure_schema()`; add `store.py` helpers.
3. Implement `idempotency.py` (LRU + unique-index lookups) and `media.py` (ffmpeg decode + WAV/PCM passthrough).
4. Implement `pipeline.ingest()` (§5) reusing `transcribe_bytes`, `redact_pii`, notes write, `embed_text`+`faiss_add`, `add_utterance`, `log_audit_event`.
5. Implement `router.py` endpoints (§4) + `auth.require_token`; `include_router` in `create_app()`.
6. Add the bounded background STT queue + 202/poll for large/video.
7. Tests: note/location happy path, audio via PCM fixture, idempotency replay (200+duplicate), sha dedup, 401/413/415/422/409, chunked upload assembly.
"


## B. Offline-First Capture & Sync

## Offline-First Capture + Sync (design owner: offline-sync)

This section specifies the offline-first capture queue and the resumable, idempotent, chunked ingest protocol that every on-the-go client (Meta glasses relay app, Apple Watch's paired iPhone, Wear OS's paired phone, and the generic phone client) uses to deliver captured audio, photos, video, notes, and location into Jarvis's existing memory/STT plane. It defines the exact HTTP contract, on-device queue, ordering + at-least-once + dedup semantics, backpressure, retry/backoff, a manifest/sync-cursor endpoint, conflict handling, and battery/data policies.

### 0. Where this plugs into the existing system (ground truth)

- **Server**: the FastAPI "bridge" already runs on `:8765` with `create_app()` in `app/bridge/api.py` and token auth in `app/bridge/auth.py:validate_token(token)` comparing against `get_config().bridge_token` (a `secrets.token_urlsafe(32)` persisted in `~/.jarvis/config.json`). We add a new REST router `app/bridge/ingest.py` and mount it in `create_app()`; we reuse the exact same token.
- **Auth**: today the WS handshake sends `{"type":"auth","token":...}`. For REST we carry the same secret in an `Authorization: Bearer <bridge_token>` header, validated by the same `validate_token()` function. No new auth system is invented.
- **STT**: `app/audio/stt.py` exposes `transcribe_bytes(pcm_bytes, sample_rate)` and `transcribe_audio(samples, sample_rate)`. Ingested audio is handed to `transcribe_bytes` after assembly.
- **Memory**: `app/memory/sqlite_store.py` (SQLite at `~/.jarvis/jarvis.db`, WAL, thread-local connections, float `time.time()` timestamps) + FAISS in `~/.jarvis/faiss/`. Notes skill writes `~/.jarvis/notes/`. Transcribed text and notes land in `utterances`/`facts`/notes exactly as local capture does.
- **Privacy**: `app/privacy/audit.py:log_audit_event(...)` and `app/privacy/redaction.py:redact_pii(...)` already exist and are called on every ingest.
- **Transport reachability** (ground truth): on the home LAN the client hits `http://<host>:8765` directly. Away from home the client reaches the same bridge over a **Tailscale** tailnet address (`http://<magicdns-name>:8765`) or a **Cloudflare Tunnel** public HTTPS hostname fronting `:8765`, or a VPS-hosted copy of the ingest backend. The protocol below is transport-agnostic; the client only needs a reachable base URL + the bearer token.

New files introduced by this design:

```
app/bridge/ingest.py           # REST router: sessions, chunks, batch, commit, manifest, cursor
app/sync/__init__.py
app/sync/store.py              # server-side ingest tables + dedup + cursor (new SQLite tables in jarvis.db)
app/sync/assembler.py          # reassembles chunks -> blob in ~/.jarvis/ingest/blobs, then routes
app/sync/router_ingest.py      # routes committed items to STT / notes / memory / vision
~/.jarvis/ingest/incoming/     # server: partial chunk parts, per upload_id
~/.jarvis/ingest/blobs/        # server: assembled blobs (audio/photo/video) prior to processing
```

The **client-side queue** is per-platform (no Python on watchOS/Wear OS), but all clients implement the identical wire protocol:

```
iOS/watchOS client:  <AppSupport>/JarvisSync/queue.sqlite  + blobs/   (Swift, GRDB/SQLite)
Android/Wear client: <filesDir>/jarvis_sync/queue.db       + blobs/   (Kotlin, Room/SQLite)
Meta glasses:        the paired iOS/Android phone app owns the queue (glasses are NOT
                     programmable; the Device Access Toolkit relays sensor data to the phone
                     app, which enqueues exactly like the native phone client)
```

---

### 1. Core model: items, chunks, idempotency

Everything captured is an **item** with a stable, client-generated identity. The unit of dedup and idempotency is the item, keyed by a client-chosen `client_item_id` (a UUIDv4/ULID) plus the `device_id`.

**Item kinds** (`kind`): `audio`, `photo`, `video`, `note`, `location`.

- `note` and `location` are small and inlined (no chunking) via the **batch** endpoint.
- `audio`, `photo`, `video` are blobs uploaded via the **session → chunk → commit** flow (resumable, chunked).

**Idempotency key** (the string the server dedups on):

```
idem_key = sha256(device_id + "|" + client_item_id)   # hex, lowercase
```

The client sends `client_item_id`; the server derives and stores `idem_key`. Re-sending the same `client_item_id` from the same `device_id` is a no-op that returns the original server result (at-least-once delivery, exactly-once effect).

**Content hash** (integrity + secondary dedup): `content_sha256` over the full assembled blob (or over the canonical JSON for notes/location). The client computes it before upload; the server verifies after assembly and rejects on mismatch.

**Ordering**: each item carries a monotonic per-device `seq` (uint64, strictly increasing, never reused) and `captured_at` (client clock, epoch seconds, float — matching `time.time()` convention). The server orders committed items by `(device_id, seq)`. `seq` gaps are tolerated (an item may be dropped by the user before it uploads); the manifest reports the highest contiguous `seq` acked so the client knows what to prune. Ordering is *best-effort for processing* and *authoritative for the cursor*: items are processed as they commit (out of order is fine because each is self-contained), but the sync cursor only advances past `seq` N once all items ≤ N are terminal.

---

### 2. HTTP contract

Base path: `/v1/ingest`. All requests require `Authorization: Bearer <bridge_token>`; a missing/invalid token returns `401`. All bodies are JSON except chunk `PUT` (raw octet-stream). All timestamps are epoch seconds (float, UTC). Server clock is authoritative for `server_recv_at`.

Common error envelope:

```json
{ "error": { "code": "chunk_hash_mismatch", "message": "...", "retryable": false } }
```

`retryable=true` → client should retry with backoff; `retryable=false` → client must not retry the identical request (fix or drop).

#### 2.1 `POST /v1/ingest/session` — open a resumable upload (blobs only)

Idempotent create. Re-posting the same `client_item_id` returns the existing session and its current `received_chunks` (so a client that lost its `upload_id` can recover).

Request:

```json
{
  "device_id": "watch-3f9a",
  "device_kind": "apple_watch",
  "client_item_id": "01JABCD... (ULID)",
  "seq": 10427,
  "kind": "audio",
  "captured_at": 1751330000.123,
  "content_sha256": "9f2c…",
  "total_bytes": 524288,
  "chunk_size": 262144,
  "mime": "audio/L16;rate=16000;channels=1",
  "meta": {
    "sample_rate": 16000, "channels": 1, "codec": "pcm_s16le",
    "duration_ms": 16384, "lat": 37.77, "lon": -122.41, "loc_acc_m": 12.0,
    "source": "watch_mic", "app_ver": "1.4.2"
  }
}
```

Response `201` (or `200` on idempotent replay):

```json
{
  "upload_id": "up_7Qk…",
  "client_item_id": "01JABCDER…",
  "idem_key": "3ab9…",
  "chunk_size": 262144,
  "total_chunks": 2,
  "received_chunks": [0],
  "expires_at": 1751416400.0,
  "status": "open"
}
```

- If the item was already fully committed, response is `200` with `"status":"committed"` and the stored `item` (see §2.5) — the client skips straight to pruning.
- `chunk_size` is server-confirmed; the server may clamp the client's requested size to `[64 KiB, 4 MiB]` and echo the effective value. The client MUST use the echoed size.
- `mime` for audio uses RFC-2586-style `audio/L16;rate=…` so the assembler knows to feed `transcribe_bytes(pcm_bytes, sample_rate)` directly; other codecs are decoded first (see §6).

#### 2.2 `PUT /v1/ingest/session/{upload_id}/chunk/{index}` — upload one chunk (resumable)

Raw body = the chunk bytes. Headers:

```
Content-Type: application/octet-stream
Content-Length: <bytes>
X-Chunk-Sha256: <hex sha256 of THIS chunk>
```

- `index` is 0-based. Chunks may arrive **in any order and be retried** any number of times.
- Server verifies `X-Chunk-Sha256`; on mismatch returns `422 chunk_hash_mismatch` (`retryable:true`, since a re-read may succeed).
- Writing an already-received, hash-identical chunk returns `200` (idempotent). Writing a *different* body to an already-received index returns `409 chunk_conflict` (`retryable:false`).
- Partial parts are written to `~/.jarvis/ingest/incoming/{upload_id}/{index}.part`.

Response `200`:

```json
{ "upload_id":"up_7Qk…", "index":1, "received_chunks":[0,1], "missing_chunks":[], "bytes_received":524288 }
```

`Range`-style resume: the client discovers what's missing either from this response or from `GET /v1/ingest/session/{upload_id}` (below). It only re-sends `missing_chunks`.

#### 2.3 `GET /v1/ingest/session/{upload_id}` — resume probe

Returns `{ status, received_chunks, missing_chunks, total_chunks, expires_at }`. Used after a cold start / network flap so the client resumes instead of restarting the upload.

#### 2.4 `POST /v1/ingest/session/{upload_id}/commit` — finalize

Body optional (`{}`). Server:

1. Verifies all chunks present; if not → `409 incomplete_upload` with `missing_chunks` (`retryable:true`).
2. Assembles parts in index order into `~/.jarvis/ingest/blobs/{idem_key}.<ext>`.
3. Verifies assembled `content_sha256` against the session value; mismatch → `422 content_hash_mismatch` (`retryable:false`; the client must re-open a fresh session with corrected bytes).
4. Inserts the item into `ingest_items` (see §4) with `status='committed'`; this INSERT is guarded by `UNIQUE(idem_key)` so a duplicate commit is a no-op returning the existing row.
5. Enqueues processing (STT/notes/memory/vision, §6) asynchronously.
6. Calls `log_audit_event("ingest_commit", action=kind, detail=idem_key, metadata={device_id, seq})`.

Response `200`:

```json
{
  "item": {
    "idem_key":"3ab9…","client_item_id":"01JAB…","device_id":"watch-3f9a",
    "seq":10427,"kind":"audio","status":"committed",
    "server_recv_at":1751330005.9,"content_sha256":"9f2c…",
    "duplicate": false
  }
}
```

On idempotent replay `duplicate:true` and the original `server_recv_at` is preserved. Deleting incoming parts happens after successful commit; blobs are retained until processing finishes (§6), then optionally purged per retention policy.

#### 2.5 `POST /v1/ingest/batch` — small items (notes, location, tiny audio) in one shot

For items that are small enough to inline (default threshold: ≤ 256 KiB, and always for `note`/`location`). One request carries an ordered array; each element is independently idempotent. This is the primary battery/data-saver path (many small items in one flush).

Request:

```json
{
  "device_id":"pixelwatch-01","device_kind":"wear_os",
  "items":[
    {
      "client_item_id":"01JB…","seq":881,"kind":"note",
      "captured_at":1751330100.0,
      "content_sha256":"aa..","payload":{"text":"remember to email Dana about the venue"},
      "meta":{"lat":37.77,"lon":-122.41}
    },
    {
      "client_item_id":"01JC…","seq":882,"kind":"location",
      "captured_at":1751330160.0,"content_sha256":"bb..",
      "payload":{"lat":37.7793,"lon":-122.4192,"acc_m":8.0,"speed_mps":1.2}
    },
    {
      "client_item_id":"01JD…","seq":883,"kind":"audio",
      "captured_at":1751330200.0,"content_sha256":"cc..",
      "mime":"audio/L16;rate=16000;channels=1",
      "payload":{"b64":"<base64 pcm, ≤256KiB>","sample_rate":16000}
    }
  ]
}
```

Response `200` — per-item result, order-preserving, so a partial failure never blocks the rest:

```json
{
  "results":[
    {"client_item_id":"01JB…","idem_key":"…","status":"committed","seq":881,"duplicate":false},
    {"client_item_id":"01JC…","idem_key":"…","status":"committed","seq":882,"duplicate":true},
    {"client_item_id":"01JD…","idem_key":"…","status":"rejected",
     "error":{"code":"payload_too_large","message":"use session upload","retryable":false}}
  ],
  "accepted": 2, "rejected": 1
}
```

The whole request is safe to retry: committed items replay as `duplicate:true`, rejected ones stay rejected. `content_sha256` for `note`/`location` is over the canonical (sorted-key, UTF-8) JSON of `payload`.

#### 2.6 `GET /v1/ingest/manifest` — sync cursor + backpressure state

The client's source of truth for "what has the server durably accepted, and may I keep sending?"

Request query: `?device_id=watch-3f9a&since_seq=10400` (optional `since_seq`).

Response `200`:

```json
{
  "device_id":"watch-3f9a",
  "server_time":1751330400.0,
  "acked_through_seq":10426,
  "known_seqs_gt_since":[10427],
  "pending_upload_ids":[{"upload_id":"up_7Qk…","seq":10427,"missing_chunks":[1]}],
  "backpressure":{
    "accept":true,
    "queue_depth":37,
    "soft_limit":500,
    "hard_limit":2000,
    "retry_after_s":0,
    "max_inflight_uploads":3,
    "max_batch_items":64,
    "max_batch_bytes":262144
  },
  "policy":{
    "defer_video_to_wifi":true,
    "batch_window_s":120,
    "large_item_bytes":1048576
  }
}
```

- **`acked_through_seq`** = highest contiguous `seq` for which every item is terminal (`committed`/`processed`/`rejected`). The client MAY delete local copies of everything with `seq ≤ acked_through_seq` (§3, prune step). This is the cursor.
- **`backpressure.accept=false`** with `retry_after_s > 0` tells the client to stop opening new uploads and sleep (see §7). The server sets this when `queue_depth ≥ hard_limit` or disk/processing is saturated.
- **`policy`** is server-pushed configuration so battery/data rules (§8) can be tuned centrally without shipping new client builds.

#### 2.7 `DELETE /v1/ingest/item/{idem_key}` — client-initiated retraction

Best-effort. If the item hasn't been processed into memory yet, it's removed pre-processing. If already processed, the server records a tombstone and issues the same erasure path already used locally (consistent with `clear_audit_log`/GDPR erasure hooks). Returns `200 {"status":"tombstoned"|"deleted"}`.

---

### 3. On-device queue (client), step by step

State machine per item: `PENDING → UPLOADING → COMMITTED → ACKED → PRUNED` (with `FAILED_RETRYABLE` and `DEAD` branches).

Client SQLite schema (identical fields across iOS/Android; names below):

```sql
CREATE TABLE outbox (
  client_item_id TEXT PRIMARY KEY,   -- ULID
  seq            INTEGER NOT NULL,    -- monotonic per device, from a persisted counter
  kind           TEXT NOT NULL,       -- audio|photo|video|note|location
  captured_at    REAL NOT NULL,
  blob_path      TEXT,                -- null for inlined note/location
  content_sha256 TEXT NOT NULL,
  total_bytes    INTEGER NOT NULL,
  mime           TEXT,
  meta_json      TEXT NOT NULL,
  state          TEXT NOT NULL DEFAULT 'PENDING',
  upload_id      TEXT,                -- once a session is opened
  next_attempt_at REAL NOT NULL DEFAULT 0,
  attempts       INTEGER NOT NULL DEFAULT 0,
  requires_wifi  INTEGER NOT NULL DEFAULT 0,  -- large video defers to Wi-Fi
  priority       INTEGER NOT NULL DEFAULT 5   -- notes/location=1 (send first), video=8
);
CREATE INDEX outbox_ready ON outbox(state, next_attempt_at, priority, seq);
```

**Capture (producer)** — runs on the capture thread; never blocks on network:
1. Assign `seq = ++persisted_counter` (durable, survives reboots; never reused).
2. Write the blob to `blobs/` (for audio/photo/video) or serialize the payload (note/location).
3. Compute `content_sha256`.
4. Set `requires_wifi = (kind=='video' && total_bytes > policy.large_item_bytes)` and `priority` per kind.
5. Insert `PENDING`. Done — capture returns immediately.

**Sync worker (consumer)** — a single background task (iOS `BGProcessingTask` / `URLSession` background config; Android `WorkManager` with `NetworkType.CONNECTED`/`UNMETERED`). Loop:
1. Fetch `GET /manifest`; honor `backpressure` and `policy`. If `accept=false`, sleep `retry_after_s` and re-poll.
2. Select ready items: `state IN ('PENDING','FAILED_RETRYABLE') AND next_attempt_at ≤ now AND (requires_wifi=0 OR on_unmetered_wifi)`, ordered by `priority, seq`, limited to `max_inflight_uploads`.
3. **Small items** → coalesce up to `max_batch_items`/`max_batch_bytes` into one `POST /batch`. **Blobs** → `POST /session`, then `PUT` each `missing_chunk` (from the session/probe response), then `POST /commit`.
4. On `commit`/`batch` success → mark `COMMITTED`.
5. Periodically (or after a flush) re-fetch `/manifest`; for every local item with `seq ≤ acked_through_seq`, delete its blob + row → `PRUNED`. This closes the at-least-once loop: the client keeps the item until the server proves durability via the cursor.

**Crash safety**: because `seq`, `content_sha256`, and `client_item_id` are all persisted before any network I/O, a crash mid-upload resumes via `GET /session/{upload_id}` (§2.3) and re-`PUT`s only missing chunks. A crash after commit but before prune simply re-commits (returns `duplicate:true`) and then prunes.

---

### 4. Server-side storage, dedup, ordering (`app/sync/store.py`)

New tables in the existing `~/.jarvis/jarvis.db` (reusing the WAL, thread-local `_get_conn()` pattern from `sqlite_store.py`, and float `time.time()` timestamps):

```sql
CREATE TABLE IF NOT EXISTS ingest_sessions (
  upload_id     TEXT PRIMARY KEY,
  idem_key      TEXT NOT NULL UNIQUE,
  device_id     TEXT NOT NULL,
  client_item_id TEXT NOT NULL,
  seq           INTEGER NOT NULL,
  kind          TEXT NOT NULL,
  content_sha256 TEXT NOT NULL,
  total_bytes   INTEGER NOT NULL,
  chunk_size    INTEGER NOT NULL,
  total_chunks  INTEGER NOT NULL,
  received_mask BLOB NOT NULL,          -- bitmap of received chunk indices
  mime          TEXT,
  meta          TEXT,
  status        TEXT NOT NULL DEFAULT 'open',  -- open|committed|expired
  created_at    REAL NOT NULL,
  expires_at    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS ingest_items (
  idem_key      TEXT PRIMARY KEY,       -- dedup key: sha256(device_id|client_item_id)
  device_id     TEXT NOT NULL,
  client_item_id TEXT NOT NULL,
  seq           INTEGER NOT NULL,
  kind          TEXT NOT NULL,
  content_sha256 TEXT NOT NULL,
  blob_path     TEXT,
  payload       TEXT,                   -- inlined note/location JSON
  mime          TEXT,
  meta          TEXT,
  captured_at   REAL NOT NULL,
  server_recv_at REAL NOT NULL,
  status        TEXT NOT NULL DEFAULT 'committed', -- committed|processing|processed|rejected|tombstoned
  processed_at  REAL,
  error         TEXT,
  UNIQUE(device_id, client_item_id)     -- secondary guard; idem_key is primary
);
CREATE INDEX IF NOT EXISTS ingest_items_order ON ingest_items(device_id, seq);

CREATE TABLE IF NOT EXISTS ingest_cursors (
  device_id        TEXT PRIMARY KEY,
  acked_through_seq INTEGER NOT NULL DEFAULT 0,
  updated_at       REAL NOT NULL
);
```

**Dedup**: every commit/batch insert is `INSERT ... ON CONFLICT(idem_key) DO NOTHING` then `SELECT` the row. Same `client_item_id` never produces two items and never re-triggers processing. `content_sha256` gives a *secondary* dedup signal (a client that regenerated a `client_item_id` for byte-identical content can be de-duplicated by a background job, but the primary contract is `idem_key`).

**Cursor advance**: after any item reaches a terminal status, a small routine walks `ingest_items` for that `device_id` from `acked_through_seq+1` upward while each successive `seq` exists and is terminal, and updates `ingest_cursors.acked_through_seq` to the last such `seq`. This is what `/manifest` returns.

**Ordering guarantee**: processing is per-item and self-contained, so items are processed as soon as they commit (concurrency-safe). The *cursor* is strictly ordered, giving the client a clean prune watermark. If item `seq=N` is permanently rejected, the cursor still advances past it (rejected is terminal), so one bad item never wedges the queue.

---

### 5. Session lifecycle, expiry, GC

- Sessions expire at `expires_at` (default `created_at + 24h`, configurable via `policy`). A janitor (reusing the existing scheduler) deletes expired `open` sessions and their `~/.jarvis/ingest/incoming/{upload_id}/` parts, and marks the row `expired`. The client, on `GET /session` returning `404 session_expired` (`retryable:true`), re-opens a fresh session with the same `client_item_id` (idempotent) and re-uploads — no data loss because the client still holds the blob until pruned.
- Assembled blobs in `~/.jarvis/ingest/blobs/` are deleted after processing completes for `photo`/`audio` unless retention is enabled; `video` blobs follow the retention policy (default: keep 7 days, then purge, keeping the derived transcript/notes).

---

### 6. Post-commit processing (`app/sync/router_ingest.py`)

A single worker consumes committed items (ordered read of `ingest_items WHERE status='committed'`), sets `status='processing'`, then by `kind`:

- **audio**: if `mime` is `audio/L16;rate=R` → read blob bytes → `transcribe_bytes(pcm_bytes, R)` (from `app/audio/stt.py`). Other codecs (e.g., `audio/opus`, `audio/mp4`) are decoded to 16 kHz mono PCM first (ffmpeg in the existing Docker image), then transcribed. The `(text, confidence)` result is redacted via `redact_pii(text)`, stored with `add_utterance(role="user", text=..., meta={"source":"ingest","device_id":..,"kind":"audio","captured_at":..,"idem_key":..,"lat":..,"lon":..})`, and indexed into FAISS through the existing memory path. A note is also written to `~/.jarvis/notes/` when `duration_ms` exceeds a threshold, mirroring the Notes skill.
- **photo / video**: stored blob path recorded; if `Config.vision_enabled()` a caption/summary is produced by the existing vision path and that text is redacted + added to memory the same way. Location `meta` is attached so captures are geo-searchable. Video without vision enabled is retained as a referenceable artifact with metadata only.
- **note**: `redact_pii(payload.text)` → write to `~/.jarvis/notes/` and `add_utterance`/`add_fact` as appropriate → FAISS index.
- **location**: stored as a fact/utterance meta and, if standalone, `add_fact("location:<captured_at>", "<lat>,<lon> ±<acc>m")` so "where was I at 3pm" is answerable.

On success → `status='processed'`, `processed_at=now`, advance cursor, `log_audit_event("ingest_processed", ...)`. On unrecoverable processing error → `status='rejected'`, `error=...` (still terminal, cursor advances). Because ingested text flows through the *same* `redact_pii` + `add_utterance` + FAISS path as local capture, on-the-go captures become searchable in memory and available to the assistant with no separate retrieval code.

---

### 7. Backpressure, retry, backoff

**Backpressure (server → client)** is expressed only through `/manifest.backpressure`:
- `queue_depth < soft_limit`: normal.
- `soft_limit ≤ queue_depth < hard_limit`: server sets `max_inflight_uploads` down (e.g., 1) and shrinks `max_batch_items`; client obeys.
- `queue_depth ≥ hard_limit` **or** disk low **or** processing stalled: `accept:false`, `retry_after_s` set (e.g., 30–120 s). The client stops opening sessions/batches and sleeps. In-flight `PUT`s of already-open sessions may finish (they don't grow the item queue).
- Per-request hard cap: `413 payload_too_large` if a chunk exceeds `chunk_size` or a batch exceeds `max_batch_bytes`.
- HTTP `429` with `Retry-After` header is also honored identically to `retry_after_s` (belt-and-suspenders for any fronting proxy like Cloudflare).

**Retry classification (client)**:
- `retryable:true` (network error, 5xx, `429`, `chunk_hash_mismatch`, `incomplete_upload`, `session_expired`) → schedule retry.
- `retryable:false` (`content_hash_mismatch`, `chunk_conflict`, `payload_too_large`, `401`) → do NOT blindly retry; `content_hash_mismatch` triggers a fresh session with recomputed bytes; `401` pauses the worker until re-provisioned; others → `DEAD` after logging.

**Backoff (client)**: exponential with full jitter, per item:
```
base = 2s ;  cap = 300s
delay = random(0, min(cap, base * 2^attempts))
next_attempt_at = now + delay ;  attempts += 1
```
After `attempts ≥ 10` an item goes `DEAD` (kept locally, surfaced in the client UI for manual retry/discard; never silently dropped). A single failing item is isolated by `priority, seq` ordering so it doesn't starve healthy items (the worker skips `DEAD`/not-yet-due rows).

**At-least-once**: the client retries until the item shows up under `acked_through_seq`. Duplicates from retries are absorbed by `idem_key` dedup, so at-least-once delivery yields exactly-once effect on memory.

---

### 8. Battery / data-saving policies

Server-pushed via `/manifest.policy`; enforced by the client sync worker and OS schedulers:

- **Defer large video to Wi-Fi**: any `video` with `total_bytes > policy.large_item_bytes` is flagged `requires_wifi=1` at capture and only uploaded on an **unmetered** connection (Android `WorkManager` `NetworkType.UNMETERED`; iOS `URLSessionConfiguration.allowsCellularAccess=false` for that task). Notes, location, and short audio are **never** Wi-Fi-gated (they are tiny and time-sensitive).
- **Batch on Wi-Fi / opportunistic flush**: small items accumulate for up to `policy.batch_window_s` (default 120 s) or until `max_batch_bytes`, then flush in one `POST /batch` — minimizing radio wakeups (the dominant battery cost). Immediate flush is forced for high-priority notes when the app is foregrounded.
- **Coalesced wakeups**: the worker runs on OS-scheduled windows (iOS `BGProcessingTask` prefers charging + Wi-Fi; Android `WorkManager` batches with system maintenance windows) rather than a wakelock loop. `sendMessage`-style live paths (WatchConnectivity `sendMessage`, Wear `MessageClient`) are used only for tiny, latency-sensitive items when the phone is reachable; bulk goes through background file transfer (WatchConnectivity `transferFile`, Wear `ChannelClient`) into the phone's outbox, which then runs the HTTP protocol above.
- **Metered-data ceiling**: an optional client cap (e.g., 50 MB/day on cellular) pauses non-`note`/`location` uploads when exceeded; the queue drains on next Wi-Fi.
- **Meta glasses specifics** (ground truth): the glasses are not programmable; the Device Access Toolkit developer app on the **paired phone** receives photo/video-stream/mic data and enqueues it into the phone's outbox. Camera video streaming can be large, so it is always treated as `video` with `requires_wifi` gating. Because publishing is preview-limited to personal/org test channels, this pipeline is exercised via the developer's own test channel — no public distribution assumed.
- **Battery-low guard**: below a client threshold (e.g., <15% and not charging), only `note`/`location` flush; blobs wait.

---

### 9. Conflict handling

- **Duplicate delivery** (same `client_item_id`): resolved by `idem_key` dedup — no conflict, `duplicate:true` returned.
- **Same index, different bytes** (`chunk_conflict`, `409`): indicates a client bug or corrupted local blob; not silently overwritten. Client discards the local blob and re-captures/re-opens if it still has source data, else marks `DEAD`.
- **Content hash mismatch at commit**: assembled bytes disagree with the declared `content_sha256` → `422`, session invalidated; client re-opens fresh. Prevents partially-corrupt media from entering memory.
- **Out-of-order / gapped `seq`**: not an error. Processing is per-item; the cursor only advances over contiguous terminal `seq`, so a missing/late item just holds the watermark until it arrives or is explicitly abandoned. To bound this, if `seq=N` is missing for longer than `policy.gap_timeout_s` (e.g., 1 h) and the client has confirmed (via a `POST /batch` sentinel or a `skipped_seqs` field in `/manifest` request) that it will never send `N`, the server marks a synthetic tombstone for `N` so the cursor can advance.
- **Multi-device same content** (e.g., watch and phone both captured the same moment): different `device_id` → different `idem_key` → treated as distinct items by design; optional secondary `content_sha256` de-dup can merge them in a background pass, but the safe default keeps both.
- **Clock skew**: `captured_at` is client time (used for ordering within a device and for display); `server_recv_at` is authoritative for retention/rotation. No cross-device ordering relies on client clocks.

---

### 10. Honest limits

- **Ordering is per-device only.** There is no global total order across devices; the assistant sees items interleaved by `server_recv_at`/`captured_at`. This is sufficient for memory/search but is not a distributed log.
- **`seq` monotonicity depends on the client persisting its counter before network I/O.** If a client's local DB is wiped, it must start a new `device_id` (or reset the counter and accept a one-time cursor discontinuity); reusing a `device_id` with a reset counter would corrupt the cursor.
- **No end-to-end encryption is specified here** beyond the transport (Tailscale WireGuard, Cloudflare HTTPS, or LAN). Blobs at rest in `~/.jarvis/ingest/` are only as protected as the host; PII redaction happens at *processing* time, not on the raw stored blob. If raw-media-at-rest is a concern, add client-side envelope encryption before upload (out of scope for this protocol version).
- **watchOS/Wear OS have no Python** (ground truth): the queue + wire client is reimplemented in Swift and Kotlin respectively; only the phone-side relay and the server are Python. The contract in §2 is the shared spec that keeps them interoperable.
- **Meta glasses cannot run this client directly** (ground truth): all glasses data is relayed through the paired phone app, which is the actual HTTP client. Latency and battery for glasses capture are therefore bounded by the phone relay, not the glasses.
- **Large video over cellular is deliberately not supported** by default (Wi-Fi-gated); a user who needs immediate cellular video upload must override `defer_video_to_wifi`, accepting the data cost.


## C. Remote Reachability & Docker Deployment

## Remote Reachability + Dockerized Deployment (`reachability-docker`)

This section makes the Jarvis ingest backend reachable from on-the-go devices (Meta glasses relay app, Apple Watch → iPhone, Wear OS → Android phone, generic phone client) **securely**, and packages the backend + reverse-tunnel + STT-offload as a Docker Compose stack. It integrates with the *existing* FastAPI bridge on port `8765` (`app/bridge/api.py`), its token auth (`app/bridge/auth.py:validate_token`, `Config.bridge_token`), the STT module (`app/audio/stt.py:transcribe_bytes`), redaction (`app/privacy/redaction.py`), and the append-only audit log. No core redesign — we *extend* the bridge with device-ingest routes and wrap it in containers.

---

### 1. The reachability problem, stated precisely

The bridge listens on `127.0.0.1:8765` / LAN. When a device is on the home Wi-Fi it can hit `http://<mac-lan-ip>:8765` directly. **Off the home LAN** (cellular, a café, travelling) the phone cannot route to a private RFC-1918 address. We need one of three transports to bridge that gap. All three are compatible with the same ingest API; they differ only in *how the URL resolves and how TLS terminates*.

Constraint that shapes everything: **the four device platforms cannot all install a mesh VPN client.**
- Meta glasses developer app + generic phone client + native watch companion apps make **plain HTTPS `POST`/WebSocket** the only universally-supported transport. iOS/Android background `URLSession`/`WorkManager` uploads want a **stable public HTTPS URL with a real CA-signed cert** (self-signed certs are painful-to-impossible in background transfer and in the Meta preview relay app).
- Therefore the recommended default must expose **public HTTPS with a valid certificate**, not a VPN the device joins.

---

### 2. Transport comparison

| Criterion | **Cloudflare Tunnel** (recommended) | Tailscale (tailnet) | Cloud VPS (ingest deployed remotely) |
|---|---|---|---|
| Device gets a public HTTPS URL w/ valid cert | Yes — `https://jarvis-ingest.<you>.com`, Cloudflare-issued cert, no open inbound ports | No — devices must run the Tailscale client and use a `100.x` / MagicDNS name; **Meta relay app & background watch uploads can't join a tailnet** | Yes — VPS has a public IP + Let's Encrypt cert |
| Works on Meta glasses relay + unmodified phone client | Yes | **No** (no VPN client on that surface) | Yes |
| Inbound firewall ports opened at home | **Zero** (outbound-only `cloudflared`) | Zero (WireGuard hole-punch) | N/A (nothing at home) |
| Data path | Device → Cloudflare edge → tunnel → home Mac. TLS terminates at edge (Cloudflare sees plaintext unless you add app-layer encryption) | Device → WireGuard → home Mac; **end-to-end encrypted, no third party sees traffic** | Device → VPS; audio processed on the VPS (leaves your home) |
| Where audio/photos live | Stay on home Mac ✅ | Stay on home Mac ✅ | **On the VPS** ❌ (worse for local-first privacy) |
| Cost | Free tier fine for a solo user (needs a domain you control, ~$10/yr) | Free (Personal plan, ≤100 devices) | $5–20/mo VPS + you now run GPU/CPU inference off-box |
| Setup effort | Low (one container + one DNS-less `cloudflared` config or a token) | Low, **but** every consuming device must be enrolled | Medium/High (provision, secure, patch a VPS) |
| Honest downside | Cloudflare terminates TLS at their edge — they *could* see plaintext; mitigate with the app-token + optional payload encryption (§7) | Fails for the exact devices we must support; only good for *your own phone client* if you'll run the client | Moves data off the local-first boundary; more attack surface to maintain |

**Recommended default for a solo private user: Cloudflare Tunnel.** It is the only option that (a) reaches **all four** device surfaces with a valid cert, (b) opens **no inbound ports**, (c) keeps audio/photo/video processing **on the home Mac** (local-first preserved). Tailscale is offered as an opt-in "trusted-devices-only, fully E2E-encrypted" profile for the **generic phone client only** (the one surface where you control the app and can bundle the Tailscale SDK / rely on the OS client). VPS is documented but **not recommended** because it defeats the local-first goal by moving raw capture off your hardware.

> Threat-model honesty: with Cloudflare Tunnel, Cloudflare's edge sees decrypted HTTPS. The Bearer token authenticates the device but does not hide payloads from Cloudflare. If that is unacceptable, use the Tailscale profile for the phone client (accepting you lose the glasses/watch surfaces off-LAN), or enable optional client-side payload encryption (§7.3).

---

### 3. The ingest API (new bridge routes)

Add a new module `app/bridge/ingest.py` and mount its router in `create_app()` (`app/bridge/api.py`). All routes live under `/ingest/*`, require the same token, and reuse `app/audio/stt.py`, `app/privacy/redaction.py`, memory, and the audit log.

**Auth:** device clients send `Authorization: Bearer <token>` (header form is friendlier for iOS/Android/Meta HTTP stacks than the WS handshake JSON). Add a header validator alongside the existing WS validator:

```python
# app/bridge/auth.py  (add; existing validate_token/get_token unchanged)
from fastapi import Header, HTTPException

def validate_bearer(authorization: str | None) -> bool:
    if not authorization or not authorization.startswith("Bearer "):
        return False
    return validate_token(authorization[len("Bearer "):].strip())

async def require_token(authorization: str | None = Header(default=None)) -> None:
    if not validate_bearer(authorization):
        raise HTTPException(status_code=401, detail="invalid or missing token")
```

Note: `validate_token` should use `hmac.compare_digest` for constant-time comparison — a one-line hardening change to the existing function (`return hmac.compare_digest(token, get_config().bridge_token)`).

#### 3.1 Endpoint signatures

| Method & path | Purpose | Body / params | Response |
|---|---|---|---|
| `GET /ingest/health` | Reachability + auth probe for device setup | — (Bearer required) | `{"status":"ok","server_time":"<iso8601>","stt":"local\|offload","version":"1"}` |
| `POST /ingest/audio` | Upload a captured audio clip; transcribe → note + memory | `multipart/form-data` (see §3.2) | `IngestResult` (§3.3) |
| `POST /ingest/photo` | Upload a photo (Meta glasses capture) | `multipart/form-data`: `file`, `meta` (JSON) | `IngestResult` |
| `POST /ingest/video` | Upload a short video clip | `multipart/form-data`: `file`, `meta` (JSON) | `IngestResult` (async: `status:"queued"`) |
| `POST /ingest/note` | Text note / voice-note transcript already done on-device | `application/json` `NotePayload` (§3.2) | `IngestResult` |
| `POST /ingest/location` | Standalone location ping (Web Apps GPS, phone) | `application/json` `LocationPayload` | `{"ok":true,"id":"<uuid>"}` |
| `WS /ingest/stream` | Optional live PCM streaming (generic phone client only) | WS; first frame `{"type":"auth","token":...}` then binary PCM frames | interim `{"type":"partial","text":...}` / final `{"type":"final",...}` |

Keep the existing `GET /health` and `WS /ws` (browser extension) untouched. The device WS uses a **separate path** (`/ingest/stream`) so device streaming and extension context don't collide.

#### 3.2 Request schemas (concrete field names)

`POST /ingest/audio` — `multipart/form-data`:
- `file`: the audio blob. Accept `audio/wav` (PCM16), `audio/x-raw` (raw PCM16LE), `audio/mp4`/`m4a` (watch `AVAudioRecorder` default), `audio/ogg` (Wear OS). Server transcodes non-PCM via the already-present `ffmpeg` (in the Dockerfile) to 16 kHz mono PCM16.
- `meta`: a JSON string field:

```json
{
  "device_id": "watch-abc123",
  "device_type": "apple_watch",       // apple_watch | wear_os | meta_glasses | phone
  "captured_at": "2026-07-01T14:03:22Z",
  "sample_rate": 16000,                // required when file is raw PCM
  "codec": "pcm_s16le",                // pcm_s16le | wav | m4a | ogg_opus
  "duration_ms": 8200,
  "location": {"lat": 51.5074, "lon": -0.1278, "accuracy_m": 12.0},  // optional
  "client_seq": 42,                    // monotonic per device, for idempotency
  "idempotency_key": "watch-abc123:42" // dedupe replays; unique index in DB
}
```

`POST /ingest/note` — `application/json` (`NotePayload`):
```json
{
  "device_id": "phone-ios-1",
  "device_type": "phone",
  "captured_at": "2026-07-01T14:05:00Z",
  "text": "Remember to email the landlord about the boiler.",
  "source": "voice_note_transcript",   // typed | voice_note_transcript | glasses_caption
  "location": {"lat": 51.5, "lon": -0.12, "accuracy_m": 20.0},
  "tags": ["errand"],
  "idempotency_key": "phone-ios-1:88"
}
```

`POST /ingest/location` — `application/json` (`LocationPayload`): `device_id`, `device_type`, `captured_at`, `lat`, `lon`, `accuracy_m`, `speed_mps?`, `heading_deg?`, `idempotency_key`.

Photo/video `meta`: `device_id`, `device_type`, `captured_at`, `mime`, `width?`, `height?`, `location?`, `idempotency_key`.

#### 3.3 Response schema (`IngestResult`)
```json
{
  "ok": true,
  "id": "b1f9...-uuid",               // stable id of the created memory/note record
  "kind": "audio",                     // audio|photo|video|note|location
  "transcript": "remember to email…",  // present for audio/video; null otherwise
  "confidence": -0.21,                 // faster-whisper avg logprob proxy (stt.py)
  "note_path": "/root/.jarvis/notes/2026-07-01/watch-abc123-1403.md",
  "redacted": true,                    // whether PII redaction fired
  "duplicate": false,                  // true if idempotency_key already seen
  "stt_backend": "offload"             // local | offload
}
```

#### 3.4 Server-side handler flow (per `POST /ingest/audio`)
1. `require_token` dependency validates the Bearer token → 401 on failure.
2. Enforce limits: reject if `Content-Length` > `JARVIS_INGEST_MAX_BYTES` (default 25 MB) → `413`; per-device rate limit (default 60 req/min) → `429`.
3. Dedupe: `INSERT OR IGNORE` on `idempotency_key`; if it already exists, return the prior `IngestResult` with `"duplicate": true`.
4. Decode `file` → 16 kHz mono PCM16 (`ffmpeg` for m4a/ogg; passthrough for wav/raw).
5. Transcribe: if `JARVIS_STT_URL` is set, POST to the offload whisper container (§6); else call `app.audio.stt.transcribe_bytes(pcm_bytes, sample_rate)`. Both return `(text, confidence)`.
6. Redact: `text = app.privacy.redaction.redact(text)` before persistence (honor the existing PII policy).
7. Persist: write a note under `~/.jarvis/notes/<YYYY-MM-DD>/`, insert a memory row (`app/memory/sqlite_store.py`) tagged `source=device`, `device_type`, with `captured_at`/`location`, and index it in FAISS (`app/memory/faiss_index.py`) so the assistant can retrieve it.
8. Audit: append one line to the append-only audit log: `{"ts","event":"ingest","kind","device_id","device_type","bytes","redacted","id"}`.
9. Return `IngestResult`.

Photos/video: store the binary under `~/.jarvis/media/<YYYY-MM-DD>/<uuid>.<ext>`, record a memory row referencing the path; video transcription is queued (return `202` + `status:"queued"`), audio track extracted with `ffmpeg` then run through step 5–8.

---

### 4. Deployment topology

```
 [Meta glasses]──phone relay app──┐
 [Apple Watch]──iPhone companion──┤
 [Wear OS]──Android companion─────┤ HTTPS POST /ingest/* (Bearer token)
 [Generic phone client]───────────┘
                     │
             (public internet)
                     │
        ┌────────────▼─────────────┐
        │   Cloudflare edge (TLS)  │   valid cert, no home ports open
        └────────────┬─────────────┘
                     │ outbound tunnel (QUIC/HTTPS)
        ┌────────────▼──────────────────────────── home Mac / Linux box ───┐
        │  docker compose (docker-compose.ingest.yml)                      │
        │                                                                  │
        │   cloudflared ──http──> ingest-api (:8765, FastAPI bridge)       │
        │                              │  transcribe_bytes()  (local)      │
        │                              └──http──> whisper (:9000) offload   │
        │   volumes: jarvis_home -> /root/.jarvis  (db, faiss, notes, media)│
        └──────────────────────────────────────────────────────────────────┘
```

The ingest container runs the same FastAPI app the desktop already exposes, but in **headless ingest mode** (no audio hardware, no GUI). It shares the `~/.jarvis` data directory with the native desktop app via a bind mount, so notes/memory captured on the go are immediately available to the assistant.

---

### 5. Files to add

```

├── app/bridge/ingest.py              # new: /ingest/* router (§3)
├── app/bridge/auth.py                # + validate_bearer / require_token (§3)
├── app/bridge/api.py                 # mount ingest router; CORS for device origins
├── docker-compose.ingest.yml         # new: ingest-api + cloudflared + whisper (§6)
├── deploy/
│   ├── Dockerfile.ingest             # headless runtime image (not the test image)
│   ├── cloudflared/config.yml         # tunnel ingress rules
│   ├── tailscale/                     # optional profile (§8)
│   └── .env.ingest.example            # deployment env (token, tunnel, STT url)
└── .env.example                      # + document JARVIS_INGEST_* vars
```

`deploy/Dockerfile.ingest` — a slimmer, **runtime** image (the existing `Dockerfile` is a *test/lint* image and its `CMD` runs pytest). It installs only ffmpeg + the app and launches uvicorn:

```dockerfile
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 JARVIS_HOME=/root/.jarvis
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libsndfile1 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY . /app
RUN pip install --no-cache-dir -e "."   # add fastapi/uvicorn/python-multipart to deps
EXPOSE 8765
# Bind to 0.0.0.0 so cloudflared (a sibling container) can reach it; it is NOT
# published to the host/LAN in the compose file, so nothing is world-exposed.
CMD ["uvicorn", "app.bridge.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8765"]
```

If `transcribe_bytes` is always offloaded to the whisper container, `faster_whisper`/`torch` need not be installed in this image (keeps it small); keep them only if you want local fallback when `JARVIS_STT_URL` is unset.

---

### 6. `docker-compose.ingest.yml`

```yaml
# Remote-reachability service plane. Exposes the Jarvis ingest API to on-the-go
# devices over a Cloudflare Tunnel (no inbound ports), with STT offloaded to a
# whisper container. Start: docker compose -f docker-compose.ingest.yml up -d
#
# The ingest-api port is NOT published to the host: only cloudflared (same
# compose network) reaches it. This is deliberate — the ONLY public entry point
# is the authenticated Cloudflare Tunnel.

services:
  ingest-api:
    build:
      context: .
      dockerfile: deploy/Dockerfile.ingest
    environment:
      JARVIS_HOME: /root/.jarvis
      # Token the devices present as `Authorization: Bearer <token>`.
      # MUST equal ~/.jarvis/config.json:bridge_token (Config.bridge_token).
      JARVIS_BRIDGE_TOKEN: ${JARVIS_BRIDGE_TOKEN:?set in .env.ingest}
      # Offload STT to the whisper service below (unset => local faster-whisper).
      JARVIS_STT_URL: http://whisper:9000
      JARVIS_INGEST_MAX_BYTES: "26214400"      # 25 MB
      JARVIS_INGEST_RATE_PER_MIN: "60"
    volumes:
      # Share the SAME data dir the native desktop app uses, so on-the-go
      # captures land in the same notes/memory/FAISS the assistant reads.
      - ${JARVIS_HOME_HOST:-~/.jarvis}:/root/.jarvis
    expose:
      - "8765"        # visible to sibling containers only, NOT to the host
    restart: unless-stopped

  # Cloudflare Tunnel — outbound-only; publishes the ingest API at your hostname.
  cloudflared:
    image: cloudflare/cloudflared:latest
    command: tunnel --no-autoupdate run
    environment:
      # Token from the Cloudflare Zero Trust dashboard (Networks > Tunnels).
      TUNNEL_TOKEN: ${CLOUDFLARE_TUNNEL_TOKEN:?set in .env.ingest}
    depends_on:
      - ingest-api
    restart: unless-stopped

  # STT offload. Reuses the SAME image already in docker-compose.gpu.yml.
  # This CPU tag runs anywhere; swap to :latest-gpu + a `deploy.resources`
  # NVIDIA block on a GPU host (see docker-compose.gpu.yml) for speed.
  whisper:
    image: onerahmet/openai-whisper-asr-webservice:latest
    environment:
      ASR_ENGINE: faster_whisper
      ASR_MODEL: base            # match Config.stt_model(); distil-large-v3 on GPU
    expose:
      - "9000"
    volumes:
      - whisper_cache:/root/.cache
    restart: unless-stopped

volumes:
  whisper_cache:
```

Notes:
- **No `ports:` on `ingest-api`** — the only public path is the tunnel. This is the security crux: nothing is bound to the host or LAN.
- The whisper image and its env (`ASR_ENGINE=faster_whisper`) are already used by `docker-compose.gpu.yml`; its REST contract is `POST /asr?encode=true&output=json` with the audio file as body, returning `{"text": ...}`. The ingest server's offload client posts the decoded/original clip and maps the result into `(text, confidence)` (this webservice does not return a logprob, so `confidence` is set to a fixed sentinel, e.g. `0.0`, when offloaded — reflected honestly in `IngestResult.stt_backend`).
- `${JARVIS_HOME_HOST}` bind-mount keeps local-first intact: raw media never leaves your machine; only the tunnel relays request/response bytes.

The `cloudflared/config.yml` ingress (when using a named tunnel + cert instead of a dashboard token):

```yaml
tunnel: jarvis-ingest
credentials-file: /etc/cloudflared/<tunnel-id>.json
ingress:
  - hostname: jarvis-ingest.example.com
    service: http://ingest-api:8765
  - service: http_status:404          # reject anything else
```

---

### 7. TLS, auth, and hardening

**7.1 TLS.** With Cloudflare Tunnel, TLS is terminated at the Cloudflare edge with a Cloudflare-managed cert for `jarvis-ingest.example.com` — the device sees a valid CA cert with zero cert work on your side and zero inbound ports. The hop from the edge to `cloudflared` is an encrypted tunnel; `cloudflared` → `ingest-api` is plain HTTP **inside the Docker network only** (never on a public interface). On a VPS instead, terminate TLS with Caddy/Traefik + Let's Encrypt in front of `ingest-api`.

**7.2 Auth.** Single shared secret = the existing `Config.bridge_token` (`secrets.token_urlsafe(32)`, auto-generated on first run, persisted in `~/.jarvis/config.json`). Every `/ingest/*` request must carry `Authorization: Bearer <token>`; `require_token` rejects otherwise with `401`. Harden:
- Constant-time compare (`hmac.compare_digest`) in `validate_token`.
- Add a Cloudflare Zero Trust **Service Token** or WAF rule (require header `Authorization` present, block empty) as a cheap edge pre-filter so unauthenticated scans never reach your Mac.
- Per-device rate limiting + max body size (§3.4) to bound abuse if the token leaks.
- **Rotation:** `jarvis rotate-token` regenerates `bridge_token`; re-provision devices via the QR flow (§7.4). Keep a `JARVIS_BRIDGE_TOKEN_PREV` grace window (accept either for 24 h) to avoid locking out watches mid-transfer.

**7.3 Optional payload confidentiality from Cloudflare.** If you don't want Cloudflare's edge to see transcript/audio plaintext: have the client encrypt the `file`/`text` with a symmetric key derived from a second shared secret (`JARVIS_INGEST_ENC_KEY`, libsodium `crypto_secretbox`), send ciphertext + nonce, and decrypt server-side before step 4/5. This is optional and adds client complexity; the watch/glasses SDKs make it awkward, so it's an advanced opt-in, honestly noted as not on by default.

**7.4 Device provisioning (endpoint URL + token).** The device needs two values: **base URL** (`https://jarvis-ingest.example.com`) and **token**. Provision via a QR + deep link generated by the desktop app:

```
jarvis://enroll?base=https%3A%2F%2Fjarvis-ingest.example.com&token=<bridge_token>&v=1
```

- **Generic phone client / Wear OS / Apple Watch companion:** scan the QR in the iOS/Android companion app; it stores `base`+`token` in the OS keychain/Keystore (never in plaintext prefs) and sets `Authorization: Bearer <token>` on every upload. Watch → phone transfer uses WatchConnectivity `transferFile` (background) / `sendMessage` (live); the **phone** performs the HTTPS `POST /ingest/audio`. Wear OS → phone via the Wearable Data Layer (`ChannelClient` for the audio file), then the phone posts.
- **Meta glasses:** the developer app runs on the paired iOS/Android phone (glasses are not directly programmable). Configure `base`+`token` in *that* app's settings; it receives camera/mic frames from the glasses via the Wearables Device Access Toolkit and relays them to `/ingest/photo` / `/ingest/audio`. **Honest limit:** during the public developer preview you cannot publish this app publicly — it runs only through your personal/org test channel, so this is a *personal* deployment, exactly the solo-user scenario. Custom gestures aren't available; use the fixed pinch/swipe (Neural Band) to trigger a capture, or the Web Apps model (motion/orientation + phone GPS + local storage) as a lighter alternative that still posts to the same endpoints.

**7.5 Config additions** (mirror existing `Config` static-getter style in `app/config.py`, document in `.env.example`):
```
JARVIS_STT_URL=                 # http://whisper:9000  (offload; unset => local)
JARVIS_INGEST_MAX_BYTES=26214400
JARVIS_INGEST_RATE_PER_MIN=60
JARVIS_INGEST_ENC_KEY=          # optional §7.3 payload encryption
JARVIS_BRIDGE_TOKEN=            # already documented; now also read by the container
```

---

### 8. Tailscale profile (opt-in, generic phone client only) and VPS (not recommended)

**Tailscale.** For maximum privacy on the one surface you fully control, drop `cloudflared` and add a `tailscale` sidecar; the phone client joins your tailnet and posts to the MagicDNS name. This is **end-to-end WireGuard-encrypted — no third party sees traffic** — but does **not** work for Meta glasses / native watch background uploads, so it cannot be the default.

```yaml
  tailscale:
    image: tailscale/tailscale:latest
    hostname: jarvis-ingest
    environment:
      TS_AUTHKEY: ${TS_AUTHKEY:?}      # from the Tailscale admin console
      TS_STATE_DIR: /var/lib/tailscale
      TS_EXTRA_ARGS: --advertise-tags=tag:jarvis
    volumes:
      - tailscale_state:/var/lib/tailscale
    cap_add: [NET_ADMIN, SYS_MODULE]
    restart: unless-stopped
# ingest-api then reachable at http://jarvis-ingest.<tailnet>.ts.net:8765 from
# enrolled devices; add `network_mode: service:tailscale` to route it via the mesh,
# or use Tailscale Serve to add HTTPS with a *.ts.net cert.
```
Device config: install the Tailscale app, sign in, then set `base=https://jarvis-ingest.<tailnet>.ts.net` in the phone client. No public DNS, no Cloudflare, no open ports.

**Cloud VPS (documented, discouraged).** Deploy `docker-compose.ingest.yml` (minus the `${JARVIS_HOME_HOST}` bind — use a named volume on the VPS) to a $5–20/mo Linux VPS, terminate TLS with Caddy + Let's Encrypt, same Bearer auth. Trade-off stated plainly: **raw audio/photos/video now live and are transcribed on the VPS, off your home hardware** — this breaks the local-first guarantee and adds a box you must patch and secure. Use only if you have no always-on home machine; otherwise Cloudflare Tunnel keeps compute at home.

---

### 9. Step-by-step: bring-up (recommended Cloudflare path)

1. **Generate/read the token.** Start the desktop app once (or run `jarvis print-token`) so `Config.bridge_token` exists in `~/.jarvis/config.json`. Copy it.
2. **Domain + tunnel.** In Cloudflare Zero Trust → Networks → Tunnels, create tunnel `jarvis-ingest`, add a public hostname `jarvis-ingest.<yourdomain>` → service `http://ingest-api:8765`. Copy the tunnel **token**.
3. **Fill `deploy/.env.ingest`:** `JARVIS_BRIDGE_TOKEN=<step 1>`, `CLOUDFLARE_TUNNEL_TOKEN=<step 2>`, `JARVIS_HOME_HOST=~/.jarvis`.
4. **Launch:** `docker compose -f docker-compose.ingest.yml --env-file deploy/.env.ingest up -d`. (Docker is available and permitted.)
5. **Smoke test from anywhere on cellular:**
   `curl -H "Authorization: Bearer $TOKEN" https://jarvis-ingest.<yourdomain>/ingest/health` → expect `{"status":"ok",...}`; without the header expect `401`.
   Upload test: `curl -H "Authorization: Bearer $TOKEN" -F file=@clip.m4a -F 'meta={"device_id":"cli","device_type":"phone","codec":"m4a","captured_at":"2026-07-01T14:00:00Z","idempotency_key":"cli:1"}' https://jarvis-ingest.<yourdomain>/ingest/audio` → `IngestResult` with a `transcript` and a `note_path`.
6. **Provision devices.** In the desktop app, show the enrollment QR (`jarvis://enroll?...`, §7.4). Scan it in the phone client / watch companion / Meta developer app. Confirm each device's first upload appears as a note under `~/.jarvis/notes/<today>/` and is retrievable by asking the assistant ("what did I capture on my walk?").
7. **Verify data locality.** Confirm `~/.jarvis/media` and `~/.jarvis/notes` are populated **on the Mac** (proving capture stayed local), and that the whisper container did the transcription (`stt_backend:"offload"` in the response).

---

### 10. Honest limits & non-goals

- **Meta publishing:** the glasses developer app cannot be published publicly during the Dec-2025 preview — this design is explicitly a **personal/solo** deployment (which is the stated user). GA partner access is later-2026 and out of scope. No custom gestures; only fixed pinch/swipe or the Web Apps model.
- **Cloudflare sees plaintext** at its edge unless §7.3 payload encryption is enabled; Tailscale is the only E2E-private transport but doesn't cover glasses/watch.
- **No Python on watchOS/Wear OS:** the watch never talks to `/ingest` directly — it hands audio to its paired phone (WatchConnectivity / Wearable Data Layer), and the phone does the authenticated HTTPS upload. Native Swift/Kotlin companion apps are required (owned by the device-platform sections, not this one).
- **Offloaded confidence:** `onerahmet/openai-whisper-asr-webservice` returns text without a logprob, so `IngestResult.confidence` is a sentinel when `stt_backend:"offload"`; use local `transcribe_bytes` if you need the confidence proxy that `app/audio/stt.py` computes.
- **Single shared token** is coarse (no per-device revocation beyond rotating the one secret + grace window). A future upgrade is per-device tokens keyed by `device_id`, stored in SQLite, revocable individually — a small extension to `validate_bearer`, deliberately deferred to keep this MVP simple.


## D. Meta Glasses Client (phone-mediated)

## Meta Glasses Client (`meta-glasses-client`)

Owner: meta-glasses-client design. This section specifies a **phone companion app** (iOS + Android) built on the **Meta Wearables Device Access Toolkit** (public developer preview, Dec 2025) that captures photo/short-video/audio from Ray-Ban / Ray-Ban Display Meta glasses, forwards captures to Jarvis's ingest API, and speaks/displays results back. Everything below is grounded in the verified toolkit constraints and the existing Jarvis code (`app/bridge/*`, `app/audio/stt.py`, `app/memory/sqlite_store.py`, `app/skills/builtin/notes.py`, `app/privacy/*`). No Jarvis-side or Meta-side APIs are invented.

---

### 1. Hard platform constraints (what is possible in preview vs. blocked)

These are toolkit facts, stated up front because they drive every design decision:

| Capability | Status in preview | Consequence for this design |
|---|---|---|
| Cameras: on-demand **photo** + **video streaming** | Available via toolkit | "Capture this" → still or short clip |
| **Microphone** capture | Available | Voice memo / dictation path |
| **Speaker** output (TTS playback) | Available | Jarvis reads results back |
| **Ray-Ban Display** text output | Available (Display model only) | Short result glyphs/text; must degrade gracefully on non-Display glasses |
| **Where code runs** | Developer app runs **on the paired iOS/Android phone**; glasses are **not** directly programmable. Phone app relays sensor data out and pushes output back. | The companion app **is** the client. There is no on-glasses binary. |
| **Gestures** | Fixed set only: Neural Band **swipes + pinches**; no custom gestures | User flows map to a **wake phrase + fixed gestures**, not custom taps |
| **Publishing** | **Blocked** during preview — personal/org **test channels only**. Select partners for GA later in 2026. | Jarvis ships this as a **self-install / TestFlight / internal-track** build for the owner's own paired glasses. No App Store / Play Store public listing. |
| **Background execution** | Constrained: capture is **on-demand / foreground-driven**. No promise of arbitrary always-listening background capture. | No 24/7 ambient recording. All capture is user-initiated (wake phrase or gesture) with app in foreground or a brief foreground-service window. |

**Lighter alternative — "Web Apps" model.** The toolkit also exposes a lighter Web Apps surface: **motion/orientation, phone GPS, Neural Band / captouch input, and local storage** — but **no camera/mic/speaker/display**. This is a valid fallback for users who don't want to install a native companion app: it can drive the **note-this-idea** and **location-tag** flows (typed/dictated-on-phone note + GPS) but **cannot** do glasses photo/video/audio capture. See §8.

---

### 2. Architecture: where the companion app sits

```
 ┌─────────────┐   Wearables Device Access Toolkit    ┌──────────────────────┐
 │ Meta glasses│◄────────────────────────────────────►│  Phone companion app │
 │ cam/mic/spkr│   (paired; toolkit relays sensors)   │  (iOS / Android)      │
 │  + Display  │                                       │  = the Jarvis client  │
 └─────────────┘                                       └──────────┬───────────┘
                                                                   │ HTTPS/WSS + Bearer token
                                                                   │ (multipart capture upload)
                                              on-the-go: Tailscale / Cloudflare Tunnel / VPS
                                                                   ▼
                                              ┌────────────────────────────────────┐
                                              │  Jarvis bridge :8765 (FastAPI)      │
                                              │  NEW: POST /ingest/*  (this design) │
                                              │  → STT → redaction → memory/notes   │
                                              └────────────────────────────────────┘
```

The companion app talks to the **existing bridge on :8765**. Today the bridge exposes `/health`, `/ws` (browser-extension context, token handshake in `app/bridge/ws.py`). This design adds an **HTTP ingest surface** (§4) because captures are binary blobs (photo/video/audio) that fit REST multipart far better than the current text-only WS. The ingest endpoints reuse `validate_token` from `app/bridge/auth.py` — **the same `config.bridge_token`** — so there is one shared secret for all device clients.

---

### 3. User flows → wake phrase + fixed gesture map

Because custom gestures are impossible, each flow is triggered by **wake phrase** (mic, always the primary path) with a **fixed-gesture shortcut** as a redundant, silent trigger. The wake phrase is detected **on the phone** (the companion app runs mic frames from the toolkit through an on-phone wake detector), not by Jarvis's `app/audio/wake_word.py` — that module runs on the desktop against local mic hardware and is not reachable from the phone.

| User flow | Primary trigger (wake phrase) | Fixed-gesture shortcut | Capture | Ingest target (§4) |
|---|---|---|---|---|
| **"Jarvis, capture this"** | wake phrase → "capture this" / "take a photo" | **long pinch** = photo; **double pinch** = start/stop short video | Photo (JPEG) or ≤15 s video (MP4/H.264) | `POST /ingest/media` |
| **"Jarvis, note this idea"** | wake phrase → "note this idea" then free speech until pause | **swipe forward + pinch-hold** = dictation while held | Mic audio (PCM/AAC), transcribed | `POST /ingest/audio` (kind=`note`) |
| **Hands-free voice memo** | wake phrase → "voice memo" / "start memo" | **swipe forward** = start, **swipe back** = stop | Mic audio, longer-form | `POST /ingest/audio` (kind=`memo`) |
| **"What am I looking at?"** (VQA) | wake phrase → question | **pinch** while asking | Photo + question text | `POST /ingest/media` with `prompt` |
| **Result readback** | (automatic, after ingest response) | — | — | app plays TTS to **speaker**; short text to **Display** |

Gesture assignments (long-pinch / double-pinch / swipe-forward / swipe-back) are chosen **from the fixed Neural Band set only**; they are configurable in the app's settings within that fixed set, and **must** be presented to the user as "pick from these four," never as "record your own."

**Fallback when no wake word / noisy environment:** every flow is reachable by its fixed gesture alone, with a **captouch/Neural-Band pinch to confirm** before any capture leaves the phone (privacy gate, §7).

---

### 4. Ingest API (NEW endpoints on the existing bridge)

Add these to `app/bridge/api.py` alongside `/health` and `/ws`. All require `Authorization: Bearer <bridge_token>` and are validated with the existing `app.bridge.auth.validate_token`. Implement handlers in a new module `app/bridge/ingest.py`; register the router in `create_app()`.

**Shared auth dependency** (new, in `app/bridge/ingest.py`):

```python
from fastapi import Header, HTTPException
from app.bridge.auth import validate_token

async def require_token(authorization: str = Header(default="")) -> None:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not validate_token(token):
        raise HTTPException(status_code=401, detail="invalid token")
```

CORS note: `create_app()` currently allows only `localhost`/`127.0.0.1` and `chrome-extension://*`. Add an env-gated origin (e.g. `JARVIS_INGEST_ALLOWED_ORIGINS`) for the tunnel/Tailscale hostname the phone uses; **do not** widen to `*`.

#### 4.1 `POST /ingest/audio` — voice memos & dictated notes

Content-Type `multipart/form-data`.

| Field | Type | Notes |
|---|---|---|
| `audio` | file | Raw PCM s16le **or** WAV/AAC. `transcribe_bytes` in `app/audio/stt.py` expects little-endian s16 PCM; if the app sends WAV/AAC the handler decodes to PCM first. |
| `sample_rate` | int (form) | e.g. `16000`. Passed straight to `transcribe_bytes(pcm, sample_rate)`. |
| `kind` | str (form) | `note` \| `memo`. Routes to notes vs. memory (§5). |
| `device_id` | str (form) | e.g. `meta-glasses-<serial-hash>`. |
| `captured_at` | float (form) | Unix ts from the phone. |
| `lat`,`lon` | float (form, optional) | Phone GPS (glasses have none). |
| `title` | str (form, optional) | For `kind=note`; a note title (sanitized, §5). |

Handler pseudocode (wires to the real STT + memory APIs):

```python
@router.post("/ingest/audio")
async def ingest_audio(..., _=Depends(require_token)):
    pcm = _to_pcm_s16le(await audio.read(), declared_format)
    text, confidence = transcribe_bytes(pcm, sample_rate)   # app/audio/stt.py
    text = redact_pii(text)                                 # app/privacy/redaction.py
    entry = _persist(kind, text, device_id, captured_at, lat, lon, title)
    log_audit_event("device_ingest", action="ingest_audio",
                    detail=f"{kind} from {device_id}",
                    metadata={"confidence": confidence, "chars": len(text)})
    return IngestResult(...)  # §4.4
```

**Response** `200` = `IngestResult` (§4.4). `422` if audio undecodable, `401` bad token.

#### 4.2 `POST /ingest/media` — photo / short video (± VQA prompt)

Content-Type `multipart/form-data`.

| Field | Type | Notes |
|---|---|---|
| `media` | file | JPEG (photo) or MP4/H.264 (≤15 s clip). |
| `media_type` | str (form) | `photo` \| `video`. |
| `prompt` | str (form, optional) | e.g. "what am I looking at?" — triggers vision path. |
| `device_id`,`captured_at`,`lat`,`lon` | as above | |
| `transcript` | str (form, optional) | If the phone already ran on-device STT of the spoken command, include it to avoid a round trip. |

Handler behavior:
1. Persist the blob to a new media store `~/.jarvis/media/` (create it; mirrors the `NOTES_DIR` pattern in `app/skills/builtin/notes.py`). Filename: `{captured_at:.0f}_{device_id}_{uuid4().hex[:8]}.{ext}`.
2. If `prompt` present **and** `Config.vision_enabled()` is true (`JARVIS_VISION_ENABLED`), route the image + prompt through the existing vision path (`app/vision/`, provider from `Config.vision_provider()`). If vision is disabled, store + index metadata only and return a message saying vision is off.
3. Write a searchable **note/memory record** referencing the media path (§5) so the capture is documented and retrievable even without vision.
4. `log_audit_event("device_ingest", action="ingest_media", ...)`.

**Response** `200` = `IngestResult`, with `answer` populated when a VQA prompt was processed.

#### 4.3 `GET /ingest/config` — client bootstrap

Returns non-secret client settings so the app can self-configure: `{"stt_sample_rate": 16000, "max_video_seconds": 15, "vision_enabled": <bool>, "server_time": <ts>}`. Requires token. Lets the app respect server-side limits without hardcoding.

#### 4.4 Shared response schema `IngestResult`

```json
{
  "ok": true,
  "id": "ing_9f3a...",
  "kind": "note|memo|photo|video|vqa",
  "transcript": "buy milk and call the dentist",
  "answer": "You're looking at a Fiddle-leaf fig.",
  "note_title": "idea-2026-07-01-1432",
  "spoken": "Saved your note.",
  "display": "Note saved",
  "confidence": -0.21
}
```

- `spoken` — the exact string the app plays via **TTS to the glasses speaker**. Kept short (≤120 chars) for the on-glasses use case.
- `display` — ultra-short string for **Ray-Ban Display** (≤24 chars). `null`/omitted when the paired glasses have no display; the app must handle that.
- `answer` — populated for VQA; else `null`.

---

### 5. Server-side persistence & documentation (reuse existing stores)

The ingest handlers document every capture into the **existing** memory + notes stores — nothing new invented:

- **`kind=note`** → write a Markdown note via the same mechanism as `NotesWriteSkill` (`app/skills/builtin/notes.py`): file under `NOTES_DIR` (`~/.jarvis/notes`), title sanitized with the existing `_safe_title()` / `_within_notes()` guards. If no `title` given, generate `idea-YYYY-MM-DD-HHMM`. Prepend a metadata block:
  ```markdown
  ---
  source: meta-glasses
  device_id: meta-glasses-ab12cd
  captured_at: 2026-07-01T14:32:05Z
  lat: 37.77  lon: -122.41
  media: ~/.jarvis/media/1751... .jpg   # when applicable
  ---
  buy milk and call the dentist
  ```
- **`kind=memo`** and **all media captures** → also call `add_utterance("user", text, meta={...})` in `app/memory/sqlite_store.py` so the capture enters the conversation history and gets picked up by the existing FAISS/keyword indexing (`app/memory/faiss_index.py`, `conversation_indexer.py`). `meta` carries `{"source":"meta-glasses","device_id":...,"lat":...,"lon":...,"media_path":...}`.
- **Device registration** — on first contact, upsert a row into the existing `devices` table (schema already present in `sqlite_store.py`: `id, device_type, name, address, capabilities, last_seen, status`) with `device_type="glasses"`, `capabilities='["photo","video","mic","speaker","display?"]'`. Optionally implement a `MetaGlassesAdapter(DeviceAdapter)` under `app/devices/adapters/` (mirrors `base.py`) so the glasses show up in `list_devices()`; its `execute_command` is a thin proxy that just records state (actual capture happens on the phone, so `connect()` returns True when a session is live).
- **Media files** live in a new `~/.jarvis/media/` dir. Add `MEDIA_DIR = JARVIS_HOME / "media"` to `app/config.py` and include it in `_ensure_dirs()`.

---

### 6. Companion app internals (iOS + Android)

Two thin native apps sharing the same protocol. Suggested repo layout (new top-level dir, sibling to `extension/`):

```
clients/meta-glasses/
  ios/        # SwiftUI, Wearables Device Access Toolkit (iOS)
  android/    # Kotlin, Wearables Device Access Toolkit (Android)
  shared/     # protocol notes, JSON schemas mirroring §4
```

Per-platform responsibilities (identical logic, platform SDKs differ):

1. **Pairing/session** — open a toolkit session to the paired glasses; surface capabilities (does this pair have a Display?).
2. **Wake + gesture layer** — subscribe to mic frames (wake-phrase detection on-phone) and Neural Band gesture events (fixed swipes/pinches). Map to the flows in §3.
3. **Capture** — call the toolkit's photo, video-stream, and mic APIs on trigger. Enforce `max_video_seconds` from `/ingest/config`.
4. **Privacy gate** — show a capture confirmation (haptic + brief Display glyph if present) and require a confirming pinch before upload (§7).
5. **Upload** — multipart POST to `/ingest/audio` or `/ingest/media` with `Authorization: Bearer <token>`. Token is entered once in app settings (paste the value from Jarvis's `config.json` `bridge_token`) and stored in Keychain (iOS) / Keystore (Android).
6. **Readback** — on `IngestResult`, play `spoken` through the **glasses speaker** (toolkit speaker API) and push `display` to the **Ray-Ban Display** when present; otherwise speaker-only.
7. **Reachability** — server base URL is configurable: home LAN `http://<host>:8765` when on Wi-Fi, or the tunnel/Tailscale hostname when out (§9).

**Store/distribution reality:** these apps are installed via **TestFlight (iOS)** and an **internal/closed track or sideload (Android)** onto the owner's own devices, matching the toolkit's "no public publish in preview" rule. No public store listing.

---

### 7. Privacy, redaction, and consent

- **Explicit capture, never ambient.** No background always-on recording (also a background-limit constraint). Every capture is wake-phrase- or gesture-initiated with a confirm gesture, and the glasses' hardware capture LED remains the honest bystander signal.
- **Transcripts are redacted server-side** with the existing `redact_pii()` (`app/privacy/redaction.py`) **before** they are written to notes/memory or sent to any cloud LLM/vision provider. VQA prompts and any text forwarded to a cloud vision provider go through `redact_for_cloud()`.
- **Every ingest is audited.** Handlers call `log_audit_event("device_ingest", action=..., detail=..., metadata=...)` (`app/privacy/audit.py`), which already redacts `detail`. This gives an append-only, rotating trail of exactly what each glasses device sent.
- **Local-first default.** With `JARVIS_VISION_ENABLED=false` and a local LLM adapter selected, no capture leaves the machine; STT (`faster-whisper`) and storage are fully local. Cloud vision is opt-in.
- **Media retention** — document that `~/.jarvis/media/` is unmanaged today; recommend a follow-up retention/purge job (out of scope for this section).

---

### 8. "Web Apps" lite path (no companion install)

For users who won't install the native companion app, the toolkit's **Web Apps** model supports **motion/orientation, phone GPS, Neural Band/captouch, and local storage** — but **not** camera/mic/speaker/Display. A minimal web client (served from Jarvis, e.g. a static page behind the bridge) can therefore support:

- **"Note this idea"** — text typed on the phone or dictated via the **phone's own** speech input (not glasses mic), POSTed to `POST /ingest/audio` (`kind=note`) or a text-only variant, tagged with phone **GPS**.
- **Location breadcrumb** — Neural Band pinch → capture current GPS → note.

It **cannot** do glasses photo/video/audio capture or speaker/Display readback. Present it as the "no-install, notes + location only" tier; the native companion app (§6) is required for the full capture experience.

---

### 9. On-the-go reachability (away from home LAN)

The phone can't reach home `:8765` directly when off the LAN. Three supported options, in order of recommendation, all compatible with the existing Docker service plane:

1. **Tailscale (recommended, private):** phone and Jarvis host join the same tailnet (WireGuard mesh). App base URL = the host's Tailscale IP/MagicDNS name `http://<host>.<tailnet>.ts.net:8765`. No open ports, no public exposure. Token auth still applies.
2. **Cloudflare Tunnel (public HTTPS, no open ports):** run `cloudflared` as a container (fits the existing `docker-compose.mac.yml` / `docker-compose.gpu.yml` service plane) pointing at `bridge:8765`. App base URL = the assigned `https://<name>.trycloudflare` / custom hostname. Add that origin to `JARVIS_INGEST_ALLOWED_ORIGINS` and keep Bearer-token auth. TLS is essential here since captures traverse the public internet.
3. **Cloud VPS deploy:** deploy the ingest backend (bridge + STT) to a VPS via the existing `Dockerfile`/compose. Highest ongoing cost; only if the host machine isn't reliably online.

For all three: the bridge token is the sole credential, so **rotate it** if a device is lost and re-enter it in the app.

---

### 10. Implementation checklist (server side, this repo)

1. `app/config.py`: add `MEDIA_DIR = JARVIS_HOME / "media"`; include in `_ensure_dirs()`. Add `Config.ingest_allowed_origins()` reading `JARVIS_INGEST_ALLOWED_ORIGINS`.
2. `app/bridge/ingest.py` (new): `APIRouter` with `require_token` dependency; `POST /ingest/audio`, `POST /ingest/media`, `GET /ingest/config`. Reuse `transcribe_bytes` (`app/audio/stt.py`), `redact_pii`/`redact_for_cloud` (`app/privacy/redaction.py`), `add_utterance` (`app/memory/sqlite_store.py`), the notes write logic (`_safe_title`/`_within_notes` from `app/skills/builtin/notes.py`), and `log_audit_event` (`app/privacy/audit.py`).
3. `app/bridge/api.py`: `app.include_router(ingest.router)` in `create_app()`; extend CORS with the env-gated tunnel origin (never `*`).
4. Optional `app/devices/adapters/meta_glasses.py`: `MetaGlassesAdapter(DeviceAdapter)` registered via `app/devices/bridge.py:register_device`, `device_type="glasses"`.
5. Tests under `tests/`: `test_ingest_audio.py`, `test_ingest_media.py` — mock STT/vision, assert token rejection (`401`), redaction of transcripts, note+utterance persistence, and audit-event emission. Mirror the style of the existing `tests/test_bridge_ws.py`.
6. Docs: `.env.example` — add `JARVIS_INGEST_ALLOWED_ORIGINS`; README — document the glasses client, TestFlight/internal-track distribution, and the three reachability options.

Client side (`clients/meta-glasses/`): two native apps per §6, distributed via TestFlight / Android internal track only, honoring the preview publishing restriction.

---

### 11. Honest limits summary

- **No public app** — preview forbids it; the companion is a self/internal install for the owner's paired glasses.
- **No custom gestures** — flows ride the fixed swipe/pinch set + wake phrase only.
- **No always-on ambient capture** — background limits + privacy design make every capture explicit.
- **Glasses aren't programmable** — all logic lives in the phone companion app; there is no on-glasses code.
- **Display is model-specific** — `display` field must degrade to speaker-only on non-Display glasses.
- **Web Apps tier can't capture A/V** — notes + GPS only; native app required for photo/video/audio.


## E. Apple Watch & Wear OS Clients

## Watch Clients — Apple Watch and Wear OS

**Design owner:** watch-clients. **Scope:** watchOS + iOS-companion capture/forward, and Wear OS + Android-companion capture/forward, plus cheap sensor context (heart rate, location, steps). All clients forward to the Jarvis **ingest API** on the existing FastAPI bridge (port 8765, `config.bridge_token`). This section defines the client apps and the two new ingest endpoints they depend on.

### 0. Honest constraints (read first)

- **There is no Python on watchOS or Wear OS.** The watch app is Swift/SwiftUI (Xcode); the Wear OS app is Kotlin (Android Studio). Neither can talk to the bridge directly in any robust, background-friendly way — watchOS/Wear OS background networking to an arbitrary LAN host is unreliable and battery-hostile. **The paired phone is the network egress.** Watch → phone (vendor transport) → phone forwards HTTP → bridge. This is the same "sensor device relays through a paired phone" shape as the Meta-glasses toolkit.
- **Apple requires a paid Apple Developer Program membership** ($99/yr) to run a watchOS app on physical hardware, use background modes, and configure App Groups / `NSMicrophoneUsageDescription`. The 7-day free-provisioning path cannot ship background audio reliably and expires. **Treat the paid membership as a hard requirement.**
- **Watches transcribe nothing.** They capture compressed audio + sensor context and hand it off. **All STT runs on the Jarvis host** via the existing `app/audio/stt.py:transcribe_bytes(pcm_bytes, sample_rate)`. This keeps the local-first privacy posture (redaction + audit log stay on the host).
- **Background audio is bounded.** watchOS gives a short foreground/active-session window plus limited background audio; Wear OS foreground services can record longer but drain battery. Design for **short "voice memo / idea capture" clips (target ≤ 60 s, hard cap configurable)**, not continuous open-mic.

---

### 1. Ingest API (shared by both watch companions + the phone client)

The bridge today exposes only `GET /health` and `WS /ws` (`app/bridge/api.py`). Watch companions need **file upload**, which WebSocket text frames are poor at, so add two HTTP endpoints to `create_app()` in `app/bridge/api.py`. Auth reuses `app/bridge/auth.py:validate_token` — no new auth model.

**Auth:** `Authorization: Bearer <bridge_token>` header. Add a helper mirroring the WS check:

```python
# app/bridge/auth.py  (add)
def validate_bearer(header_value: str | None) -> bool:
    if not header_value or not header_value.startswith("Bearer "):
        return False
    return validate_token(header_value[len("Bearer "):].strip())
```

**Endpoint A — audio ingest (multipart):**

```
POST /ingest/audio
Authorization: Bearer <bridge_token>
Content-Type: multipart/form-data
  file:     <binary>   # audio: wav/pcm16 mono, or m4a/opus (see §1.1)
  meta:     <json>     # IngestMeta, see below
→ 200 {"ok": true, "utterance_id": <int>, "transcript": "<text>", "confidence": <float>}
→ 401 {"ok": false, "error": "unauthorized"}
→ 415 {"ok": false, "error": "unsupported_media"}
```

**Endpoint B — context/sensor ingest (JSON, no audio):** used for sensor-only pings, notes typed on the phone, and "idea capture" text.

```
POST /ingest/context
Authorization: Bearer <bridge_token>
Content-Type: application/json
  { "meta": IngestMeta, "text": "<optional note text>", "sensors": Sensors }
→ 200 {"ok": true, "utterance_id": <int|null>, "fact_ids": [<int>...]}
```

**`IngestMeta` schema (identical field names on iOS + Android):**

```json
{
  "source": "apple_watch | wear_os | phone",
  "device_id": "stable-uuid-per-install",
  "device_name": "Chris's Apple Watch",
  "capture_id": "uuid-per-capture",
  "captured_at": 1751330400.0,          // unix seconds, capture start
  "duration_ms": 4200,                   // audio length; 0 for context-only
  "kind": "voice_memo | idea | ambient | sensor_only",
  "audio_format": "wav_pcm16 | m4a_aac | opus",
  "sample_rate": 16000,
  "channels": 1,
  "sensors": Sensors,                    // may be null
  "client_app_version": "1.0.0"
}
```

**`Sensors` schema (all fields optional; omit what you don't have — never send zeros as "unknown"):**

```json
{
  "heart_rate_bpm": 78,
  "heart_rate_ts": 1751330399.0,
  "steps_today": 5231,
  "location": {                 // present only if the user granted location + it's cheap to read
    "lat": 37.7749, "lon": -122.4194,
    "accuracy_m": 12.0, "ts": 1751330398.0,
    "source": "phone_gps"       // watches forward the PHONE's GPS; see §2.4 / §3.4
  },
  "motion": "still | walking | running | automotive | cycling | unknown"
}
```

**Server-side handler behavior** (new module `app/bridge/ingest.py`, called from the two routes):

1. `validate_bearer(...)` → else 401.
2. If audio present: decode to PCM16 mono (see §1.1) → `transcribe_bytes(pcm_bytes, sample_rate)` from `app/audio/stt.py` → `(text, confidence)`.
3. Redact: `from app.privacy.redaction import redact_pii` on any text before it is persisted/logged (matches existing bridge privacy posture).
4. Persist to memory using **existing** stores — no new tables required:
   - `app/memory/sqlite_store.py:add_utterance(role="user", text=<transcript_or_note>, meta={...IngestMeta minus audio_format..., "channel": source, "sensors": Sensors})`. Returns the row; expose the new id (add a `RETURNING id`/`lastrowid` return to `add_utterance` — currently returns `None`).
   - Index for semantic search: call the same path the conversation indexer uses (`app/memory/conversation_indexer.py` / `faiss_index.py`) so the memo is retrievable by the assistant. Reuse whatever the WS/browser context path already calls; do not hand-roll a second FAISS write.
   - Sensors of lasting interest → `add_fact(key, value)` (e.g. `add_fact("last_known_location", "37.7749,-122.4194 @ 2026-06-30T22:00Z")`). Return those `fact_ids`.
5. Write a searchable **note** to the notes directory (`~/.jarvis/notes/`, the Notes skill's location) so memos are documented as files, one Markdown file per `capture_id`:
   `~/.jarvis/notes/2026-06-30-<kind>-<capture_id>.md` with front-matter mirroring `IngestMeta` and the transcript body.
6. Audit: `from app.privacy.audit import log_audit_event; log_audit_event("ingest", action=kind, detail=source, metadata={"device_id":..., "capture_id":..., "duration_ms":..., "has_location": bool})`. `detail` is auto-redacted by the audit module.
7. Register/refresh the device row in the existing `devices` table (`sqlite_store` schema: `id, device_type, name, address, capabilities, last_seen, status`): `id=device_id`, `device_type="apple_watch"|"wear_os"|"phone"`, `name=device_name`, `capabilities=json(["audio","hr","steps","location?"])`, `last_seen=now`, `status="active"`.

**Config additions** (`app/config.py`, same static-method style):

```python
@staticmethod
def ingest_enabled() -> bool:
    return os.environ.get("JARVIS_INGEST", "true").lower() in ("1","true","yes")

@staticmethod
def ingest_max_audio_seconds() -> int:
    try: return int(os.environ.get("JARVIS_INGEST_MAX_AUDIO_S", "120"))
    except ValueError: return 120
```

#### 1.1 Audio format contract

- **watchOS** records with `AVAudioRecorder` → easiest reliable output is **AAC in `.m4a`** (`kAudioFormatMPEG4AAC`). Decode server-side with the ffmpeg already available in the Docker image (or `av`/`pydub`) to PCM16 16 kHz mono before `transcribe_bytes`.
- **Wear OS** records with `AudioRecord` → raw **PCM16**; wrap in a WAV header on the phone (trivial) and POST as `audio_format: "wav_pcm16"`, `sample_rate: 16000`. No transcode needed.
- Canonical target for STT: **16 kHz, mono, PCM16.** `transcribe_bytes` already resamples if `sample_rate != 16000`, so sending 16 kHz avoids a resample step.

---

### 2. Apple Watch client

**Two targets in one Xcode project:** `JarvisWatch` (watchOS app + optional Widget/Complication extension) and `JarvisPhone` (iOS companion). They communicate via **WatchConnectivity**; the phone is the only device that touches the network.

#### 2.1 watchOS capture app (`JarvisWatch`)

Responsibilities: quick-start a capture, record a short clip, attach cheap sensor context, hand the file to the phone.

- **Recorder:** `AVAudioRecorder`.
  - `AVAudioSession` category `.record` (or `.playAndRecord`), `setActive(true)`.
  - Settings: `AVFormatIDKey: kAudioFormatMPEG4AAC`, `AVSampleRateKey: 16000`, `AVNumberOfChannelsKey: 1`, `AVEncoderAudioQualityKey: .medium`. Output → app-container temp file `capture-<uuid>.m4a`.
  - Enforce `ingest_max_audio_seconds` client-side with a timer; auto-stop.
- **Entry points (quick-actions):**
  1. **App button** — big "Hold to capture" / "Tap to start–tap to stop" SwiftUI view.
  2. **Complication / Smart Stack Widget** — a `WidgetKit` accessory complication whose tap deep-links (via `widgetURL(URL("jarvis://capture?kind=idea"))`) into the app already in recording state. This is the "glance at wrist → capture an idea" path.
  3. **Digital Crown / Action button** *(honest limit)*: the hardware Action button (Ultra) can launch the app via a Shortcut; you cannot bind a truly custom system gesture. Document as "best-effort", not guaranteed.
- **Background audio:** to keep recording if the wrist drops or the app backgrounds mid-clip, the **iOS companion** declares `UIBackgroundModes: ["audio"]` (watch background-audio is anchored to an active audio session). Keep clips short; do not promise multi-minute background capture.
- **Sensor context on the watch (cheap only):**
  - **Heart rate:** `HealthKit` `HKAnchoredObjectQuery` / most-recent `HKQuantitySample` for `.heartRate`. Read the latest cached sample at capture start — do **not** start a live workout session just to get one HR value (that's expensive). If no fresh sample, omit the field.
  - **Steps:** `HealthKit` `HKStatisticsQuery` sum of `.stepCount` for "today". Cheap, cached by HealthKit.
  - **Location:** *do not* run `CLLocationManager` on the watch for this — it's power-hungry and often just proxies the phone. Leave `location` null on the watch; the **phone** fills it in (§2.4) as `source: "phone_gps"`.
- **Handoff to phone:** on stop, build `IngestMeta` (kind, captured_at, duration_ms, sensors) as a `[String: Any]` dict and send **both** the file and metadata:
  - `WCSession.default.transferFile(fileURL, metadata: ingestMetaDict)` — **background file transfer**, survives app suspension, retries automatically. This is the primary path for the audio clip.
  - For a **sensor-only** ping (no audio, e.g. "mark my location + HR now"), use `WCSession.default.sendMessage(_:replyHandler:errorHandler:)` if reachable, else `transferUserInfo(_:)` (queued, guaranteed delivery). Small JSON only.

#### 2.2 Required `Info.plist` keys

**watchOS app target (`JarvisWatch`):**
- `NSMicrophoneUsageDescription` — "Jarvis records short voice memos to transcribe and save."
- `NSHealthShareUsageDescription` — "Jarvis reads your latest heart rate and step count to add context to captures." (required for any HealthKit read)
- `WKBackgroundModes` (array) including `"audio"` — for continued recording while backgrounded.
- App Group entitlement `group.com.<you>.jarvis` (shared with the phone target, for staging files/metadata if you don't send purely over WC).

**iOS companion (`JarvisPhone`):**
- `NSMicrophoneUsageDescription` — required because the app links the mic entitlement chain used by the watch session (Apple requires the string on the iOS app even when capture happens on the watch).
- `NSHealthShareUsageDescription` — if the phone also reads Health.
- `NSLocationWhenInUseUsageDescription` — "Jarvis attaches your approximate location to captures you make." (for §2.4 phone GPS).
- `NSMotionUsageDescription` — if you read `CMMotionActivityManager` for the `motion` field.
- `UIBackgroundModes` (array) including `"audio"` (anchors watch background audio) and optionally `"fetch"`/`"processing"` for retrying queued uploads.
- App Group entitlement `group.com.<you>.jarvis` (must match the watch).
- `NSAppTransportSecurity`: because the bridge is plain HTTP on the LAN, add an ATS exception for the bridge host **only** (`NSExceptionDomains` for the Tailscale hostname / LAN IP), or — preferred — reach the bridge over **HTTPS via Cloudflare Tunnel / Tailscale** and avoid the ATS carve-out. (See on-the-go reachability, §4.)

#### 2.3 iOS companion (`JarvisPhone`) — receive + forward

- Implement `WCSessionDelegate`:
  - `session(_:didReceive file: WCSessionFile)` → `file.fileURL` is the transferred audio, `file.metadata` is the `IngestMeta` dict. **Copy the file out of the temporary URL immediately** (it's deleted after the delegate returns).
  - `session(_:didReceiveMessage:)` / `didReceiveUserInfo:` → sensor-only payloads → POST to `/ingest/context`.
- **Forward audio:** build `multipart/form-data`, `file` = the `.m4a`, `meta` = JSON of the enriched `IngestMeta`, POST to `POST /ingest/audio` with `Authorization: Bearer <bridge_token>`.
- **Reliability:** enqueue uploads in a local queue (Core Data / a simple file queue in the App Group container). Retry with `URLSession` **background configuration** (`URLSessionConfiguration.background(withIdentifier:)`) so uploads complete even if the app is suspended. On non-2xx, keep the item and back off. De-dupe on `capture_id` (server treats repeated `capture_id` as idempotent — see §5).
- **Token provisioning:** paste/scan the bridge token once (QR from the desktop UI is ideal), store in **Keychain**. Never hardcode.

#### 2.4 Phone-side sensor enrichment (cheap)

Before forwarding, the phone fills gaps the watch left null:
- **Location:** `CLLocationManager.requestLocation()` (one-shot, When-In-Use) → set `sensors.location` with `source: "phone_gps"`. Only if the user granted location; otherwise omit.
- **Motion:** `CMMotionActivityManager.queryActivityStarting(...)` for the capture window → map to `motion` enum. Optional.
- Merge into `IngestMeta.sensors` without overwriting watch-provided HR/steps.

#### 2.5 Apple data path (concrete, per capture)

```
[watchOS JarvisWatch]
  tap complication (jarvis://capture?kind=idea) → app opens recording
  AVAudioRecorder → capture-<uuid>.m4a (AAC 16k mono)
  HealthKit: latest HR sample + today's step sum → sensors{}
  on stop → WCSession.transferFile(m4a, metadata: IngestMeta)   // background, retried
        │
        ▼  (WatchConnectivity, no network)
[iOS JarvisPhone]  WCSessionDelegate.didReceive(file)
  copy m4a out of temp URL
  CLLocationManager one-shot → sensors.location {source: phone_gps}
  build multipart(file=m4a, meta=IngestMeta)
  URLSession(background) POST → https://<bridge>/ingest/audio  (Bearer token)
        │
        ▼  (LAN direct, or Tailscale / Cloudflare Tunnel when away — §4)
[Jarvis bridge :8765]  app/bridge/ingest.py
  validate_bearer → decode m4a→PCM16 16k → stt.transcribe_bytes()
  redact_pii → add_utterance(role="user", meta{channel:"apple_watch", sensors})
  → FAISS index, write ~/.jarvis/notes/<...>.md, add_fact(location…)
  → log_audit_event("ingest", ...) → upsert devices row
  200 {ok, utterance_id, transcript, confidence}
```

---

### 3. Wear OS client

**Two Gradle modules:** `:wear` (Wear OS app, Kotlin) and `:mobile` (Android companion, Kotlin). They sync over the **Wearable Data Layer**; the phone is the network egress.

#### 3.1 Wear OS capture app (`:wear`)

- **Recorder:** `AudioRecord` (raw PCM, most control) with `MediaRecorder.AudioSource.MIC`, `sampleRateInHz = 16000`, `CHANNEL_IN_MONO`, `ENCODING_PCM_16BIT`. Read the PCM into a buffer; wrap with a minimal WAV header (44-byte) when handing off, or send raw PCM + declare `audio_format: "opus"` only if you actually encode Opus (don't claim a format you didn't produce).
- **Foreground service** for the recording (`ForegroundServiceType` `microphone`) so capture isn't killed mid-clip. Enforce the max-seconds cap.
- **Entry points:**
  1. App UI: "Tap to capture" Compose-for-Wear button.
  2. **Tile** (`TileService`) with a "Capture idea" action that launches the app already recording.
  3. **Complication** (`ComplicationDataSourceService`) tap → launch. (Custom hardware-gesture binding is not available; document as such.)
- **Sensor context on the watch (cheap only):**
  - **Heart rate:** `SensorManager` `Sensor.TYPE_HEART_RATE`, register a one-shot/short listener at capture start, take the latest value, unregister. Requires `BODY_SENSORS` permission. Don't hold the listener open (battery).
  - **Steps:** `Sensor.TYPE_STEP_COUNTER` (cumulative since boot) — cache a baseline and compute "today" on the phone, or just forward the raw counter and let the phone diff. `ACTIVITY_RECOGNITION` permission for step/activity APIs.
  - **Location:** as with Apple, leave null on the watch; the **phone** fills GPS (`source: "phone_gps"`). If the watch has its own GPS and the user opts in, you *may* use `FusedLocationProviderClient` on-watch, but treat it as expensive/off-by-default.
- **Handoff to phone (Data Layer):**
  - **Audio (larger, streamed):** `ChannelClient.openChannel(nodeId, "/jarvis/audio/<capture_id>")` and stream the WAV/PCM bytes. `ChannelClient` is the correct API for large binary payloads (`DataClient` assets are size-limited and higher-latency).
  - **Metadata (`IngestMeta`):** `DataClient.putDataItem` at path `/jarvis/meta/<capture_id>` with a `DataMap` (or a small `MessageClient.sendMessage` to `/jarvis/meta`). Keyed by `capture_id` so the phone joins audio+meta.
  - **Sensor-only ping:** `MessageClient.sendMessage(nodeId, "/jarvis/sensor", bytes)` — small JSON, low latency.

#### 3.2 Required permissions / manifest

**`:wear` `AndroidManifest.xml` + runtime requests:**
- `android.permission.RECORD_AUDIO` (runtime).
- `android.permission.BODY_SENSORS` (runtime) — heart rate.
- `android.permission.ACTIVITY_RECOGNITION` (runtime) — steps/activity.
- `android.permission.FOREGROUND_SERVICE` + `android.permission.FOREGROUND_SERVICE_MICROPHONE`, service declared with `foregroundServiceType="microphone"`.
- `<uses-feature android:name="android.hardware.microphone">`.
- (Location, only if used on-watch) `ACCESS_FINE_LOCATION` / `ACCESS_COARSE_LOCATION`.

**`:mobile` `AndroidManifest.xml`:**
- `android.permission.INTERNET`, `ACCESS_NETWORK_STATE`.
- `ACCESS_FINE_LOCATION` / `ACCESS_COARSE_LOCATION` (for §3.4 phone GPS; use `FusedLocationProviderClient`).
- `ACTIVITY_RECOGNITION` (optional, for `motion`).
- Play Services (`play-services-wearable`, `play-services-location`).
- `usesCleartextTraffic`: if hitting the bridge over plain HTTP on the LAN, add a `network_security_config.xml` allowing cleartext to the bridge host only — preferred is HTTPS via Tunnel/Tailscale (§4) and no cleartext.

#### 3.3 Android companion (`:mobile`) — receive + forward

- Implement a `WearableListenerService`:
  - `onChannelOpened(channel)` for `"/jarvis/audio/*"` → read the InputStream to a temp file `capture-<id>.wav`.
  - `onDataChanged(dataEvents)` for `/jarvis/meta/*` → parse `DataMap` → `IngestMeta`.
  - `onMessageReceived(msg)` for `/jarvis/sensor` → sensor-only → POST `/ingest/context`.
  - Join audio+meta by `capture_id` (buffer whichever arrives first).
- **Forward audio:** OkHttp `MultipartBody` (`file` part = WAV, `meta` part = JSON), `POST /ingest/audio`, header `Authorization: Bearer <bridge_token>`.
- **Reliability:** enqueue with **WorkManager** (`OneTimeWorkRequest`, `NetworkType.CONNECTED`, exponential backoff) so uploads survive process death and offline periods. De-dupe on `capture_id`.
- **Token:** store in `EncryptedSharedPreferences`; provision once via QR scan from the desktop UI.

#### 3.4 Phone-side enrichment (cheap)

- **Location:** `FusedLocationProviderClient.getCurrentLocation(PRIORITY_BALANCED_POWER_ACCURACY, ...)` one-shot → `sensors.location` with `source: "phone_gps"`, only if permission granted.
- **Steps normalization:** if the watch sent the raw cumulative `TYPE_STEP_COUNTER`, diff against the stored midnight baseline to produce `steps_today`.
- **Motion:** `ActivityRecognitionClient` → `motion` enum. Optional.

#### 3.5 Wear OS data path (concrete, per capture)

```
[Wear :wear]
  tap Tile "Capture idea" → foreground service (microphone) starts
  AudioRecord → PCM16 16k mono buffer → WAV
  SensorManager: latest HEART_RATE + STEP_COUNTER → sensors{}
  ChannelClient.openChannel("/jarvis/audio/<id>") → stream WAV bytes
  DataClient.putDataItem("/jarvis/meta/<id>", DataMap: IngestMeta)
        │
        ▼  (Wearable Data Layer, no network)
[Android :mobile]  WearableListenerService
  onChannelOpened → temp capture-<id>.wav ;  onDataChanged → IngestMeta
  FusedLocationProvider one-shot → sensors.location {source: phone_gps}
  WorkManager → OkHttp multipart(file=wav, meta=IngestMeta)
  POST → https://<bridge>/ingest/audio  (Bearer token)
        │
        ▼  (LAN direct, or Tailscale / Cloudflare Tunnel when away — §4)
[Jarvis bridge :8765]  app/bridge/ingest.py
  validate_bearer → wav is already PCM16 16k → stt.transcribe_bytes()
  redact_pii → add_utterance(meta{channel:"wear_os", sensors})
  → FAISS index → ~/.jarvis/notes/<...>.md → add_fact(location…)
  → log_audit_event("ingest", ...) → upsert devices row
  200 {ok, utterance_id, transcript, confidence}
```

---

### 4. On-the-go reachability (both platforms)

When away from home, the phone can't reach the home LAN's `:8765`. The companion apps target a **configurable base URL**, resolved in this order:
1. **Tailscale** (recommended): both phone and the Jarvis host join the tailnet; the app points at `https://<host>.<tailnet>.ts.net:8765` (or the tailnet IP). Private WireGuard mesh, no open ports, no ATS/cleartext carve-out needed if you front it with TLS.
2. **Cloudflare Tunnel:** `cloudflared` runs as a container in the existing service plane, publishes the bridge as `https://jarvis.<yourdomain>`. Public HTTPS, no inbound ports. **Because it's public, the Bearer token is now the only thing between the internet and ingest — rotate it and consider IP/Access rules.**
3. **Cloud VPS ingest:** deploy the bridge/ingest container to a VPS via the existing Docker setup; phones hit it directly. Higher exposure; least local-first.

The base URL + token live in Keychain / EncryptedSharedPreferences and are settable in each companion's settings screen. Same `IngestMeta`/endpoints regardless of transport.

---

### 5. Cross-cutting details

- **Idempotency:** `/ingest/audio` and `/ingest/context` are idempotent on `capture_id`. The handler checks whether a note/utterance for that `capture_id` already exists (store `capture_id` in the utterance `meta` and query it) and returns the prior `utterance_id` instead of re-transcribing. This makes the phone's retry queues safe.
- **Privacy parity:** every ingested transcript passes through `redact_pii` before persistence and every ingest emits `log_audit_event("ingest", ...)`, so watch captures inherit the same redaction + append-only audit guarantees as local voice. Sensor fields (HR, location) are logged only as booleans/coarse metadata in the audit `metadata` (`has_location`), never raw coordinates in the audit detail.
- **Consent gating:** respect the existing `Config.ingest_enabled()`; if false, endpoints return `403 {"ok": false, "error": "ingest_disabled"}` so a user can hard-off remote capture from the desktop.
- **What NOT to build:** no on-watch transcription, no continuous open-mic streaming, no custom watch gestures, no direct watch→bridge networking. Those either don't exist on the platforms or fight the battery/OS and would misrepresent the verified constraints.

### 6. Build/setup step list

**Apple:**
1. Enroll in the Apple Developer Program (paid) — required for device install, background audio, App Groups, HealthKit.
2. Xcode project with `JarvisPhone` (iOS) + `JarvisWatch` (watchOS) targets; add the `group.com.<you>.jarvis` App Group to both.
3. Add `Info.plist` keys per §2.2; enable HealthKit + Background Modes (audio) capabilities.
4. Implement `AVAudioRecorder` capture + HealthKit reads on watch; `WCSessionDelegate` receive + `URLSession(background)` forward on phone.
5. Provision the bridge token (QR) into Keychain; set base URL (LAN / Tailscale / Tunnel).
6. Add `/ingest/audio`, `/ingest/context` to `app/bridge/api.py` + `app/bridge/ingest.py`; make `add_utterance` return the new id.

**Wear OS:**
1. Android Studio project with `:wear` + `:mobile` modules; add `play-services-wearable`.
2. Manifest permissions + foreground-service (microphone) per §3.2.
3. Implement `AudioRecord` + `SensorManager` on watch; `ChannelClient`/`DataClient` handoff.
4. `WearableListenerService` receive + WorkManager/OkHttp forward on phone.
5. Provision token (EncryptedSharedPreferences) + base URL.
6. Same server endpoints as Apple — one ingest surface for all clients.

### 7. Relevant existing files (absolute paths)

- Bridge app (add routes here): `app/bridge/api.py`
- New ingest handler (create): `app/bridge/ingest.py`
- Auth (add `validate_bearer`): `app/bridge/auth.py`
- STT used server-side: `app/audio/stt.py` (`transcribe_bytes(pcm_bytes, sample_rate)`)
- Memory persistence: `app/memory/sqlite_store.py` (`add_utterance`, `add_fact`; `devices` table)
- Semantic index: `app/memory/faiss_index.py`, `.../app/memory/conversation_indexer.py`
- Redaction + audit: `app/privacy/redaction.py` (`redact_pii`), `.../app/privacy/audit.py` (`log_audit_event`)
- Config (add `ingest_*`, token source): `app/config.py` (`bridge_token`; `JARVIS_HOME=~/.jarvis`, notes at `~/.jarvis/notes`)


## F. Security & Privacy

## Security & Privacy — Always-On Capture (Meta glasses, Apple Watch, Wear OS, generic phone)

> Design owner: security-privacy. This section governs every path where a wearable/phone streams **audio, photos, video, notes, or location** into the Jarvis bridge. It extends the existing components rather than replacing them: `app/bridge/auth.py:validate_token`, `app/privacy/redaction.py`, `app/privacy/audit.py:log_audit_event`, `app/config.py:Config`, and the `devices` table already defined in `app/memory/sqlite_store.py:ensure_schema`.

### 0. Threat model & honest limits (read first)

**What we can enforce (server side, in this repo):** per-device credentials, TLS termination policy, encryption-at-rest of captured blobs, PII redaction before any cloud LLM call, a hard local-only switch, retention/auto-purge, and audit logging of every ingest.

**What we *cannot* technically enforce, and must handle by policy + UX instead:**
- **Meta glasses have no on-device code.** Per the verified facts, the developer app runs on the *paired iOS/Android phone*; the glasses only relay sensor data. So "encryption at rest on the glasses" and "a capture LED we control" are **not ours to implement** — the hardware capture LED is Meta's, and it is the only capture indicator on the glasses themselves. Our indicator lives in the phone relay app + the Jarvis UI. Do not claim otherwise to users.
- **No Python on watchOS; Wear OS is Kotlin.** All crypto/redaction on those devices is native (CryptoKit / Android Keystore). This repo secures the *ingest endpoint and everything after it*. The device-side sections below are specifications the Swift/Kotlin apps must meet, not Python we ship.
- **A capture indicator can be defeated** by a determined operator (tape over an LED, muting a chime). We provide the indicator and the consent gate; we cannot guarantee bystanders see it. This is why the legal section (§9) is mandatory, not optional.
- **Redaction is best-effort.** `redact_pii` is regex-based (see `app/privacy/redaction.py`) and will miss names, addresses, spoken account numbers, faces in images, and audio content. Redaction reduces leakage to cloud LLMs; it is **not** anonymization. Photos/video are **never** sent to a cloud LLM unless the user explicitly opts in per-capture (§6).

---

### 1. Per-device credentials (issue / rotate / revoke)

**Never reuse `config.bridge_token`.** That single token (auto-generated in `Config.bridge_token`, `app/config.py:56`) stays scoped to the local browser extension only. Wearables and phones get their own credentials so any one device can be revoked without cutting off the others.

#### 1.1 New table — `device_tokens`
Add to `app/memory/sqlite_store.py:ensure_schema()` (sits alongside the existing `devices` table):

```sql
CREATE TABLE IF NOT EXISTS device_tokens (
    device_id     TEXT PRIMARY KEY,          -- ULID, also FK to devices.id
    device_type   TEXT NOT NULL,             -- 'meta_glasses'|'apple_watch'|'wear_os'|'phone_generic'
    display_name  TEXT,                      -- "Chris's Ray-Bans"
    token_hash    TEXT NOT NULL,             -- BLAKE2b-256 hex of the secret (secret never stored)
    token_prefix  TEXT NOT NULL,             -- first 8 chars of secret, for display/audit only
    scopes        TEXT NOT NULL DEFAULT '[]',-- JSON: ["audio","photo","video","location","note"]
    created_at    REAL NOT NULL,
    expires_at    REAL,                       -- NULL = no expiry; default now + 90d
    last_used_at  REAL,
    rotated_from  TEXT,                        -- previous device_id/token_prefix if rotated
    revoked_at    REAL,                        -- non-NULL = revoked, reject immediately
    local_only    INTEGER NOT NULL DEFAULT 0  -- per-device override of global local-only (§7)
);
CREATE INDEX IF NOT EXISTS idx_device_tokens_type ON device_tokens(device_type);
```

#### 1.2 Token format & storage
- Secret = `"jarvis_dev_" + secrets.token_urlsafe(32)` (matches the entropy of `Config.bridge_token`).
- Store **only** `token_hash = hashlib.blake2b(secret.encode(), digest_size=32).hexdigest()` and `token_prefix = secret[11:19]`. The plaintext secret is shown **once** at enrollment (QR + copy button) and never persisted server-side.
- Constant-time compare on validation (`hmac.compare_digest`).

#### 1.3 New module — `app/bridge/device_auth.py`
```python
def enroll_device(device_type: str, display_name: str, scopes: list[str],
                  ttl_days: int = 90, local_only: bool = False) -> tuple[str, str]:
    """Create a device credential. Returns (device_id, plaintext_secret).
    Secret is returned ONCE; only its BLAKE2b hash is stored. Emits
    log_audit_event('device_enroll', ...)."""

def validate_device_token(secret: str) -> dict | None:
    """Return the device_tokens row (as dict) if the secret is valid,
    not expired, and not revoked; else None. Updates last_used_at.
    Constant-time hash compare. Emits 'device_auth_fail' on miss."""

def rotate_device_token(device_id: str) -> tuple[str, str]:
    """Issue a new secret for the same device_id, set rotated_from,
    invalidate the old hash. Returns (device_id, new_secret)."""

def revoke_device_token(device_id: str, reason: str = "") -> bool:
    """Set revoked_at=now(). Idempotent. Emits 'device_revoke'."""

def list_device_tokens() -> list[dict]:
    """Return non-secret metadata (prefix, type, scopes, last_used, status)
    for the settings UI. Never returns token_hash."""
```

`validate_token` in `app/bridge/auth.py` stays as-is (extension path). The ingest endpoints call `validate_device_token` instead.

#### 1.4 Rotation & revocation policy
- **Auto-rotate** when `expires_at` is within 7 days: server accepts the old token but returns header `X-Jarvis-Rotate: required`; the device app calls `POST /v1/device/rotate` (below) to get a new secret. Old secret hard-fails at `expires_at`.
- **Revoke** on: user taps "Remove device" in settings; N (default 20) consecutive `device_auth_fail`s from one source IP within 10 min (throttle + auto-revoke that device_id if the prefix is known); or lost-device report. Revocation is immediate (checked on every request).
- **On revoke, purge** that device's in-flight/unprocessed captures (§8) so a stolen-but-revoked device leaves no readable residue.

#### 1.5 Enrollment endpoints (added to `app/bridge/api.py`)
Enrollment is a privileged action — it must be authorized by the **local operator**, not a device. Gate it behind `config.bridge_token` (operator-only) OR the desktop UI:
```
POST /v1/device/enroll        body: {device_type, display_name, scopes, ttl_days, local_only}
                              auth: Bearer <bridge_token>   → {device_id, secret, qr_png_b64}
POST /v1/device/rotate        auth: Bearer <current device secret>   → {device_id, secret}
POST /v1/device/revoke        body: {device_id, reason}  auth: Bearer <bridge_token> → {ok}
GET  /v1/device/list          auth: Bearer <bridge_token>  → [ {device_id, prefix, ...} ]
```

---

### 2. TLS everywhere

The bridge today binds plain HTTP on `127.0.0.1:8765` (`app/bridge/api.py`). On-LAN and on-the-go paths must be TLS. **No captured audio/photo/video/location may ever transit cleartext off the loopback interface.**

- **Loopback (extension, same host):** `http://127.0.0.1:8765` remains allowed — never leaves the machine.
- **Home LAN (phone/watch → desktop):** front the bridge with a reverse proxy terminating TLS (add `caddy` or `nginx` to `docker-compose.mac.yml`). Self-signed is unacceptable for wearables (cert pinning pain); use one of:
  - **Tailscale** (verified option): device and desktop join the tailnet; reach `https://<host>.<tailnet>.ts.net:8765`. WireGuard already encrypts; still terminate TLS behind it so the app enforces `https://` uniformly. Preferred default — no public exposure.
  - **Cloudflare Tunnel** (verified option): run `cloudflared` as a container (already Docker-friendly per the facts); public HTTPS with a real cert, no open inbound ports. Use when Tailscale can't be installed on a device.
- **Enforcement in code:** ingest handlers reject any request whose `X-Forwarded-Proto` is not `https` unless the peer is loopback. Add:
  ```python
  # app/bridge/tls_guard.py
  def require_secure_transport(request) -> None:
      if request.client.host in ("127.0.0.1", "::1"):
          return
      if request.headers.get("x-forwarded-proto", "http") != "https":
          raise HTTPException(403, "TLS required for remote capture ingest")
  ```
- **Device side:** iOS App Transport Security default (no cleartext exception); Wear OS `network_security_config` with `cleartextTrafficPermitted="false"`; pin the tunnel/tailnet cert where the platform allows.
- **WebSocket:** streaming audio uses `wss://` only (the `/ws/ingest` path in §3). The existing `/ws` handler must also refuse remote non-TLS peers via the guard above.

---

### 3. Ingest endpoints & audio-streaming path

New router `app/bridge/ingest.py`, mounted in `create_app()`. All handlers: (1) `require_secure_transport`, (2) `validate_device_token`, (3) scope check, (4) `log_audit_event` (§8), (5) encrypt-at-rest (§4), (6) redact-before-cloud (§6).

```
POST /v1/ingest/audio     multipart: file=<pcm/opus/wav>, meta=<json>   scope: audio
POST /v1/ingest/photo     multipart: file=<jpeg/heic>,  meta=<json>     scope: photo
POST /v1/ingest/video     multipart: file=<mp4>,        meta=<json>     scope: video
POST /v1/ingest/note      json: {text, meta}                            scope: note
POST /v1/ingest/location  json: {lat, lon, accuracy_m, ts, meta}        scope: location
WS   /ws/ingest           frames: auth → {audio chunks} → final         scope: audio
```

**Shared `meta` envelope (every ingest):**
```json
{
  "device_id": "01J...ULID",
  "captured_at": 1751330000.12,
  "capture_consent": true,
  "capture_indicator_shown": true,
  "source": "meta_glasses|apple_watch|wear_os|phone_generic",
  "mime": "audio/opus",
  "sample_rate": 16000,
  "duration_ms": 4200,
  "geo_included": false,
  "bystander_notice_ack": true
}
```
- **`capture_consent` and `capture_indicator_shown` must both be `true`** or the server rejects with `409 consent_required` and audits `ingest_rejected_no_consent`. This is the server-side enforcement of §5.
- Audio path reuses STT exactly as-is: `transcribe_bytes(pcm_bytes, sample_rate)` / `transcribe_audio(samples)` from `app/audio/stt.py`. Transcription happens **locally** (faster-whisper, CPU) — audio bytes never need a cloud round-trip to become text.
- Resulting transcript/note is written to memory via `add_utterance(role="capture", text=..., meta={...})` and the notes skill (`~/.jarvis/notes`), then indexed by FAISS — making captures searchable, per the goal.

---

### 4. Encryption at rest for captures

Captured blobs (audio/photo/video) are highly sensitive and **must not** sit in cleartext under `~/.jarvis`. The SQLite DB stores only transcripts + metadata + pointers; raw media is encrypted on disk.

#### 4.1 New paths (add to `app/config.py`)
```python
CAPTURES_DIR = JARVIS_HOME / "captures"          # encrypted blobs live here
DEVICE_KEYS_PATH = JARVIS_HOME / "device_keys"   # 0700 dir, key material
```
Add both to `_ensure_dirs()`.

#### 4.2 Key management — `app/privacy/capture_crypto.py`
- **Master key**: 32 random bytes at first run, stored in the OS keychain when available (macOS Keychain via `keyring`; fall back to `~/.jarvis/device_keys/master.key`, mode `0600`, dir `0700`). Never in `config.json`, never in env, never logged.
- **Per-capture encryption**: AES-256-GCM (via `cryptography`), fresh 96-bit nonce per blob. Envelope stored next to ciphertext:
  ```
  ~/.jarvis/captures/<yyyy>/<mm>/<capture_id>.enc     # nonce(12) || ciphertext || tag(16)
  ```
- API:
  ```python
  def encrypt_capture(plaintext: bytes, capture_id: str) -> Path   # returns .enc path
  def decrypt_capture(capture_id: str) -> bytes                    # for local playback/reprocess
  def purge_capture(capture_id: str) -> bool                       # secure delete (§8)
  ```
- **Captures index table** (`sqlite_store.py`):
  ```sql
  CREATE TABLE IF NOT EXISTS captures (
      capture_id   TEXT PRIMARY KEY,      -- ULID
      device_id    TEXT NOT NULL,
      kind         TEXT NOT NULL,         -- audio|photo|video|note|location
      enc_path     TEXT,                  -- NULL for note/location (no blob)
      transcript   TEXT,                  -- for audio, after local STT
      redacted     INTEGER DEFAULT 0,     -- 1 once PII-scrubbed for any cloud use
      captured_at  REAL NOT NULL,
      ingested_at  REAL NOT NULL,
      expires_at   REAL,                  -- retention deadline (§8)
      purged_at    REAL,
      local_only   INTEGER DEFAULT 0
  );
  ```
- **DB-at-rest**: SQLite is not encrypted by GCM above. Document this: for full DB encryption, run on a FileVault/LUKS volume, or migrate to SQLCipher (out of scope here — call it out honestly, don't silently imply the DB is encrypted).

---

### 5. Consent & visible capture indicator

**Consent is per-session and per-capture, enforced on both device and server.**

- **First-run device consent**: enrollment (§1.5) requires the operator to accept a capture-consent agreement (stored as preference `capture_consent_accepted_at` via `set_preference`). No enrollment without it.
- **Visible indicator (device-specific, honest about limits):**
  - **Meta glasses:** the **hardware capture LED is Meta's** and is the authoritative bystander indicator — we do not and cannot control it. Our phone relay app must additionally show a persistent "Jarvis is capturing" banner and require a deliberate start gesture (fixed swipe/pinch only — no custom gestures per the facts). Set `capture_indicator_shown=true` only when both the relay banner is up and a capture session is active.
  - **Apple Watch:** the watchOS recording UI shows a red status dot; the app displays a "Recording for Jarvis" complication/notification while `AVAudioRecorder` is active and the `UIBackgroundModes: audio` session is live. An audible start/stop chime is on by default.
  - **Wear OS:** ongoing high-priority notification + red mic tile while `AudioRecord`/`MediaRecorder` runs; a start/stop chime.
  - **Generic phone:** foreground-service notification (Android) / persistent banner (iOS) whenever streaming.
- **Server-side gate:** `POST /v1/ingest/*` rejects with `409 consent_required` unless `capture_consent && capture_indicator_shown` (see §3). Every rejection is audited.
- **Panic stop / mute:** a `POST /v1/capture/stop` (any valid device token, no scope needed) immediately halts sessions for that device and audits `capture_panic_stop`. The desktop UI has a global "Stop all capture" that revokes nothing but flips a runtime flag rejecting all ingest until re-armed.

---

### 6. PII redaction before any cloud LLM

Reuse `app/privacy/redaction.py` exactly; do not fork it.

- **Text (transcripts, notes):** before any capture-derived text is placed in a prompt for a **cloud** adapter (`AnthropicAdapter`, `OpenAICompatAdapter`), pass the whole payload dict through `redact_for_cloud(payload)` (deep-walks and applies `redact_pii`). This runs in the LLM selector boundary so it covers every cloud adapter uniformly. Mark `captures.redacted=1` after scrubbing.
- **Location:** never send raw `lat/lon` to a cloud LLM. Coarsen to a place label or a ~1 km geohash locally first; treat precise coordinates like PII. Add `("GEO_COORD", ...)` handling by coarsening rather than `[REDACTED]` so the assistant still has useful context.
- **Photos/video:** **not** sent to any cloud LLM by default. If the user opts in per-capture (explicit tap, audited as `cloud_vision_optin`), send only that single blob, and only after an on-device face/plate blur pass if available; otherwise warn that faces are visible. Never batch-send the capture store to the cloud.
- **Local adapters exempt:** Ollama / llama-cpp / rule-based run on-box, so redaction is not required for correctness there — but still redact if the local endpoint is a *remote* Ollama (`OLLAMA_BASE_URL` not localhost). Add a check: if the base URL host is not loopback, treat it as cloud for redaction purposes.
- **Belt-and-suspenders:** `log_audit_event` already redacts its `detail` via `_redact_for_audit`, so audit entries can't leak PII even if a caller passes raw text.

---

### 7. Local-only processing mode

A hard kill-switch that guarantees **no capture-derived data leaves the machine**, for sensitive environments.

- **Config toggle** (add to `Config` alongside the existing booleans in `app/config.py:46-54`):
  ```python
  self.local_only_mode: bool = self._data.get("local_only_mode", False)
  ```
  and add `"local_only_mode"` to the `valid` set in `set_toggle`. Default **off**, but **force-on** whenever the app can't reach a keychain/secure store (fail closed).
- **Effect when on (or when a device's `device_tokens.local_only=1`):**
  - LLM selector must **skip** `AnthropicAdapter` and any non-loopback `OpenAICompatAdapter`/Ollama, falling to local Ollama/llama-cpp/rule-based only. Enforced in `app/llm/selector.py` by short-circuiting cloud adapters when `get_config().local_only_mode`.
  - Cloud vision opt-in (§6) is disabled and greyed out.
  - Cloudflare Tunnel egress for captures is refused (Tailscale-only, since that's a private mesh, not public egress).
- **Precedence:** per-device `local_only` OR global `local_only_mode` ⇒ local processing. Most restrictive wins.
- **Audit:** flipping the toggle emits `local_only_mode_changed`.

---

### 8. Audit logging of every ingest + retention/auto-purge

#### 8.1 Audit every ingest
Reuse `log_audit_event` (`app/privacy/audit.py`). Emit one event per ingest, per rejection, and per lifecycle action. Field mapping:
```python
log_audit_event(
    "capture_ingest",
    action="audio",                 # kind
    detail=transcript_or_summary,   # auto-redacted by _redact_for_audit
    risk_tier="capture",
    user_confirmed=meta["capture_consent"],
    metadata={
        "device_id": meta["device_id"],
        "capture_id": capture_id,
        "source": meta["source"],
        "mime": meta["mime"],
        "duration_ms": meta.get("duration_ms"),
        "geo_included": meta.get("geo_included", False),
        "indicator_shown": meta["capture_indicator_shown"],
        "sent_to_cloud": False,      # flip true only on cloud opt-in
        "redacted": True,
    },
)
```
Event types to standardize: `capture_ingest`, `ingest_rejected_no_consent`, `device_enroll`, `device_rotate`, `device_revoke`, `device_auth_fail`, `cloud_vision_optin`, `capture_panic_stop`, `capture_purged`, `local_only_mode_changed`. The audit log auto-rotates and auto-purges at 30 days already (`app/privacy/audit.py:18`).

#### 8.2 Retention & auto-purge policy
Sensible defaults, all overridable in `config.json`:

| Capture kind | Raw blob TTL | Transcript/derived TTL |
|---|---|---|
| audio | 7 days | 90 days (searchable notes/memory) |
| photo | 30 days | 90 days (caption/label) |
| video | 7 days | 90 days (caption/label) |
| note | n/a | indefinite (user content) |
| location | 24 h precise / then coarsened | 30 days coarse |

- `captures.expires_at` set at ingest = `ingested_at + TTL`. A purge job (`app/tasks/`, run hourly via the existing scheduler) calls `purge_capture(capture_id)` for every row past `expires_at`: overwrite the `.enc` file then unlink, set `purged_at`, keep the metadata row so the audit trail stays intact, and emit `capture_purged`.
- **Immediate purge triggers:** device revoke (§1.4), "Stop all capture", GDPR/CCPA erasure request (extend `clear_audit_log`-style flow to `captures` + blobs), and `local_only` violations.
- **Config keys:**
  ```json
  { "retention": { "audio_blob_days": 7, "photo_blob_days": 30,
                   "video_blob_days": 7, "location_precise_hours": 24,
                   "derived_days": 90 } }
  ```

---

### 9. Legal notes — recording others (two-party-consent jurisdictions)

**This is a compliance requirement, not advice-for-flavor. Surface it in the product, not just docs.**

- **Two-party (all-party) consent states/countries:** In the US, jurisdictions including **California, Florida, Illinois, Maryland, Massachusetts, Michigan, Montana, Nevada, New Hampshire, Pennsylvania, Washington, Connecticut, Delaware** (and others) require **all parties** to consent to recording a private conversation. Federally and in one-party states, only one party need consent. Outside the US, e.g. much of the EU, GDPR + local law treats recording identifiable people as processing personal data requiring a lawful basis. **These lists change — do not hard-code them as legal truth; treat them as a warning trigger, and tell the user to confirm local law.**
- **Product enforcement:**
  - On first audio/video enrollment, show a one-time modal: "Recording others may require their consent. In some places all parties must agree. You are responsible for complying with local law." Store `set_preference("recording_law_ack_at", ts)`; block capture until acknowledged.
  - The visible capture indicator (§5) is the good-faith notice-to-bystanders mechanism. Never let a device suppress it.
  - **Geofenced hint (optional, best-effort):** using the coarse location already ingested, if the device is in a known all-party-consent jurisdiction, show a non-blocking "all-party consent may apply here" banner. This is a nudge, not legal certainty — label it as such.
- **Data-subject rights:** captures of identifiable third parties are their personal data too. The erasure flow (§8) and audit trail (§8.1) are what let the operator honor a bystander's deletion request. Retention defaults (§8.2) are deliberately short for raw media to limit exposure.
- **Explicitly out of scope / honest limit:** this section is not legal advice, and the app cannot determine consent status of bystanders. It provides notice, short retention, consent gating, and an audit trail — the operator remains legally responsible.

---

### 10. Implementation checklist (order of work)

1. **Schema**: add `device_tokens` + `captures` tables to `app/memory/sqlite_store.py:ensure_schema`; add `CAPTURES_DIR`, `DEVICE_KEYS_PATH` to `app/config.py` + `_ensure_dirs`.
2. **Config**: add `local_only_mode` boolean + retention keys to `Config`; extend `set_toggle` valid set.
3. **Crypto**: implement `app/privacy/capture_crypto.py` (AES-256-GCM, keychain-backed master key, fail-closed).
4. **Device auth**: implement `app/bridge/device_auth.py` (enroll/validate/rotate/revoke, BLAKE2b hashes, constant-time compare).
5. **TLS guard**: `app/bridge/tls_guard.py:require_secure_transport`; wire into every ingest handler and the existing `/ws`.
6. **Ingest router**: `app/bridge/ingest.py` (§3), mounted in `create_app()`; reuse `transcribe_bytes`, `add_utterance`, notes skill, FAISS index.
7. **Redaction boundary**: enforce `redact_for_cloud` at the cloud-adapter edge in `app/llm/selector.py`; coarsen location; gate photos/video behind explicit opt-in; treat non-loopback Ollama as cloud.
8. **Local-only enforcement**: short-circuit cloud adapters in `selector.py` when `local_only_mode` or per-device `local_only`.
9. **Audit**: standardize the event types in §8.1 across all handlers using `log_audit_event`.
10. **Retention job**: hourly purge task in `app/tasks/` calling `purge_capture`; wire immediate-purge triggers.
11. **Consent/legal UX**: enrollment consent + recording-law modal + capture indicator contract for each device app (spec handed to the Swift/Kotlin/phone-relay teams); server-side `409 consent_required` gate.
12. **Transport**: add Caddy/Cloudflared services to `docker-compose.mac.yml`; document Tailscale-first, Cloudflare-Tunnel-fallback, VPS-optional.

**Non-negotiables:** raw media never in cleartext off loopback; captures never to a cloud LLM without per-capture opt-in; every ingest audited; single `bridge_token` never reused for devices; consent + indicator required before any byte is accepted.



---

# Part 2 — Video Understanding (describing what happens in a video, beyond audio transcription)

Problem: a single vision-language model guessing over a few frames is unreliable
for exact counts, tracking specific people, covering every second, and
fine detail. Fix: a **hybrid pipeline** — deterministic specialized models
(object detection, multi-object tracking, pose, OCR) produce hard evidence;
the VLM only narrates and answers questions grounded in that evidence, always
with a confidence score + provenance (timestamp, track id, detector confidence).

**Honest non-goals (not solvable to a reliable degree; do not build on them):**
lipreading silent video (use audio instead), forensic/court-grade certainty,
and identifying unknown people (identity needs opt-in face enrollment and is
privacy/legally sensitive — default OFF).

## G.0 Overview

## Video Understanding in Jarvis CLS — the hybrid pipeline

**The problem with the naive approach.** Today `app/vision/analyzer.py` sends **one** image + a prompt to a vision-language model (VLM). Point that at a video by grabbing 4 arbitrary frames and you get a fluent guess: VLMs miscount ("about three people"), can't hold a specific person across time ("*those two*"), and invent detail on frames they never saw. That is exactly the failure this design refuses to ship.

**The core principle: measure first, narrate second.** A video is turned into *evidence* by deterministic specialized models, and the VLM is only allowed to **narrate over that evidence** — it never originates a count, an ID, or a timestamp. When the VLM's prose disagrees with the detector, **the detector wins** and the answer is flagged. This is enforced structurally at the data layer, not by politely asking the model.

**The five stages (each fixes a specific VLM weakness):**

| Stage | Tool (verified) | Fixes |
|---|---|---|
| **Adaptive frame sampling** | ffmpeg / OpenCV + PySceneDetect | *Coverage.* Dense sampling where motion/scene-change happens, sparse over a static wall; scene cuts get their own opening frame. So we never "miss the moment two people start doing something," and never burn 900 frames on one wall. |
| **Object detection** | Ultralytics YOLO (yolo11) | *Counting.* Counts come from the detector's boxes, using the **frame-max rule** (max simultaneous count of a class in any single frame of a scene) — never summed across frames, never the VLM's guess. |
| **Multi-object tracking** | ByteTrack / BoT-SORT (bundled) | *"Those two."* Stable per-video track IDs turn "those two people" into `track #3` and `track #7` with trajectories, so a specific person is followed across frames. |
| **Pose → coarse action cues** | MediaPipe / RTMPose | *Grounding verbs.* A small **closed vocabulary** (sitting/standing/walking/reaching/holding/…) from keypoint geometry — a hint to the VLM and a cross-check against its verbs (claims "running" but motion ≈ 0 → downgraded). |
| **Frame OCR** | tesseract (in repo) / PaddleOCR | *Reading.* On-screen text ("GATE 22") comes from OCR, not the VLM squinting. |
| **VLM narration + zoom/verify** | existing `analyze_image` pattern (Anthropic or a local VLM) | *Description only.* Gets counts/IDs as fixed facts, narrates the shot, and on hard questions **crops+upscales** the tracked subjects and re-queries at higher resolution, then cross-checks every claim against the evidence. |

The audio track is **not** guessed from lips — it is demuxed and sent to the existing `app/audio/stt.py` (faster-whisper). Lipreading (AV-HuBERT/Auto-AVSR) is a declared **non-goal**.

**Why this is more reliable than a VLM alone.** Counts are stable and traceable (a `COUNT(DISTINCT track_id)` or frame-max, not a vibe); a named subject persists across frames; coverage is adaptive so fast action isn't skipped; and every claim carries **provenance (timestamp, track id, detector confidence) + a confidence band**. A structural invariant rejects any non-refused, non-uncertain answer that has *zero* evidence records — fabrication is a `ContractViolation`, not a bad day.

**Honest by contract.** A deterministic footage-quality gate (blur/darkness/resolution/motion, pure OpenCV) *caps* confidence before the VLM ever runs; the VLM can only *lower* a band, never raise it. Confidence is an enum band (`HIGH/MEDIUM/LOW/UNCERTAIN`), not a fake percentage, because detector scores and STT avg-logprob aren't calibrated real-world probabilities. Non-goals refuse with a typed reason rather than guess: lipreading, identity without opt-in enrollment, cross-video re-ID, emotion/intent/demographics, and anything forensic/court-grade. Bad footage yields "I can't tell reliably," not a confident hallucination.

## G.0 Plain-English capability (what it will and will NOT do)

## What Jarvis can — and cannot — do with your video (plain English)

**How it works, in one sentence:** Jarvis **measures your video first and describes it second.** Specialized tools count the people, follow each one, and read any on-screen text; only then does the language model write the description — and it is only allowed to explain what those tools already found.

**What it WILL do:**
- **Count reliably.** "How many people?" is answered by a detector/tracker, not a guess — and the same tools follow *"those two people"* across the clip as steady, per-video labels (person #1, person #2).
- **Describe what's happening**, shot by shot, over time — "in the first shot two people are together at a bench; then the camera turns and one walks away" — with the actions grounded in motion and pose, not invented.
- **Read on-screen text** (signs, labels, screens) with OCR.
- **Transcribe speech from the video's audio track** using the existing speech-to-text.
- **Show its work.** Every statement comes with a **timestamp, which subject it refers to, and a confidence level** (high / medium / low / not sure). You can see how many frames, if any, were sent to a cloud service to answer.
- **Say "I'm not sure."** On dark, blurry, far-away, or fast-moving footage it lowers confidence or declines — instead of making something up.

**What it will NOT do (by design, non-negotiable):**
- **It will not read lips.** Speech comes only from the audio track. No audio, no reliable speech — it says so rather than guessing from mouths.
- **It will not name people.** Out of the box, people are anonymous "person #1 / #2" for that one video only. Putting a name to a face requires you to explicitly turn on and enroll it, and even then it's hedged. There is no recognizing a stranger, and no matching a person from one video to another.
- **It will not judge feelings, intent, honesty, age, gender, or ethnicity.** It describes visible physical actions, never inner states or protected traits.
- **It is not forensic or court-grade.** It's a helpful, honest description with confidence and provenance — an assistant's best effort, never proof.
- **It won't rescue bad footage.** A dark or blurry frame stays a dark or blurry frame; the answer reflects that.

**Two honesty caveats a non-expert should hear up front:**
1. **This depends on a capture pipeline that isn't built yet.** The video-understanding design assumes videos are already being uploaded and stored by the wearables capture layer — and that layer is still a plan, not code. The vision pieces can be built and tested against sample clips now, but the full "upload a video, then ask about it" flow needs that ingest work to land first.
2. **On this Mac, deep analysis is slow.** The counting/tracking/pose models run fast on a GPU box; on the laptop alone they're CPU-bound, so a long clip takes real time. That's a hardware reality the design states plainly rather than hiding.

**Net:** Jarvis becomes genuinely trustworthy on the things a lone AI usually fumbles — *how many, which one, what's written, what was said* — precisely because it refuses to let the language model make those up, and it tells you its confidence and evidence every time.

## G.0 Buildable now (Python, headlessly testable) vs needs a model host

## What can be built + headlessly unit-tested **right now**, vs. what needs a chosen VLM/GPU host

I verified the repo before writing this. The reused primitives the design leans on are all **real and present**: `analyze_image` / `_analyze_anthropic` / `_cache_key` / `_get_cached` / `_set_cache` (`app/vision/analyzer.py`), `transcribe_bytes` returning an avg-logprob confidence (`app/audio/stt.py`), `TaskOrchestrator.submit` (`app/tasks/orchestrator.py`), `embed_text` + `faiss_index.add`, `redact_pii` (`app/privacy/redaction.py`), `log_audit_event` (`app/privacy/audit.py`), `app/scheduler.py`, the `Config` static-getter + `_ensure_dirs()` pattern (`app/config.py`), `ensure_schema()` with `CREATE TABLE IF NOT EXISTS` (`app/memory/sqlite_store.py`), and `docker-compose.gpu.yml` already serving vllm/whisper/embeddings. `numpy` and `Pillow` are installed.

### ⚠️ Prerequisite that is NOT built yet (read this first)
The whole design *consumes a video blob + `captures` manifest row* produced by the wearables ingest layer — **`POST /v1/capture/video`, `CAPTURES_DIR` (`~/.jarvis/captures/`), the `captures` table, `insert_capture`/`get_capture`, and `app/bridge/ingest/`**. I grepped: **none of these exist in code.** `WEARABLES_PLAN.md` is an untracked planning doc (it shows up in `git status` as `??`). So the video pipeline's *input contract* is itself unimplemented. **Buildable-now must be scoped against this:** either the ingest layer is built first (or in parallel), or the video package is developed and tested against a **local fixture path + a stubbed `captures` shim**, which is exactly how the tests below are written (a checked-in tiny `.mp4` + monkeypatched capture lookup). Do not claim the end-to-end `/v1/capture/{id}/ask` flow works until ingest lands.

### BUILDABLE-NOW (pure Python, headless, no GPU, no network, no phone)
- **Config + storage plumbing.** Add `FRAMES_DIR`/`VIDEO_CACHE_DIR`/`derived/` constants + `_ensure_dirs()` entries, and the `JARVIS_VIDEO_*` / `frame_*` static getters — trivially unit-testable against env vars.
- **SQLite schema.** Add the new tables to `ensure_schema()` (`video_shots`, `video_frames`/`video_tracks`, `video_events`/`video_analysis`, `video_evidence`, `face_enrollment`). Test: schema creates idempotently; store writers round-trip; purge cascades.
  - ⚠️ **Schema conflict to resolve before coding:** the facets independently define **different, incompatible** `video_analysis` (one = per-video job header keyed by `capture_id`; another = per-*question* answer row with `question`/`answer_text`) and two different `video_shots`/`video_tracks` column sets. These must be reconciled into one canonical schema first, or the tables will collide in `ensure_schema()`.
- **Frame extraction (`frames.py`) with the OpenCV fallback backend.** ffmpeg is **absent on this Mac** (verified) but bundled in Docker, so the pure-pip `opencv-python-headless` decode path is what runs locally. Needs a new `video` extras group (`opencv-python-headless`, `scenedetect[opencv]`) — **not installed yet** (verified `import cv2`/`scenedetect` both fail). Once added, headlessly testable with a checked-in ~3–5s fixture clip: probe metadata; single-shot fallback on a 1-shot clip; content-detector splits a 2-shot clip; motion density raises frame count in a moving segment; black/blurry frame dropped by quality (variance-of-Laplacian); two identical frames collapse by phash; `max_frames` cap keeps scene-cut frames over baseline; `degraded=True` when the decoder backend is forced missing.
- **Quality gate + confidence math + the answer contract (`contract.py`/`provenance.py`).** Pure Python, zero model deps — the highest-value thing to build first. Unit tests (mirroring the existing `tests/test_vision.py` style): `answer_envelope()` raises `ContractViolation` on a non-refused, non-uncertain answer with empty evidence; a count differing from the distinct-track-ID count is corrected (detector wins, VLM can't raise a band); lipreading/emotion/identity-off questions refuse with the correct typed `RefusalReason`; a scene below `min_usable_frame_ratio` sets `degraded_footage` and caps at `LOW` with a disclaimer.
- **The counting rule + evidence aggregation (`evidence.py`).** `count_by_class` = `COUNT(DISTINCT track_id)` / frame-max — computed in Python from stored rows and unit-tested against synthetic detections with **no models loaded**.
- **Orchestration + narration wiring, with mocked models.** `pipeline.py::analyze_video` on the existing `TaskOrchestrator`; `narrate.py` reusing `analyze_image` unchanged (so its disk cache + OCR fallback come for free); `summary.py` writing one note + a single FAISS `add` (not per-event — FAISS `add` rewrites under a lock); the `video_qa` skill as a `BaseSkill`. End-to-end test with a fixture mp4 + **monkeypatched detector returning 2 person tracks** + **monkeypatched `analyze_image`**: assert 2 `video_tracks`, a `shot_narration` event, a note on disk, exactly one FAISS add, `status='indexed'`, and — critically — that "how many people" is answered **from tracks, with the VLM never consulted for the count**.
- **OCR on frames** via the existing `app/vision/ocr.py` (tesseract) with no new wiring.

### BUILDABLE-NOW but weight/latency must be validated (real model, CPU, slow — honest)
- **Ultralytics YOLO detection + ByteTrack tracking** (`model.track(..., persist=True)`) and **MediaPipe pose** run in-process on CPU on the Mac. The **code path** ships now behind the `perception.py` local/remote switch; the **exact weight** (`yolo11n` for CPU vs `yolo11m`/RT-DETR on GPU), tracker choice (`bytetrack` vs `botsort`), and pose model are `Config`-driven and **must be validated at build time** — including against the **CI Python-3.11 pin** (tflite/openwakeword), since MediaPipe/Ultralytics wheels need to resolve there. CI keeps these mocked so tests don't need weights.

### NEEDS A CHOSEN VLM / GPU HOST (choose + validate at build time — config, not code)
- **Which VLM narrates.** Cloud Anthropic Vision via the existing adapter is the default and works today through `analyze_image`. A **local** video-capable VLM (Qwen2-VL / MiniCPM-V / moondream) requires standing up the `vlm` service in `docker-compose.gpu.yml` and pointing a URL at it — the image tags in the compose file are **placeholders to validate**. Frame-based prompting is provider-agnostic, so no code changes, but *which* model and its quality/latency/cost on real captures is an at-build decision.
- **GPU offload plane.** The `perception` FastAPI service (`services/perception/`) is buildable-now (ultralytics + FastAPI), but real-time throughput, the exact GPU weights, and the compose wiring need a Linux/NVIDIA host to validate. On the Mac the local CPU path is the reality and long videos will be slow — state this, don't promise real-time.
- **ffmpeg-backed decode + demux** is only exercised inside Docker (absent on host), so the ffmpeg path and audio-demux → `transcribe_bytes` need validation in the container.
- **Threshold tuning** (PySceneDetect threshold, blur/dark/motion cutoffs, `video_max_frames`/`video_max_vlm_calls`) are starting points to calibrate on real wearable footage, not constants.



## G1. Frame extraction & adaptive sampling

## F. Frame Extraction & Adaptive Sampling

Design owner: `frame-sampling`. This facet turns a stored video blob into a **frames manifest**: a de-duplicated, quality-filtered, shot-segmented set of keyframes with per-frame timestamps, quality scores, and sampling provenance. It is the *first stage* of the hybrid video pipeline — every downstream facet (object detection/tracking, pose, OCR, VLM narration) reads this manifest instead of re-decoding the video. The design principle it exists to satisfy: **never let a VLM guess over 4 arbitrary frames.** We sample *adaptively* — dense where things move or change, sparse where nothing happens — so we don't miss the moment two people start doing something, and we don't burn compute on 900 near-identical frames of a static wall.

Everything here is grounded in the existing repo and the verified tool list. It invents no models.

### 0. Ground truth this builds on (verified in-repo)

- **Video source.** The wearables plan (`WEARABLES_PLAN.md`) stores every uploaded video as a raw blob under `~/.jarvis/captures/blobs/<YYYY-MM-DD>/cap_<ULID>.mp4` with a `captures` manifest row (`type='video'`, `blob_path`, `content_sha256`, `status`, `meta` JSON). This facet consumes `blob_path`; it does not touch the ingest HTTP surface.
- **ffmpeg is NOT guaranteed on the bare host.** Verified: `which ffmpeg` fails on this Mac; ffmpeg is present only in the Docker image (`Dockerfile`, and the GPU service plane `docker-compose.gpu.yml`). Frame extraction therefore has **two backends** and must fail loudly (not silently emit garbage) when neither is available. This mirrors the ingest facet's `media.py` "install ffmpeg" 415/422 posture.
- **OpenCV / PySceneDetect / Ultralytics are NOT installed yet.** Verified: `import cv2`, `import scenedetect`, `import ultralytics` all fail in `.venv`. This facet adds `opencv-python-headless` and `scenedetect[opencv]` as **new optional dependencies** (extras group `video`, so the base voice-assistant install stays lean). Ultralytics/YOLO belongs to the detection facet, not this one — frame-sampling produces frames; it does not run detectors.
- **`numpy` and `Pillow` are already dependencies** (verified in `pyproject.toml`). Blur/quality scoring uses numpy + OpenCV; JPEG encoding of keyframes uses Pillow or OpenCV `imencode`.
- **Existing vision code is still-image only.** `app/vision/analyzer.py::analyze_image(path, prompt)` sends ONE image to the Anthropic vision API; `app/vision/ocr.py::extract_text(path)` is the tesseract path. This facet writes **keyframe image files** that those functions can be called on unchanged — a keyframe is just a `.jpg` on disk.
- **Storage conventions.** `app/config.py` defines paths as module-level `Path` constants and registers them in `_ensure_dirs()`; `Config` exposes **static-method env getters** (e.g. `vision_enabled()`, `stt_model()`). SQLite is `~/.jarvis/jarvis.db` via `app/memory/sqlite_store.py` (thread-local `_get_conn()`, WAL, `ensure_schema()`). We follow all three patterns exactly.

### 1. Where this lives (new package)

```
app/vision/video/
  __init__.py
  frames.py         # public entrypoint: extract_frames(video_path, cap_id) -> FramesManifest
  decode.py         # backend abstraction: ffmpeg CLI  |  OpenCV VideoCapture
  probe.py          # ffprobe / cv2 metadata: duration, fps, w/h, rotation, has_audio
  shots.py          # PySceneDetect shot/segment segmentation
  sampling.py       # baseline-fps + scene-change + motion-density sampler
  quality.py        # blur (variance-of-Laplacian) + exposure + resolution scoring
  keyframe.py       # per-shot keyframe selection + JPEG writer
  store.py          # frames manifest: SQLite table + frames.jsonl mirror
  schema.py         # dataclasses: FrameRecord, ShotRecord, FramesManifest
```

Nothing here mounts on the FastAPI bridge. The entrypoint is called by the video-pipeline orchestrator (the ingest facet's background STT/video worker calls `extract_frames(...)` before handing shots to the detection/VLM facets). It is a **pure function of a blob path**, so it is unit-testable headlessly with a tiny checked-in `.mp4`/`.mkv` fixture — no phone, no network.

### 2. On-disk layout under `~/.jarvis/captures/`

Add to `app/config.py` (module constants, then register in `_ensure_dirs()`):

```python
CAPTURES_DIR   = JARVIS_HOME / "captures"           # already added by ingest facet
FRAMES_DIR     = CAPTURES_DIR / "frames"            # extracted keyframe JPEGs, sharded by capture id
FRAMES_MANIFEST_JSONL = CAPTURES_DIR / "frames.jsonl"   # append-only mirror
```

Keyframes are written per-capture so a capture's frames can be purged as a unit (retention facet):

```
~/.jarvis/captures/frames/
  cap_01J8Z.../
    shot000_kf00_t0000120ms.jpg     # shot index, keyframe index within shot, ts_ms
    shot000_kf01_t0000980ms.jpg
    shot001_kf00_t0003400ms.jpg
    ...
    _preview_contact_sheet.jpg      # optional NxM montage for human/debug + one-shot VLM overview
```

We store **JPEG at quality ~85, long-edge clamped to 1280 px** by default (`Config.frame_max_edge_px()`), because (a) that's the resolution band both the Anthropic vision API and local VLMs actually use, and (b) full-res frames waste disk and upload bytes. Raw video stays the source of truth; frames are a derived, purgeable cache.

### 3. Frames manifest — the schema (this facet's output contract)

Two SQLite tables added to `sqlite_store.ensure_schema()` (source of truth), mirrored append-only to `frames.jsonl`.

```sql
-- One row per shot/segment of the video.
CREATE TABLE IF NOT EXISTS video_shots (
    id            TEXT PRIMARY KEY,         -- "<capture_id>:shot<NNN>"
    capture_id    TEXT NOT NULL,            -- FK -> captures.id
    shot_index    INTEGER NOT NULL,         -- 0-based, in play order
    start_ms      INTEGER NOT NULL,         -- inclusive
    end_ms        INTEGER NOT NULL,         -- exclusive
    duration_ms   INTEGER NOT NULL,
    detector      TEXT NOT NULL,            -- 'scenedetect_content' | 'scenedetect_adaptive' | 'single_shot'
    cut_score     REAL,                     -- detector's cut strength at the boundary (NULL for first shot)
    n_frames      INTEGER NOT NULL DEFAULT 0,  -- keyframes sampled from this shot
    meta          TEXT                      -- JSON: avg_motion, dominant, notes
);
CREATE INDEX IF NOT EXISTS idx_shots_capture ON video_shots(capture_id, shot_index);

-- One row per SELECTED keyframe (garbage frames are dropped, not stored).
CREATE TABLE IF NOT EXISTS video_frames (
    id            TEXT PRIMARY KEY,         -- "<capture_id>:f<NNNNN>"
    capture_id    TEXT NOT NULL,            -- FK -> captures.id
    shot_id       TEXT NOT NULL,            -- FK -> video_shots.id
    frame_index   INTEGER NOT NULL,         -- global 0-based over kept frames, play order
    source_frame_no INTEGER,                -- original decoder frame number (provenance)
    ts_ms         INTEGER NOT NULL,         -- presentation timestamp, ms from video start
    reason        TEXT NOT NULL,            -- why sampled: 'baseline'|'scene_cut'|'motion_peak'|'shot_keyframe'
    jpeg_path     TEXT NOT NULL,            -- absolute path under FRAMES_DIR
    width         INTEGER NOT NULL,
    height        INTEGER NOT NULL,
    blur_score    REAL NOT NULL,            -- variance-of-Laplacian; higher = sharper
    exposure_score REAL NOT NULL,           -- 0..1; distance from clipped black/white
    quality       REAL NOT NULL,            -- 0..1 combined; frames below threshold were dropped pre-store
    motion_score  REAL,                     -- mean abs frame-diff vs previous decoded frame (0..1), NULL if unknown
    phash         TEXT,                     -- 64-bit perceptual hash hex, for near-dup collapse
    is_keyframe   INTEGER NOT NULL DEFAULT 0  -- 1 = chosen representative of its shot
);
CREATE INDEX IF NOT EXISTS idx_frames_capture ON video_frames(capture_id, frame_index);
CREATE INDEX IF NOT EXISTS idx_frames_shot ON video_frames(shot_id, ts_ms);
CREATE INDEX IF NOT EXISTS idx_frames_ts ON video_frames(capture_id, ts_ms);
```

JSONL mirror record (one object per kept frame, same shape) so a capture's sampling is greppable without SQLite and survives DB loss. SQLite is authoritative.

The in-memory dataclasses returned to callers (`app/vision/video/schema.py`):

```python
@dataclass(frozen=True)
class FrameRecord:
    id: str
    capture_id: str
    shot_id: str
    frame_index: int
    source_frame_no: int | None
    ts_ms: int
    reason: str                 # 'baseline'|'scene_cut'|'motion_peak'|'shot_keyframe'
    jpeg_path: str
    width: int
    height: int
    blur_score: float
    exposure_score: float
    quality: float              # 0..1
    motion_score: float | None
    phash: str | None
    is_keyframe: bool

@dataclass(frozen=True)
class ShotRecord:
    id: str
    capture_id: str
    shot_index: int
    start_ms: int
    end_ms: int
    duration_ms: int
    detector: str
    cut_score: float | None
    frame_indices: list[int]    # frame_index values belonging to this shot
    keyframe_index: int | None  # frame_index of the shot's chosen keyframe

@dataclass(frozen=True)
class FramesManifest:
    capture_id: str
    video_path: str
    duration_ms: int
    src_fps: float
    width: int
    height: int
    rotation: int               # 0/90/180/270 from container metadata
    has_audio: bool             # audio track goes to app/audio/stt.py, not here
    sampling_profile: str       # 'balanced'|'dense'|'sparse' (see §7)
    shots: list[ShotRecord]
    frames: list[FrameRecord]
    n_frames_decoded: int       # total frames the sampler *looked at*
    n_frames_kept: int          # frames written to disk (== len(frames))
    n_frames_dropped_quality: int
    n_frames_dropped_dup: int
    degraded: bool              # true if we fell back (no ffmpeg, unreadable, etc.)
    degraded_reason: str | None
    elapsed_ms: int             # wall-clock extraction cost (for the cost model / logs)
```

Every downstream answer inherits provenance from this: an object-tracking result cites `frame_id + ts_ms + shot_id`, a VLM narration cites which `frame_index`es it saw. **Nothing produced downstream may claim a timestamp or count that isn't traceable to a `video_frames` row.** That is how "more reliable than a VLM guessing" is enforced at the data layer.

### 4. Public entrypoint & function signatures

```python
# app/vision/video/frames.py
def extract_frames(
    video_path: str | Path,
    capture_id: str,
    *,
    profile: str = "balanced",          # 'balanced' | 'dense' | 'sparse'  (§7)
    baseline_fps: float | None = None,  # override; else Config.frame_baseline_fps()
    max_frames: int | None = None,      # hard cap; else Config.frame_max_total()
    write_jpeg: bool = True,            # False = manifest only (metadata pass, for costing)
    contact_sheet: bool = True,
) -> FramesManifest:
    """Decode `video_path`, segment into shots, adaptively sample + quality-filter
    frames, write keyframe JPEGs, persist the frames manifest, return it.
    Idempotent per capture_id: re-running deletes prior frames rows + JPEGs first.
    Never raises on a decodable-but-ugly video; on undecodable input returns a
    FramesManifest with degraded=True and zero frames (caller decides fallback)."""
```

Supporting signatures:

```python
# probe.py
def probe_video(video_path: Path) -> VideoMeta:          # duration_ms, src_fps, w, h, rotation, has_audio, container
    """ffprobe if available, else cv2.VideoCapture props. Raises DecodeUnavailable if neither works."""

# decode.py
def iter_decoded_frames(video_path: Path, meta: VideoMeta, *, target_fps: float
                        ) -> Iterator[DecodedFrame]:      # DecodedFrame = (frame_no, ts_ms, bgr_ndarray)
    """Stream frames at ~target_fps (decimated from src). ffmpeg-pipe backend preferred;
    OpenCV grab/retrieve fallback. Streaming — never loads the whole video into RAM."""

# shots.py
def detect_shots(video_path: Path, meta: VideoMeta, *, mode: str) -> list[tuple[int,int,float]]:
    """PySceneDetect. mode='content' (HSV content detector, good default) or 'adaptive'
    (handles slow fades / camera motion better, fewer false cuts). Returns
    (start_ms, end_ms, cut_score) per shot. Falls back to one whole-video shot on failure."""

# sampling.py
def plan_samples(shots: list[Shot], meta: VideoMeta, *, baseline_fps: float,
                 motion_by_ms: dict[int,float], profile: str, max_frames: int
                 ) -> list[SamplePoint]:                  # SamplePoint = (ts_ms, reason, shot_id)
    """Merge three sources of sample timestamps (baseline grid, scene cuts, motion peaks),
    dedupe/space them by a min-gap, and clamp to max_frames by keeping highest-priority
    reasons first (scene_cut > motion_peak > baseline)."""

# quality.py
def score_frame(bgr: np.ndarray) -> tuple[float, float, float]:   # (blur, exposure, quality)
def perceptual_hash(bgr: np.ndarray) -> str                       # 64-bit dHash hex

# keyframe.py
def pick_shot_keyframe(frames: list[FrameRecord]) -> int          # argmax(quality * centrality)
def write_keyframe_jpeg(bgr: np.ndarray, dest: Path, max_edge: int, q: int = 85) -> tuple[int,int]

# store.py
def save_manifest(m: FramesManifest) -> None
def load_manifest(capture_id: str) -> FramesManifest | None
def purge_frames(capture_id: str) -> None                          # rows + JPEG dir (retention/idempotent rerun)
```

### 5. The algorithm (step list)

`extract_frames` runs this pipeline. Each step degrades gracefully instead of aborting.

1. **Probe** (`probe_video`). Get `duration_ms, src_fps, w, h, rotation, has_audio, container`. If neither ffprobe nor cv2 can open the file → return `degraded=True, degraded_reason="undecodable"`, zero frames. **Audio is not our job**: `has_audio` is recorded so the video worker sends the demuxed track to `app/audio/stt.py`, but this facet never transcribes.

2. **Shot segmentation** (`detect_shots`, PySceneDetect). Default `mode='content'` (`ContentDetector`, threshold from `Config.frame_scene_threshold()`, default 27.0). For long/steady wearable footage where content-detector over-cuts on head-bob, `mode='adaptive'` (`AdaptiveDetector`) is the configured alternative. Output: ordered `(start_ms, end_ms, cut_score)`. On failure or a video shorter than `min_shot_ms` → a **single synthetic shot** spanning the whole clip (`detector='single_shot'`). Each shot is described *separately* downstream — this is what lets Jarvis say "in the first shot two people are shaking hands; then the camera turns and one of them walks away" instead of averaging the whole clip into mush.

3. **Decode + motion pass** (`iter_decoded_frames` at `target_fps = analysis_fps`, default 4 fps — the rate we *look* at, distinct from the rate we *keep*). For each decoded frame compute `motion_score` = mean absolute difference vs the previous decoded frame's downscaled grayscale (cheap, no optical flow). Accumulate `motion_by_ms`. This single streaming pass also feeds steps 4–6 so we decode the video **once**.

4. **Adaptive sample planning** (`plan_samples`). Build the kept-frame timestamp set by merging three sources:
   - **Baseline grid**: one sample every `1/baseline_fps` seconds (default 1 fps) — guarantees no gap larger than ~1 s even in dead-static footage, so we never "miss what happens between frames."
   - **Scene-change samples**: one frame just *after* each shot cut (shots are described separately, so each needs its own opening frame).
   - **Motion-triggered density**: where `motion_score` exceeds `Config.frame_motion_threshold()`, raise local sampling to `Config.frame_motion_fps()` (default 4 fps). This is the fix for "two people doing something" — hands/bodies moving generate high frame-diff, so we get dense coverage exactly there and sparse coverage of the static background.
   Merge, sort by `ts_ms`, enforce a **min gap** (`Config.frame_min_gap_ms()`, default 150 ms) so bursts don't produce 30 identical frames, and if the plan exceeds `max_frames`, drop lowest-priority reasons first (`baseline` before `motion_peak` before `scene_cut`). Priority ordering is what keeps a hard cap from silently deleting the one frame where the action happens.

5. **Quality filter + near-dup collapse** (`quality.py`). For each planned frame:
   - `blur_score` = variance of the Laplacian (OpenCV `cv2.Laplacian(gray, CV_64F).var()`); low variance = out-of-focus / motion-blurred garbage.
   - `exposure_score` = 1 − fraction of pixels clipped at 0 or 255 (drops all-black glasses-in-pocket frames and blown-out sky).
   - `quality` = normalized `blur_score` (min-max against per-video distribution) × `exposure_score`. Frames below `Config.frame_min_quality()` (default 0.15) are **dropped before write** (counted in `n_frames_dropped_quality`) — *unless* dropping would leave a shot with zero frames, in which case the least-bad frame is kept and flagged. **We never let quality-filtering silently erase an entire shot.**
   - `phash` (dHash) collapses near-duplicates within a shot: if a candidate's Hamming distance to an already-kept frame is ≤ `Config.frame_phash_max_dist()` (default 6), skip it (`n_frames_dropped_dup`). This is what removes 900 frames of the same wall.

6. **Keyframe selection per shot** (`pick_shot_keyframe`). Among the kept frames of a shot, mark one `is_keyframe=1`: `argmax(quality × temporal_centrality)` (a sharp frame near the shot's middle is the best single representative). The keyframe is what a *cheap* pass (or a resource-constrained local VLM) narrates when we can't afford every frame; the full frame set is what the detector/tracker facet runs on.

7. **Write + persist**. Write kept-frame JPEGs (clamped to `frame_max_edge_px`, q≈85) into `FRAMES_DIR/<capture_id>/`, optionally assemble a `_preview_contact_sheet.jpg` (N×M montage of keyframes — one cheap image that gives a VLM a whole-video gestalt for the "what's going on overall?" question). `save_manifest` writes `video_shots` + `video_frames` rows and appends `frames.jsonl`. Update the parent `captures` row `meta` with `{n_shots, n_frames_kept, sampling_profile}` so the ingest manifest reflects that frames exist.

8. **Return** the `FramesManifest`. The video worker then: (a) for each shot, feeds its frames to the detection/tracking facet; (b) feeds keyframes / contact sheet to the VLM narration facet **with counts and track IDs coming from the detector, never from the VLM**; (c) attaches every claim to `ts_ms`/`shot_id`/`frame_id` provenance.

### 6. Decode backends & the ffmpeg reality

Two backends, selected at runtime; **the base install ships neither heavy binary as a hard requirement**:

- **ffmpeg CLI (preferred when present).** `ffprobe` for metadata; frame decode via an `ffmpeg -i in.mp4 -vf fps=<target>,scale=... -f image2pipe -vcodec mjpeg -` pipe read with `subprocess`. ffmpeg handles rotation metadata, odd codecs (HEVC from phones, the Meta relay's stream), and variable frame rate correctly — cv2 often mishandles VFR timestamps. **Verified: ffmpeg is absent on this host but present in the Docker image**, so the ffmpeg path is the container/GPU-service path.
- **OpenCV `VideoCapture` (fallback, pure-pip).** `opencv-python-headless` decodes common H.264/MP4 without a system ffmpeg binary (bundled). Used when `ffmpeg` is not on `PATH`. Limitations recorded honestly: less reliable VFR timestamp handling and no HEVC on some builds → `ts_ms` derived as `frame_no / src_fps * 1000` with a `degraded` note when the container reports VFR.

Selection: `Config.frame_decoder()` = `auto` (default: ffmpeg if `shutil.which("ffmpeg")` else opencv), or forced `ffmpeg`/`opencv`. If **neither** works (no ffmpeg, no cv2) → `extract_frames` returns `degraded=True, degraded_reason="no_decoder"`, zero frames, and logs a single clear "install ffmpeg or the [video] extra" message — matching the ingest facet's 415/422 "install ffmpeg" posture. Downstream then falls back to the still-image `analyze_image` path on the video's poster frame (if the container even exposes one), which is explicitly the *worse* answer — surfaced as low confidence.

New dependencies (extras group, so voice-only installs stay lean):

```toml
[project.optional-dependencies]
video = [
    "opencv-python-headless>=4.9",   # decode fallback + quality/motion/phash math
    "scenedetect[opencv]>=0.6.4",    # PySceneDetect content/adaptive shot detection
]
```

Ultralytics/YOLO, MediaPipe, PaddleOCR are **not** added here — they belong to the detection/pose/OCR facets that consume this manifest. Frame-sampling's only heavy dep is OpenCV.

### 7. Sampling profiles & sane defaults (the cost knob)

The whole point of adaptive sampling is a **cost dial**: frames are cheap to extract but expensive to *analyze* (each frame that reaches a cloud VLM is a billed image; each frame through local YOLO is GPU/CPU time). Three named profiles set the tradeoff:

| profile | baseline_fps | motion_fps | analysis_fps | min_gap_ms | max_frames | use |
|---|---|---|---|---|---|---|
| `sparse` | 0.5 | 2 | 2 | 400 | 60 | long ambient clips, "gist" questions, cloud-VLM budget |
| `balanced` (default) | 1 | 4 | 4 | 150 | 200 | the default for "what are those two people doing?" |
| `dense` | 2 | 8 | 8 | 80 | 600 | short clips where fine action matters (hand gestures, reading a screen) |

Configured via `app/config.py` static getters (env-driven, matching the existing style):

```python
Config.frame_decoder()            # JARVIS_FRAME_DECODER            'auto'|'ffmpeg'|'opencv'  (auto)
Config.frame_profile()            # JARVIS_FRAME_PROFILE            'balanced'
Config.frame_baseline_fps()       # JARVIS_FRAME_BASELINE_FPS       1.0
Config.frame_motion_fps()         # JARVIS_FRAME_MOTION_FPS         4.0
Config.frame_analysis_fps()       # JARVIS_FRAME_ANALYSIS_FPS       4.0   (rate we decode/look at)
Config.frame_motion_threshold()   # JARVIS_FRAME_MOTION_THRESHOLD   0.08  (mean abs frame-diff 0..1)
Config.frame_scene_threshold()    # JARVIS_FRAME_SCENE_THRESHOLD    27.0  (PySceneDetect content)
Config.frame_scene_mode()         # JARVIS_FRAME_SCENE_MODE         'content'|'adaptive'  (content)
Config.frame_min_gap_ms()         # JARVIS_FRAME_MIN_GAP_MS         150
Config.frame_max_total()          # JARVIS_FRAME_MAX_TOTAL          200
Config.frame_min_quality()        # JARVIS_FRAME_MIN_QUALITY        0.15  (0..1)
Config.frame_phash_max_dist()     # JARVIS_FRAME_PHASH_MAX_DIST     6     (Hamming, near-dup)
Config.frame_max_edge_px()        # JARVIS_FRAME_MAX_EDGE_PX        1280
Config.frame_jpeg_quality()       # JARVIS_FRAME_JPEG_QUALITY       85
```

**Cost intuition (be blunt):** a 2-minute wearable clip at 30 fps is 3,600 frames. Naive "1 fps" gives 120 frames — but blindly uniform, so it misses fast action and wastes frames on static stretches. `balanced` here typically emits **40–90 kept frames**: a baseline floor of ~120 candidates, *reduced* by phash/quality collapse in static stretches, *raised* by motion density during action, capped at 200. Extraction itself (decode + motion + quality) is **CPU-cheap** — dominated by decode, ~real-time-to-a-few-x on a laptop for 720p. The expensive stage is downstream analysis, which is exactly why we hand it 40–90 curated frames instead of 3,600 raw ones or 4 random ones. Bumping `analysis_fps`/`motion_fps` linearly increases both decode time and (much more importantly) the downstream detection/VLM bill; `max_frames` is the hard ceiling that protects the budget.

### 8. What stays unreliable (honesty mandate)

- **Sampling can still miss a sub-frame event.** Between two kept frames 150 ms apart, a fast event (a coin flip, a single blink) can fall in the gap. Motion-triggered density *reduces* this but does not eliminate it; `dense` narrows the window, never closes it. We do **not** claim to have seen everything — the manifest exposes exact `ts_ms` gaps so downstream can say "unobserved between 4.10 s and 4.31 s."
- **Quality scoring is heuristic.** Variance-of-Laplacian flags blur well but can misjudge intentionally soft/low-contrast scenes; the "never empty a shot" guard means an all-blurry shot still yields one (low-`quality`) frame, and that frame's low score must propagate to downstream confidence — a description built on a blurry keyframe is a low-confidence description.
- **phash near-dup collapse is content-blind.** Two genuinely different moments that happen to be visually similar (same framing, tiny change) can collapse. `frame_phash_max_dist` is tunable; the default favors fewer frames. This is a recall/cost tradeoff, stated, not hidden.
- **OpenCV-fallback timestamps drift on VFR video.** Phone/glasses footage is often variable-frame-rate; without ffmpeg, `ts_ms` is derived from a nominal fps and can be off by tens of ms over a long clip. The manifest sets `degraded=True` so downstream timestamp claims carry a caveat.
- **This facet reads nothing but pixels.** It cannot identify people (no enrollment), read intent, or lip-read. It produces *when* and *which frames*; *what* and *who* are the detection/VLM facets' job — and per the core principle, counts and IDs come from the detector, never from a VLM narrating these frames.

### 9. Build order (checklist)

1. Add `FRAMES_DIR`, `FRAMES_MANIFEST_JSONL` to `app/config.py` + `_ensure_dirs()`; add the `frame_*` static getters.
2. Add the `video`extras group (`opencv-python-headless`, `scenedetect[opencv]`) to `pyproject.toml`.
3. Add `video_shots` + `video_frames` tables/indexes to `sqlite_store.ensure_schema()`; write `store.save_manifest/load_manifest/purge_frames`.
4. Implement `probe.py` (ffprobe→cv2 fallback) and `decode.py` (ffmpeg-pipe + cv2 backends behind `iter_decoded_frames`).
5. Implement `quality.py` (blur/exposure/quality + dHash) and `shots.py` (PySceneDetect content/adaptive with single-shot fallback).
6. Implement `sampling.py` (`plan_samples`: baseline ∪ scene-cut ∪ motion-peak, min-gap, priority-capped) and `keyframe.py` (per-shot pick + JPEG writer + contact sheet).
7. Wire `frames.extract_frames` end-to-end; make it idempotent (`purge_frames` first) and degrade-safe.
8. Tests (headless, checked-in tiny `.mp4`/`.mkv` fixture): probe metadata; single-shot fallback on a 1-shot clip; content-detector splits a 2-shot clip; motion density raises frame count in a moving segment vs a static one; a black/blurred frame is dropped by quality; two identical frames collapse by phash; `max_frames` cap keeps scene-cut frames over baseline; `degraded=True` path when decoder is forced to a missing backend; manifest round-trips through SQLite + JSONL.

**Prerequisite/interface note for the orchestrator:** `extract_frames` is synchronous and CPU-bound; it must run on the **same bounded background worker** the ingest facet uses for STT (never on the event loop), and it should run *before* audio STT or in parallel on a separate thread — the two share no state. The parent `captures.status` moves `processing → indexed` only after both the frames manifest and the audio transcript exist.


## G2. Deterministic perception — detection, tracking, pose, OCR

## Deterministic Perception Layer

**Owner facet:** `deterministic-perception`. **Job:** produce *ground-truth evidence* about a video — exact object counts, stable per-person track IDs, trajectories, pose-derived action cues, and on-frame text — using specialized deterministic models. This is the layer that fixes the two things a VLM is worst at: **counting** ("how many people?") and **tracking a specific person over time** ("what are *those two* doing?"). The VLM narrates *over* this evidence; it never originates counts or IDs.

**Non-negotiable contract:** every count, track ID, and detector confidence emitted here is authoritative. The VLM (its facet) receives this JSON as structured context and is instructed to quote counts/IDs verbatim. If the VLM's prose disagrees with the detector's `scene.counts`, the detector wins and the answer is flagged low-confidence.

### 0. Where this sits in the repo

New package `app/vision/video/` (video is still-image-only today; `app/vision/analyzer.py`, `ocr.py`, `capture.py` are untouched and reused where noted).

```
app/vision/video/
  __init__.py
  pipeline.py        # orchestrator: blob -> PerceptionResult
  frames.py          # ffmpeg/OpenCV/PySceneDetect sampling
  detect.py          # Ultralytics YOLO -> per-frame detections
  track.py           # ByteTrack/BoT-SORT -> stable track IDs + trajectories
  pose.py            # MediaPipe/RTMPose -> keypoints -> action cues
  frame_ocr.py       # PaddleOCR (primary) / tesseract (fallback, reuses app/vision/ocr.py)
  schema.py          # dataclasses below + JSON (de)serialization
  models.py          # lazy model loaders (mirrors stt.py::_get_model lazy-singleton)
```

Reuses existing infra:
- `app/vision/ocr.py::extract_text` — tesseract fallback path for frame OCR (already wired for tesseract availability checks).
- Config getters in `app/config.py` (`Config` static-method style, `JARVIS_VIDEO_*` env vars added alongside `JARVIS_VISION_*`).
- Blob source: `~/.jarvis/captures/blobs/<capture_id>` (from the wearables ingest plan; `CAPTURES_DIR` per that plan's Phase 0).
- Artifact/cache dir: `VIDEO_CACHE_DIR = JARVIS_HOME / "cache" / "video"` added to `config.py` and `_ensure_dirs()`, mirroring `VISION_CACHE_DIR`.
- STT of the audio track is **out of scope for this facet** — it goes to `app/audio/stt.py::transcribe_bytes` (16 kHz mono s16 PCM) exactly as the ingest plan specifies. This layer only demuxes/hands off; it does not transcribe.

Heavy models (YOLO/RTMPose on GPU) belong in the **Docker GPU service plane** (`docker-compose.gpu.yml`), which already runs `vllm`, `whisper`, and `text-embeddings-inference` on `:9000`-style REST ports. Add an optional `perception` service there (below). Local CPU is the default, honest-about-being-slow fallback.

### 1. Frame sampling — `frames.py`

Do not run detection on every frame (30 fps × minutes = wasteful and redundant). Two-tier sampling:

1. **Scene cuts** via PySceneDetect `ContentDetector` (or `AdaptiveDetector` for handheld/wearable footage, which is jittery) → scene boundaries.
2. **Uniform sampling within scenes** at a target FPS (default 2 fps), so motion inside a scene is still captured. ffmpeg does the decode; OpenCV `VideoCapture` reads the sampled frames.

```python
@dataclass(frozen=True)
class SampledFrame:
    frame_index: int          # index into the sampled set (0..N-1)
    src_frame: int            # original decoded frame number
    ts: float                 # seconds from video start
    scene_id: int             # PySceneDetect scene this frame belongs to
    path: Path                # extracted JPEG under VIDEO_CACHE_DIR/<capture_id>/frames/
    width: int
    height: int

def detect_scenes(video_path: Path) -> list[tuple[float, float]]:
    """(start_ts, end_ts) per scene via PySceneDetect ContentDetector."""

def sample_frames(
    video_path: Path,
    capture_id: str,
    target_fps: float = 2.0,
    max_frames: int = 600,          # hard ceiling; long videos degrade to coarser fps
    scene_aware: bool = True,
) -> list[SampledFrame]:
    """ffmpeg decode + PySceneDetect scenes + uniform in-scene sampling."""
```

`max_frames` is a hard cost ceiling. If `duration * target_fps > max_frames`, back off `target_fps` and record `sampling.degraded = True` in provenance — an honesty signal that fewer frames were seen.

### 2. Object detection — `detect.py` (Ultralytics YOLO)

Per-frame boxes + class + confidence. **This is where counts come from.**

- **Model:** Ultralytics `yolo11m.pt` default (validate exact weight at build time; `yolo11n` for CPU-only, `yolo11x`/RT-DETR when GPU is present). Configurable via `JARVIS_VIDEO_DETECTOR_MODEL`.
- **Classes:** COCO 80 by default. "people" = class `person`. Be blunt: COCO has no "person handing an object to another person" class — that's the pose/action layer's job, not detection's.
- **Confidence threshold:** default `conf=0.35`, `iou=0.5` (NMS). Below 0.35 → discarded (too noisy to count on). Tunable via `JARVIS_VIDEO_DET_CONF`.

```python
@dataclass(frozen=True)
class Detection:
    cls: str                  # e.g. "person", "cup", "cell phone"
    cls_id: int               # COCO class id
    conf: float               # detector confidence 0..1
    bbox: tuple[float, float, float, float]   # xyxy, pixel coords

@dataclass(frozen=True)
class FrameDetections:
    frame_index: int
    ts: float
    scene_id: int
    detections: list[Detection]

def detect_frames(
    frames: list[SampledFrame],
    conf: float = 0.35,
    iou: float = 0.5,
    classes: list[int] | None = None,   # None = all COCO
    device: str = "cpu",                # "cpu" | "cuda" | "http://perception:9100"
) -> list[FrameDetections]:
    """Ultralytics YOLO inference per frame. device may be a remote REST URL."""
```

**Counting rule (authoritative):** per-scene object counts are the **max simultaneous count of a class within any single frame of that scene**, NOT the sum across frames (summing double-counts the same object seen repeatedly) and NOT the number of tracks (occlusion splits/merges tracks). Both a frame-max and a track-derived count are reported so the answer layer can hedge when they disagree.

### 3. Multi-object tracking — `track.py` (ByteTrack / BoT-SORT)

Assigns **stable track IDs** across frames so "those two people" become `track 3` and `track 7` with trajectories. **This is where "tracking a specific person" comes from.**

- **Tracker:** Ultralytics-bundled **ByteTrack** default (fast, robust to low-conf boxes); **BoT-SORT** when re-ID across occlusion matters (has appearance embedding). Config `JARVIS_VIDEO_TRACKER` in `{"bytetrack","botsort"}`.
- Run tracking on the *sampled* stream via `model.track(..., persist=True)` so IDs carry across our sampled frames. Tracking quality drops with our 2-fps sampling vs full-rate — recorded as a limit.

```python
@dataclass
class TrackPoint:
    frame_index: int
    ts: float
    bbox: tuple[float, float, float, float]
    conf: float

@dataclass
class Track:
    track_id: int
    cls: str
    points: list[TrackPoint]        # trajectory, time-ordered
    first_ts: float
    last_ts: float
    frames_seen: int
    mean_conf: float
    dominant_action: str | None = None   # filled by pose layer
    action_conf: float = 0.0

def track_objects(
    frames: list[SampledFrame],
    tracker: str = "bytetrack",
    conf: float = 0.35,
    classes: list[int] | None = None,
    device: str = "cpu",
) -> tuple[list[FrameDetections], list[Track]]:
    """Detect + associate IDs in one pass (YOLO.track). Returns per-frame
    detections (now carrying track_id) and per-track summaries."""
```

`Detection` gains an optional `track_id: int | None`. Track IDs are integers stable **within one video only** — they are NOT person identities and carry no cross-video meaning. Say so in every summary.

### 4. Pose estimation → action cues — `pose.py` (MediaPipe / RTMPose)

Per-person keypoints, reduced to a small, **honest, closed vocabulary** of coarse action cues. This is heuristic, not a trained action classifier.

- **Model:** **MediaPipe Pose** default (CPU-friendly, single-person-per-crop; we run it on each `person` track's bbox crop). **RTMPose** (via mmpose) or ViTPose when GPU is available and multi-person throughput matters.
- **Cues (closed set):** `{"sitting","standing","walking","reaching","holding","handing","raising_hand","lying_down","unknown"}`. Derived from keypoint geometry + short-term motion (e.g. `reaching` = wrist extended far from torso; `handing` = two tracked persons' wrists converge on a shared region across consecutive frames; `walking` = ankle horizontal displacement across frames above a threshold).

```python
@dataclass(frozen=True)
class PoseCue:
    frame_index: int
    ts: float
    track_id: int
    cue: str                  # one of the closed vocabulary
    cue_conf: float           # 0..1, geometric heuristic confidence
    keypoints_present: int    # how many of the 33 landmarks were confident

def estimate_pose_cues(
    frames: list[SampledFrame],
    tracks: list[Track],
    device: str = "cpu",
) -> list[PoseCue]:
    """Crop each person-track bbox, run pose, map keypoint geometry -> cue."""

def summarize_track_action(cues: list[PoseCue]) -> tuple[str, float]:
    """Majority/temporal vote -> (dominant_action, action_conf) for a track."""
```

**Be blunt about limits.** `handing` is a two-track geometric coincidence, not proof of a transaction; `holding` cannot distinguish a phone from a wallet without the detection class. Fine-grained actions ("typing", "signing a document", intent) are **out of scope** — that's VLM-narration territory, and even then it's a guess. Multi-person pose in a crowd degrades badly. Lipreading is explicitly **not attempted** here (capture the audio track for STT instead — matches the product's honesty mandate).

### 5. Frame OCR — `frame_ocr.py` (PaddleOCR primary, tesseract fallback)

On-frame text: signs, labels, screens, jerseys, license plates (as *text*, not identity).

- **Primary:** **PaddleOCR** (better on in-the-wild angled/low-res text than tesseract). Lazy-loaded; heavy dep, so guarded.
- **Fallback:** existing `app/vision/ocr.py::extract_text` (tesseract) when PaddleOCR unavailable — no new tesseract wiring needed.
- Run OCR only on **scene-representative frames** (one per scene, or on frames whose detections include text-bearing classes like `tv`, `laptop`, `book`, `stop sign`) to control cost.

```python
@dataclass(frozen=True)
class OcrSpan:
    frame_index: int
    ts: float
    text: str
    conf: float
    bbox: tuple[float, float, float, float] | None

def ocr_frames(
    frames: list[SampledFrame],
    only_scene_reps: bool = True,
    engine: str = "paddle",   # "paddle" | "tesseract"
) -> list[OcrSpan]:
```

### 6. Output schema — `schema.py` (the deliverable the VLM consumes)

One `PerceptionResult` per capture, serialized to JSON, cached at `VIDEO_CACHE_DIR/<capture_id>/perception.json`. Every fact carries **provenance (ts, frame, track_id, detector conf)** and a **confidence**, per the product's provenance mandate.

```python
@dataclass
class SceneSummary:
    scene_id: int
    start_ts: float
    end_ts: float
    counts: dict[str, int]          # class -> max simultaneous count in scene (AUTHORITATIVE)
    track_ids: list[int]            # tracks active in this scene
    ocr_text: list[str]             # deduped on-frame text in this scene

@dataclass
class PerceptionResult:
    capture_id: str
    source_path: str
    duration_s: float
    schema_version: str                     # "perception/1"
    sampling: dict                          # {target_fps, frames_sampled, degraded, scene_count}
    models: dict                            # {detector, tracker, pose, ocr, device} — provenance
    frames: list[FrameDetections]           # per-frame boxes+classes+conf+track_id
    tracks: list[Track]                     # per-track id, class, first/last ts, path, dominant action
    scenes: list[SceneSummary]              # per-scene counts (authoritative) + track ids + ocr
    global_counts: dict[str, int]           # max-simultaneous per class across whole video
    warnings: list[str]                     # honesty flags: "sampling_degraded", "crowd_pose_unreliable", ...

def to_json(r: PerceptionResult) -> str: ...
def from_json(s: str) -> PerceptionResult: ...
```

**`global_counts` and `scenes[].counts` are the numbers any downstream answer must cite.** The VLM facet is handed `scenes`, `tracks` (with `dominant_action`), and `global_counts` as structured evidence and told: counts and IDs are fixed inputs, describe/reason only.

### 7. Orchestrator — `pipeline.py`

```python
def analyze_video(
    capture_id: str,
    video_path: Path | None = None,     # defaults to CAPTURES_DIR/blobs/<capture_id>
    *,
    force: bool = False,                # ignore cached perception.json
    device: str | None = None,          # None -> Config.video_device()
) -> PerceptionResult:
    """
    1. resolve blob from captures manifest (SQLite ~/.jarvis/jarvis.db)
    2. sample_frames -> detect+track (one YOLO.track pass) -> pose cues -> ocr
    3. build SceneSummary + global_counts (frame-max rule)
    4. write VIDEO_CACHE_DIR/<capture_id>/perception.json
    5. log_audit_event("video_perception", action="analyze",
                       detail=f"{capture_id}", metadata={...counts, models...})
    """
```

Caching mirrors `analyzer.py::_cache_key`: key on `sha256(blob) + pipeline config`; if `perception.json` exists and config matches, return it. Long videos run async under the existing background-task machinery (the ingest plan's 202/poll queue); `analyze_video` is safe to call from a worker.

### 8. Config additions — `app/config.py` (static-getter style)

```
JARVIS_VIDEO_ENABLED           (default false)
JARVIS_VIDEO_DEVICE            "cpu" | "cuda" | REST URL (default "cpu")
JARVIS_VIDEO_DETECTOR_MODEL    (default "yolo11m.pt")
JARVIS_VIDEO_DET_CONF          (default 0.35)
JARVIS_VIDEO_TRACKER           "bytetrack" | "botsort" (default "bytetrack")
JARVIS_VIDEO_TARGET_FPS        (default 2.0)
JARVIS_VIDEO_MAX_FRAMES        (default 600)
JARVIS_VIDEO_POSE_MODEL        "mediapipe" | "rtmpose" (default "mediapipe")
JARVIS_VIDEO_OCR_ENGINE        "paddle" | "tesseract" (default "paddle")
JARVIS_VIDEO_PERCEPTION_URL    optional remote perception service base URL
```
Plus `VIDEO_CACHE_DIR = JARVIS_HOME / "cache" / "video"` added to the module constants and `_ensure_dirs()`.

### 9. Local vs GPU

| Stage | Local CPU (default, honest-slow) | GPU service plane (`docker-compose.gpu.yml`) |
|---|---|---|
| Detection | `yolo11n/s.pt`, seconds/frame | `yolo11x`/RT-DETR on CUDA, real-time |
| Tracking | ByteTrack (CPU-cheap) | ByteTrack/BoT-SORT (BoT-SORT re-ID wants GPU) |
| Pose | MediaPipe (CPU-OK, per-crop) | RTMPose/ViTPose multi-person on GPU |
| OCR | tesseract fallback | PaddleOCR GPU |

Add an optional `perception` service to `docker-compose.gpu.yml` (peer of `whisper`/`vllm`) exposing a REST endpoint on e.g. `:9100`; set `JARVIS_VIDEO_DEVICE=http://<host>:9100` to offload. `models.py` loaders check for the URL first, else load locally. This mirrors how STT already offloads to the `whisper` container via a URL. GPU is a Linux/NVIDIA host; on the Mac the local CPU path is the reality and long videos will be slow — state this up front, do not promise real-time.

### 10. Confidence thresholds & honest defaults

- Detection `conf ≥ 0.35` to count; `≥ 0.5` to name a specific object confidently in prose.
- A track needs `frames_seen ≥ 3` before it's reported as a real entity (drops one-frame flickers).
- Pose cue needs `keypoints_present ≥ 12` (of 33) and `cue_conf ≥ 0.4`, else `"unknown"`.
- `sampling.degraded`, crowd density (>8 persons in frame → `"crowd_pose_unreliable"`), and any `mean_conf < 0.5` track propagate into `warnings[]`.

### 11. What stays unreliable (state in every answer)

- **Identity:** track IDs are per-video integers, never named identities. No face recognition / no cross-video re-ID without an explicit enrollment step (out of scope).
- **Fine-grained/intent actions:** the pose layer gives coarse geometric cues only; "handing", "holding", intent are guesses.
- **Poor footage:** low light, motion blur, heavy occlusion, crowds → counts and tracks degrade; this is surfaced, not hidden.
- **Lipreading:** not attempted — capture audio for STT.
- **Not forensic/court-grade.** Everything is probabilistic evidence with provenance, not proof.

### 12. Testability (headless, no GPU)

- Check in a tiny 3–5 s clip fixture under `tests/fixtures/`.
- Unit-test `frames.sample_frames` (frame count, ts monotonic), the **frame-max counting rule** (synthetic `FrameDetections` → expected `counts`), the pose cue mapping (synthetic keypoints → expected cue), and `to_json`/`from_json` round-trip.
- Mock `models.py` loaders so detection/track/pose tests don't require YOLO weights in CI (CI already pins Python 3.11 for tflite/openwakeword; MediaPipe/Ultralytics wheels should be validated against that pin at build time).

---

**Files to create:** `app/vision/video/{__init__,pipeline,frames,detect,track,pose,frame_ocr,schema,models}.py`.
**Files to edit:** `app/config.py` (add `JARVIS_VIDEO_*` getters + `VIDEO_CACHE_DIR` + `_ensure_dirs()`); `docker-compose.gpu.yml` (add optional `perception` service).
**Files reused unchanged:** `app/vision/ocr.py` (tesseract fallback), `app/audio/stt.py` (audio track, other facet), `app/memory/sqlite_store.py` (captures manifest lookup), `app/privacy/audit.py::log_audit_event`.


## G3. VLM grounding & the zoom/verify loop

## VLM Grounding + Agentic Zoom/Verify Loop

Design owner: `vlm-grounding`. This facet is the **last mile**: it takes the structured evidence other facets produce (per-frame tracks, counts, poses, OCR, scene/shot boundaries) and turns it into (a) per-shot grounded narration and (b) answers to specific questions like *"what are those two people doing?"* — with the VLM **narrating over detector facts, never inventing counts or IDs**, and every answer carrying a confidence score + provenance (timestamp, track id, detector confidence).

It reuses the exact request pattern in `app/vision/analyzer.py::_analyze_anthropic` (base64 image block + text block → `anthropic.messages.create`) and the existing config getters (`Config.anthropic_api_key()`, `Config.anthropic_model_strong()`, `Config.anthropic_model_fast()`, `Config.vision_enabled()`, `Config.vision_provider()`).

### Ground-truth inputs this facet consumes (produced by sibling facets)

I do **not** re-detect. I depend on these being persisted per `video_id` (the `captures.id` of a `type='video'` row) by the frame-analysis facet. Assumed schema (new table, added to `sqlite_store.ensure_schema()`; if the analysis facet already defines it, I consume it as-is):

```sql
-- per-frame detections + tracks (written by the detection/tracking facet)
CREATE TABLE IF NOT EXISTS video_tracks (
    video_id   TEXT NOT NULL,        -- captures.id
    frame_idx  INTEGER NOT NULL,     -- decoded-frame index
    ts         REAL NOT NULL,        -- seconds into the video
    track_id   INTEGER NOT NULL,     -- stable ID from ByteTrack/BoT-SORT
    cls        TEXT NOT NULL,        -- COCO/YOLO class, e.g. "person"
    conf       REAL NOT NULL,        -- detector confidence 0..1
    x1 REAL, y1 REAL, x2 REAL, y2 REAL,  -- bbox in pixels
    pose_json  TEXT,                 -- optional: keypoints (MediaPipe/RTMPose) for this track@frame
    PRIMARY KEY (video_id, frame_idx, track_id)
);
CREATE INDEX IF NOT EXISTS idx_vtracks_video_ts ON video_tracks(video_id, ts);
CREATE INDEX IF NOT EXISTS idx_vtracks_track ON video_tracks(video_id, track_id);

-- shot/scene boundaries (PySceneDetect content/adaptive)
CREATE TABLE IF NOT EXISTS video_shots (
    video_id  TEXT NOT NULL,
    shot_idx  INTEGER NOT NULL,
    ts_start  REAL NOT NULL,
    ts_end    REAL NOT NULL,
    keyframe_path TEXT,              -- representative full frame on disk
    PRIMARY KEY (video_id, shot_idx)
);

-- OCR text per frame (tesseract/PaddleOCR)
CREATE TABLE IF NOT EXISTS video_ocr (
    video_id TEXT NOT NULL, frame_idx INTEGER, ts REAL,
    text TEXT, x1 REAL, y1 REAL, x2 REAL, y2 REAL, conf REAL
);
```

Frames themselves live on disk (written by the extraction facet), sharded like captures:
```
~/.jarvis/captures/frames/<video_id>/f000123.jpg     # decoded frames referenced by frame_idx
~/.jarvis/captures/crops/<video_id>/...              # crops this facet produces (cached)
```

Audio track transcript comes from the existing STT path (`transcribe_bytes` on the demuxed audio, per the ingest facet) — retrieved as the `captures.transcript` of the video row, with word/segment timestamps if available.

### New files (this facet)

```
app/vision/video/
  __init__.py
  evidence.py        # load + aggregate detector/pose/OCR/shot facts from SQLite into typed structs
  narrate.py         # per-shot grounded narration (VLM narrates over evidence)
  qa.py              # answer_video_question(): question -> pick tracks -> crop -> re-query -> cross-check
  crops.py           # ffmpeg/OpenCV crop + upscale of bbox regions from stored frames
  vlm.py             # thin wrapper over analyzer._analyze_anthropic pattern: multi-image + evidence prompt
  schemas.py         # dataclasses: TrackSummary, ShotNarration, GroundedAnswer, EvidenceItem
```

`app/vision/analyzer.py` is **extended, not replaced**: `vlm.py` factors its base64+message pattern into a reusable `vlm_query(images: list[Path], prompt: str, *, model: str, max_tokens: int) -> str` so both still-image Q&A and video grounding share one code path (and the same OCR fallback when no API key).

---

### 1. Evidence aggregation (`evidence.py`)

Detector facts are the **source of truth for counts and IDs**. Before any VLM call, aggregate raw per-frame rows into stable, per-track and per-shot summaries.

```python
@dataclass
class TrackSummary:
    track_id: int
    cls: str
    first_ts: float
    last_ts: float
    n_frames: int
    mean_conf: float                 # mean detector confidence over the track
    peak_conf: float
    bbox_at: dict[float, tuple]      # ts -> (x1,y1,x2,y2), sampled
    motion_px_per_s: float           # centroid speed (proxy for "moving" vs "still")
    has_pose: bool
    pose_action_hint: str | None     # coarse rule over keypoints: "sitting"|"standing"|"walking"|"arms_raised"|None

@dataclass
class ShotEvidence:
    shot_idx: int
    ts_start: float; ts_end: float
    keyframe_path: Path
    counts: dict[str, int]           # class -> DISTINCT track count present in this shot (authoritative)
    tracks: list[TrackSummary]       # tracks overlapping this shot
    ocr_lines: list[str]             # deduped OCR text in-shot
    audio_excerpt: str | None        # transcript slice for [ts_start, ts_end]

def load_track_summaries(video_id: str) -> list[TrackSummary]: ...
def load_shot_evidence(video_id: str) -> list[ShotEvidence]: ...
def count_by_class(video_id: str, ts_start: float, ts_end: float) -> dict[str, int]:
    """DISTINCT track_id per class in the window — this is the number the VLM is TOLD to use."""
```

Key rules enforced here (blunt, because they are where grounding actually lives):
- **Counts = `COUNT(DISTINCT track_id)` per class within a timespan**, from `video_tracks`. This number is computed in Python and handed to the VLM as a fact. The VLM is never asked "how many people are there" — only "describe what these N people are doing."
- **`pose_action_hint`** is a *coarse deterministic* label from keypoint geometry only (e.g. hip-vs-knee vertical for sit/stand, ankle displacement for walking). It is a hint fed to the VLM, not a claim. Absent pose → `None` and we say so.
- `motion_px_per_s` normalizes by bbox diagonal so "moving" is scale-invariant. Used to sanity-check VLM verbs like "running" vs "standing."

---

### 2. The VLM wrapper (`vlm.py`) — reuse the analyzer pattern

Direct generalization of `analyzer._analyze_anthropic` to N images + a system-style grounding preamble. Same media-type map, same `getattr(response.content[0], "text", "")` extraction, same silent OCR/None fallback when `anthropic` is missing or no key.

```python
def vlm_query(images: list[Path], prompt: str, *,
              model: str | None = None, max_tokens: int = 1024) -> str | None:
    """Send up to N images + a text prompt to the Anthropic vision API.
    Mirrors analyzer._analyze_anthropic: base64 image blocks then the text block.
    Returns text, or None if unavailable (caller decides fallback)."""
```

Implementation notes:
- `content = [image_block(p) for p in images] + [{"type":"text","text": prompt}]`, `messages=[{"role":"user","content":content}]` — identical shape to the existing call.
- Model selection: **narration uses `anthropic_model_fast()`** (cheap, many shots); **the zoom/verify re-query and final answer use `anthropic_model_strong()`** (the hard, high-value call). Both getters already exist in `app/config.py`.
- Cap at **≤ 6 images per call** (a few sampled frames + crops). More frames ≠ better; the whole point of this facet is that we don't fling 100 frames at the VLM and hope.
- Caching reuses `analyzer._cache_key` style: key = `sha256(sorted image bytes) + sha256(prompt)` → `VISION_CACHE_DIR/video/`. Deterministic re-runs are free.
- If `vlm_query` returns `None` (no provider), narration/QA degrade to an **evidence-only** answer built purely from detector/pose/OCR facts (see §4 fallback) — never a hard failure.

---

### 3. Per-shot grounded narration (`narrate.py`)

For each shot, produce one grounded sentence-or-two using the shot keyframe + the structured facts. This runs once per video (batch) and its output is what gets embedded into FAISS / written to the note, so "what happened in this video" is answerable without re-invoking the VLM.

```python
@dataclass
class ShotNarration:
    shot_idx: int
    ts_start: float; ts_end: float
    text: str
    counts: dict[str, int]           # copied from evidence, carried as provenance
    track_ids: list[int]
    confidence: float                # see §5 scoring
    grounded: bool                   # False if produced by evidence-only fallback

def narrate_shot(video_id: str, shot: ShotEvidence) -> ShotNarration: ...
def narrate_video(video_id: str) -> list[ShotNarration]: ...   # loops shots, persists to video_narration table
```

**The grounding prompt (the load-bearing part).** The evidence is serialized as compact facts and the VLM is explicitly ordered to defer to them:

```
You are describing ONE shot of a video. You are given the keyframe image AND
verified detector facts. RULES:
- The counts below are authoritative (from an object tracker). DO NOT recount,
  DO NOT infer additional or fewer people/objects than listed. If the image
  seems to show a different number, TRUST THE FACTS and say the view is partial.
- Refer to people by their track id (e.g. "person #3"), not by re-identifying them.
- Describe only actions you can see or that the pose/motion hints support.
- If evidence is thin (low confidence, no pose), hedge explicitly.
- Do not name or identify individuals. Do not read intent or emotion as fact.

FACTS for shot [12.4s–15.9s]:
  people: 2  (track #3 conf 0.91 motion 210px/s pose_hint=walking;
              track #7 conf 0.88 motion 12px/s  pose_hint=standing)
  other objects: handbag x1 (track #12 conf 0.62)
  on-screen text (OCR): "GATE 22"
  audio (this shot): "...boarding now, gate twenty-two..."

Write 1–2 sentences describing what is happening in this shot, grounded ONLY in the above.
```

Output example: *"Two people are near a gate: person #3 is walking (carrying a handbag) while person #7 stands still; signage reads 'GATE 22' and the audio mentions boarding."* Counts and IDs came from the tracker; the VLM only supplied the verbs and the glue.

Persisted to a `video_narration` table (`video_id, shot_idx, ts_start, ts_end, text, counts_json, track_ids_json, confidence, grounded`) and mirror-embedded into FAISS via the existing `embed_text` + `faiss_index.add` pair, tagged `[video <video_id> shot <n>]`, so the assistant's normal semantic search surfaces it.

---

### 4. Question-answering with the agentic zoom/verify loop (`qa.py`)

This is the endpoint the product cares about. Contract:

```python
def answer_video_question(video_id: str, question: str) -> dict:
    """
    Returns:
    {
      "answer": str,
      "confidence": float,          # 0..1, calibrated per §5
      "evidence": [                 # provenance for every claim
        {
          "kind": "track"|"pose"|"ocr"|"audio"|"count"|"frame",
          "ts": 13.2,               # seconds into video
          "track_id": 3,            # when applicable
          "detector_conf": 0.91,    # when applicable
          "frame_path": ".../crops/<video_id>/t13200_track3.jpg",
          "note": "person #3, pose_hint=walking, motion 210px/s"
        }, ...
      ],
      "verified": bool,             # did the VLM claim survive cross-check against detector facts?
      "grounded": bool,             # False => evidence-only fallback (no VLM)
      "limits": [ "identity not established; no enrollment", ... ]
    }
    """
```

Registered as a skill and exposed on the bridge as `POST /v1/capture/{video_id}/ask` `{ "question": "..." }` → the dict above (reuses `require_token` from the ingest facet).

**Step list (the loop):**

1. **Intent + target selection.** Parse the question to a lightweight intent: which class(es) (`person`, `dog`, "sign"→OCR), a **count constraint** ("those *two* people" → expect 2), and an optional time reference ("at the start"). This is a small deterministic parser plus, only if ambiguous, one cheap `anthropic_model_fast()` call that maps the question to `{classes, expected_count, time_hint}` — it does **not** answer the question, it only routes.

2. **Pick relevant tracks / timespan from evidence, not from the VLM.** Using `evidence.py`: find the timespan and the specific `track_id`s that best match the intent (e.g. the two longest-lived `person` tracks co-present in the densest window). If the question says "two" and the tracker found a different number **in every window**, that discrepancy is recorded now and surfaced in `limits` — we do not silently pick two.

3. **Crop + upscale (`crops.py`).** For each selected track, at 1–3 representative timestamps, crop the frame to the track's bbox (padded ~15%) and upscale so the subject fills the frame (OpenCV `resize`, or ffmpeg `crop=,scale=`). This is the "zoom" — the VLM re-sees the two people at effective higher resolution instead of as two blobs in a wide shot. Crops cached under `~/.jarvis/captures/crops/<video_id>/`.
   ```python
   def crop_track(video_id: str, track_id: int, ts: float, pad: float = 0.15,
                  target_long_edge: int = 768) -> Path: ...
   ```

4. **Re-query the VLM at higher resolution on the crops** via `vlm_query(crops + [context_keyframe], prompt, model=anthropic_model_strong())`. The prompt restates the authoritative facts and asks a **focused** question:
   ```
   These crops show person #3 (t=13.2s) and person #7 (t=13.4s), the TWO people
   the tracker found in this window (counts are authoritative — there are exactly two).
   Pose hints: #3=walking, #7=standing. On-screen: "GATE 22".
   Question: "what are those two people doing?"
   Answer describing EACH person by track id, using ONLY what the crops/facts support.
   If a crop is too blurry to tell, say so for that person. Do not guess identity/intent.
   ```

5. **Cross-check the VLM claim against detector/pose/motion facts (`verified`).** Parse the VLM's action verbs per track and test them against deterministic evidence:
   - claimed "running/walking" but `motion_px_per_s ≈ 0` → **contradiction** → downgrade verb to "standing/near-stationary", drop confidence, add to `limits`.
   - claimed a count that differs from `count_by_class` → **override with the detector count** in the final answer (detector wins, always).
   - claimed reading a sign whose text isn't in `video_ocr` → mark that clause **unverified** and hedge it.
   - pose hint present and agrees → **verified=true**, confidence up.
   Cross-check is rule-based and conservative: when VLM and detector disagree on a *fact*, the detector wins; when they disagree on a *description*, we hedge and lower confidence rather than assert.

6. **Assemble the grounded answer** with per-claim provenance (`evidence[]`: ts, track_id, detector_conf, crop `frame_path`) and the calibrated `confidence`. Attach `limits` (always includes the standing honesty caveats — see §6).

**Fallback (no VLM / `vlm_query` returns None):** produce an **evidence-only** answer directly from facts: `"2 people detected 12.4–15.9s; person #3 moving (~210px/s, pose=walking), person #7 stationary (pose=standing); on-screen text 'GATE 22'."` `grounded=False`, `verified` reflects internal consistency only, confidence capped low. The product still answers, honestly, without a VLM.

---

### 5. Confidence scoring (calibrated, not vibes)

`confidence ∈ [0,1]` is computed deterministically, then only *lowered* by cross-check disagreements — the VLM never sets its own confidence:

```
base        = min over involved tracks of clamp(detector_mean_conf, 0, 1)
support     = +0.15 if pose_hint agrees with the stated action, else 0
                (−0.25 if pose/motion CONTRADICTS the stated action)
ocr_support = +0.10 if an OCR/audio claim is corroborated by video_ocr / transcript
coverage    = ×(n_representative_frames_used / requested), penalizes single-frame guesses
count_match = ×0.6 if the tracker count disagrees with the question's expected count
             (e.g. asked about "two" but tracker consistently sees three)
blur_penalty= ×0.7 if crop sharpness (variance-of-Laplacian) below threshold
confidence  = clamp(base + support + ocr_support, 0, 1) * coverage * count_match * blur_penalty
```

Note the STT/`transcript_confidence` in `captures` is an **avg-logprob proxy (≤ 0), not a probability** — when audio corroboration is used, it's converted to a boolean "present/absent" support flag, never mixed into the 0–1 scale as if it were one. Detector confidence, by contrast, is a genuine 0–1 and anchors `base`.

`confidence` buckets for phrasing: `<0.35` → *"I'm not sure, but…"*; `0.35–0.7` → *"likely…"*; `>0.7` → stated plainly. The number is always returned in the dict regardless of phrasing.

---

### 6. Honest limits (must ride along in every `answer.limits`)

Non-negotiable caveats emitted as structured `limits[]` so callers/UI can show them, not bury them:

- **No identity without enrollment.** Track IDs are *within-video* only; "person #3" is not a named individual. We never claim who someone is, and cross-video re-ID is out of scope (a track id does not persist across videos).
- **Intent/emotion is inference, not observation.** We describe visible actions; "arguing," "happy," "stealing" are flagged low-confidence inferences, never facts.
- **Lipreading is a non-goal.** Speech content comes from the audio track (STT) only. If there's no audio, we do not attempt to read lips — that tech (AV-HuBERT / Auto-AVSR) is unreliable in the wild and we say "no audio; speech not recoverable."
- **Degrades on poor footage.** Motion blur, low light, small/occluded subjects, heavy compression → detector confidence drops → our confidence drops → we hedge or decline. The blur penalty and `coverage` factor make this show up in the number.
- **Not forensic/court-grade.** Counts are as good as the tracker (ByteTrack/BoT-SORT can ID-switch under occlusion; a switched ID can double-count or merge two people). We surface `mean_conf` and never present a count as certain when track fragmentation is high.
- **VLM can still confabulate the *description*.** Cross-check catches count/motion/OCR contradictions, but a plausible-but-wrong action verb on a blurry crop can survive. Hence `verified` is per-answer and confidence is capped when only the VLM (no pose/motion) supports a claim.

---

### 7. Build order (checklist)

1. Consume/define `video_tracks`, `video_shots`, `video_ocr`, `video_narration` in `sqlite_store.ensure_schema()`; add `crops/`, `frames/` under `CAPTURES_DIR`.
2. `vlm.py::vlm_query` — refactor `analyzer._analyze_anthropic` to multi-image + cache; keep still-image Q&A working through it.
3. `evidence.py` — `load_track_summaries`, `load_shot_evidence`, `count_by_class`, pose-hint + motion computation. Unit-test `count_by_class` = `COUNT(DISTINCT track_id)`.
4. `narrate.py` — per-shot grounding prompt + `narrate_video`, persist + FAISS-embed narrations.
5. `crops.py` — bbox crop/upscale + blur metric, cached.
6. `qa.py::answer_video_question` — the loop (intent → select → crop → re-query → cross-check → score) + evidence-only fallback.
7. Bridge route `POST /v1/capture/{video_id}/ask` behind `require_token`; register the QA skill.
8. Tests (all mock `vlm_query`, so no network): count comes from tracker not VLM; VLM-claims-3-when-tracker-sees-2 → detector wins + `limits` note; "running" with zero motion → verb downgraded + confidence drop; no-API-key → evidence-only `grounded=False`; provenance dict shape (ts/track_id/detector_conf/frame_path present).

---

### Key file paths (absolute)

- Reused pattern: `app/vision/analyzer.py` (`_analyze_anthropic`, `_cache_key`, `_get_cached`/`_set_cache`).
- STT confidence semantics (avg-logprob ≤ 0): `app/audio/stt.py` (`transcribe_bytes`).
- Memory embed+add pair: `app/memory/embeddings.py` (`embed_text`) + `app/memory/faiss_index.py` (`add`).
- Config getters: `app/config.py` (`anthropic_model_strong`, `anthropic_model_fast`, `vision_enabled`, `vision_provider`, `VISION_CACHE_DIR`).
- Schema home: `app/memory/sqlite_store.py` (`ensure_schema`).
- New package: `app/vision/video/`.


## G4. Orchestration, Jarvis integration & GPU deployment

# Video Understanding — Orchestration, Jarvis Integration & Deployment

**Facet owner:** orchestration-integration. This section specifies the end-to-end job that turns a stored video capture into searchable, provenance-carrying evidence and a narrated summary, then wires it into the existing capture pipeline, memory, and skills. It **consumes** the perception/VLM facets as black boxes behind narrow interfaces; it does **not** redesign frame extraction, detection, or narration internals. Every integration point below is grounded in code that exists today.

> **Non-negotiable design principle (inherited):** the pipeline is **hybrid**. Counts, track IDs, timestamps, and OCR text come from *deterministic* specialized models (YOLO+tracker, PySceneDetect, tesseract). The VLM only **narrates and reasons over that evidence**. The VLM never supplies a number that a detector could have counted. Every stored answer carries `confidence` + `provenance` (timestamp, track id, detector confidence). Lipreading is a **non-goal** — we transcribe the audio track via the existing STT path and say so.

---

## 0. What this plugs into (verified repo ground truth)

From `jarvis-unstoppable/WEARABLES_PLAN.md` (the ingest-backend facet) and the current code:

- **Capture ingress:** `POST /v1/capture/video` (`app/bridge/ingest/router.py`, mounted in `app/bridge/api.py::create_app()`). It stores the raw blob under `~/.jarvis/captures/blobs/<UTC-date>/<id>.mp4`, inserts a `captures` manifest row, **demuxes the audio track and always returns `202 Accepted` + poll** (`GET /v1/capture/{id}`), because video processing is slow.
- **`captures` table** (added to `sqlite_store.ensure_schema()`): `id TEXT PK ("cap_"+ULID)`, `type='video'`, `blob_path`, `content_sha256`, `ts`, `received_ts`, `transcript`, `transcript_confidence`, `note_path`, `faiss_indexed`, `status TEXT DEFAULT 'received'` (`received|processing|indexed|failed|duplicate`), `meta TEXT` (JSON), `tags`, `geo_*`. Store helpers: `insert_capture`, `update_capture(id, **fields)`, `get_capture(id)`, `find_by_sha`.
- **Vision today** (`app/vision/analyzer.py`): `analyze_image(image_path, prompt) -> str` — ONE image + prompt → Anthropic Vision text, tesseract-OCR fallback, disk cache under `VISION_CACHE_DIR/analysis/`. **Still-image only. No video, no detection, no tracking.** We reuse `analyze_image` as the frame-level VLM primitive.
- **STT** (`app/audio/stt.py`): `transcribe_bytes(pcm_bytes, sample_rate) -> (text, confidence)` expects **raw 16-bit LE PCM mono**. The video's audio track goes here (demuxed to PCM by the ingest `media.py`/ffmpeg).
- **Memory:** `embed_text(text)` + `faiss_index.add(text, vec)` (exact pair used in `app/memory/facts.py::apply_memory_updates`); notes via `NotesWriteSkill` conventions `_safe_title`/`_within_notes` (`app/skills/builtin/notes.py`, `NOTES_DIR = JARVIS_HOME/"notes"`).
- **Skills:** `BaseSkill` (`app/skills/base.py`) with `name/description/risk_tier/args_schema/category/output_schema/async_capable/execute()`; dispatched via `app/skills/registry.py::dispatch`.
- **Async work:** `app/tasks/orchestrator.py::TaskOrchestrator.submit(name, fn, args, priority, description) -> task_id` (ThreadPoolExecutor, progress, cancel; mirrored in the `background_tasks` table).
- **Config:** static getters on `Config` reading env vars (`app/config.py`); dir list in `_ensure_dirs()`.
- **GPU offload plane:** `docker-compose.gpu.yml` already serves vLLM (`:8000`), whisper (`:9000`), embeddings (`:8085`) so "the Mac becomes a thin client." We extend it with a **perception** service and a **VLM** service.

---

## 1. New file layout (all under `jarvis-unstoppable/`)

```
app/vision/
  analyzer.py               # EXISTS — reused as the frame VLM primitive
  ocr.py                    # EXISTS — reused for frame OCR
  video/                    # NEW package — the whole hybrid pipeline
    __init__.py
    pipeline.py             # orchestrator: analyze_video(capture_id) end-to-end
    frames.py               # ffmpeg/PySceneDetect frame + shot extraction
    perception.py           # client → detector/tracker/pose (local or Docker)
    perception_local.py     # in-process ultralytics YOLO+ByteTrack, MediaPipe pose
    perception_remote.py    # HTTP client to the Dockerized "perception" service
    narrate.py              # per-shot VLM narration over the evidence (uses analyzer.analyze_image)
    audio_track.py          # demux → PCM → transcribe_bytes (reuses stt.py)
    evidence.py             # dataclasses: Detection, Track, Shot, VideoEvidence, ShotNarration
    store.py                # video_analysis / video_tracks / video_events writers
    summary.py              # compose searchable summary → note + FAISS
    qa.py                   # answer_video_question(capture_id, question) — grounds VLM in stored evidence
app/skills/builtin/
  video_qa.py               # NEW skill: ask the assistant about a stored video
services/perception/        # NEW Docker service (GPU plane)
  Dockerfile
  server.py                 # FastAPI: /detect_track, /pose, /health
tests/
  test_video_frames.py  test_video_perception_contract.py  test_video_store.py
  test_video_pipeline_e2e.py  test_video_qa.py
docker-compose.gpu.yml      # EXTENDED (perception + vlm services)
```

---

## 2. Data model additions

Added to `app/memory/sqlite_store.py::ensure_schema()` (idempotent `CREATE TABLE IF NOT EXISTS`, same style as `captures`). `capture_id` is the FK back to the `captures` manifest row. All timestamps are **seconds from the start of the video** (`t_start`/`t_end`) so provenance is stable regardless of wall-clock.

```sql
-- One row per analyzed video (the job header + rolled-up summary).
CREATE TABLE IF NOT EXISTS video_analysis (
    id             TEXT PRIMARY KEY,      -- "vid_" + ULID
    capture_id     TEXT NOT NULL,         -- FK -> captures.id
    status         TEXT NOT NULL DEFAULT 'queued', -- queued|extracting|perceiving|narrating|indexed|failed|partial
    duration_s     REAL,
    fps_sampled    REAL,                  -- effective sampling rate used
    n_frames       INTEGER,               -- frames actually analyzed (post-cap)
    n_shots        INTEGER,
    n_tracks       INTEGER,
    models         TEXT,                  -- JSON: {detector, tracker, pose, vlm, stt} exact ids/versions used
    summary        TEXT,                  -- human-readable rolled-up narrative (also written to a note)
    note_path      TEXT,
    faiss_indexed  INTEGER DEFAULT 0,
    audio_transcript TEXT,                -- from stt.py over the demuxed track
    audio_confidence REAL,
    overall_confidence REAL,              -- min/mean of evidence confidences (see §6)
    error          TEXT,
    created_at     REAL NOT NULL,
    completed_at   REAL,
    meta           TEXT                   -- JSON: caps applied, cost/latency counters
);
CREATE INDEX IF NOT EXISTS idx_video_analysis_capture ON video_analysis(capture_id);
CREATE INDEX IF NOT EXISTS idx_video_analysis_status  ON video_analysis(status);

-- One row per stable track (a person/object followed across frames by the tracker).
CREATE TABLE IF NOT EXISTS video_tracks (
    id             TEXT PRIMARY KEY,      -- "trk_" + ULID
    analysis_id    TEXT NOT NULL,         -- FK -> video_analysis.id
    capture_id     TEXT NOT NULL,
    track_id       INTEGER NOT NULL,      -- tracker-assigned stable id (ByteTrack/BoT-SORT)
    label          TEXT NOT NULL,         -- COCO/detector class, e.g. "person","laptop"
    t_start        REAL NOT NULL,         -- seconds into video
    t_end          REAL NOT NULL,
    n_detections   INTEGER NOT NULL,
    conf_mean      REAL NOT NULL,         -- mean detector confidence over the track
    conf_min       REAL NOT NULL,
    bbox_last      TEXT,                  -- JSON [x1,y1,x2,y2] normalized, for a thumbnail
    attributes     TEXT                   -- JSON: {pose_action?, ocr_near?} — best-effort, nullable
);
CREATE INDEX IF NOT EXISTS idx_video_tracks_analysis ON video_tracks(analysis_id);
CREATE INDEX IF NOT EXISTS idx_video_tracks_track    ON video_tracks(analysis_id, track_id);

-- One row per narrated/derived event, each pinned to a time span + optional track refs.
CREATE TABLE IF NOT EXISTS video_events (
    id             TEXT PRIMARY KEY,      -- "evt_" + ULID
    analysis_id    TEXT NOT NULL,
    capture_id     TEXT NOT NULL,
    t_start        REAL NOT NULL,
    t_end          REAL NOT NULL,
    kind           TEXT NOT NULL,         -- shot_narration|action|ocr|scene_change|audio_segment
    text           TEXT NOT NULL,         -- the narration/reading
    track_refs     TEXT,                  -- JSON array of video_tracks.track_id involved
    source         TEXT NOT NULL,         -- vlm|detector|pose|ocr|stt  (PROVENANCE — who said it)
    confidence     REAL NOT NULL,         -- 0..1 (see §6 for how each source is scored)
    evidence       TEXT                   -- JSON: {n_people:2, classes:{person:2}, frame_idx, thumb_path?}
);
CREATE INDEX IF NOT EXISTS idx_video_events_analysis ON video_events(analysis_id);
CREATE INDEX IF NOT EXISTS idx_video_events_time     ON video_events(analysis_id, t_start);
CREATE INDEX IF NOT EXISTS idx_video_events_kind     ON video_events(kind);
```

**Searchable summary → notes + FAISS.** After analysis the rolled-up `summary` is written as a note (`NotesWriteSkill` convention) named `video-<YYYY-MM-DD-HHMM>-<capture_id>.md`, and embedded with the **exact** `embed_text`+`faiss_add` pair from `facts.py`. The note carries frontmatter provenance so a normal `knowledge_search` (already reads FAISS via `app/memory/retrieval.py`) surfaces it:

```markdown
---
kind: video_analysis
capture_id: cap_01J8Z...
analysis_id: vid_01J8Z...
duration_s: 44.2
n_people_max: 2
tracks: 3
models: {detector: "yolo11n", tracker: "bytetrack", vlm: "claude (frames)", stt: "faster-whisper base"}
confidence: 0.71
---
# Video 2026-07-01 15:30 (44s)
Two people at a workbench. Person #1 (track 1, seen 0.0–41s, det conf 0.88) hands
an object to Person #2 (track 2). ... [00:12–00:19] ...
Audio (transcribed, conf -0.24): "...pass me the cable..."
Detected objects: person×2, laptop×1, cup×1. OCR on frame @00:31: "STUDIO A".
Limits: counts from detector; identities not established (no enrollment); action labels are low-confidence.
```

Because location/near-empty guards already exist in the ingest layer, we skip FAISS embedding when `summary` is empty and cap one embedding per analysis (FAISS `add` is single-writer under a lock and rewrites the index each call — do **not** embed per event).

---

## 3. Evidence dataclasses (the seam between perception and narration)

`app/vision/video/evidence.py` — plain dataclasses, no heavy imports, so tests and the remote/local perception backends share one contract.

```python
from dataclasses import dataclass, field

@dataclass
class Detection:
    frame_idx: int
    t: float                 # seconds into video
    label: str
    conf: float
    bbox: tuple[float, float, float, float]   # normalized x1,y1,x2,y2
    track_id: int | None = None

@dataclass
class Track:
    track_id: int
    label: str
    t_start: float
    t_end: float
    detections: list[Detection]
    conf_mean: float
    conf_min: float

@dataclass
class Shot:                   # a scene/shot from PySceneDetect
    idx: int
    t_start: float
    t_end: float
    keyframe_idx: int         # representative frame index for the VLM
    keyframe_path: str

@dataclass
class ShotNarration:
    shot_idx: int
    text: str
    confidence: float         # from the VLM, deliberately capped (§6)
    track_refs: list[int]

@dataclass
class VideoEvidence:          # the full deterministic evidence bundle
    capture_id: str
    duration_s: float
    fps_sampled: float
    shots: list[Shot]
    tracks: list[Track]
    detections: list[Detection]
    ocr: list[dict] = field(default_factory=list)     # [{t, frame_idx, text, conf}]
    pose_actions: list[dict] = field(default_factory=list)  # [{t, track_id, action, conf}] best-effort
    audio_transcript: str = ""
    audio_confidence: float = 0.0
    models: dict = field(default_factory=dict)
```

---

## 4. The end-to-end job (function signatures + step list)

### 4.1 Entry: triggered after `/v1/capture/video`

The ingest handler for video already persists the blob, inserts the `captures` row, and returns `202`. We add **one call** at the end of that handler — no new server, no port change:

```python
# in app/bridge/ingest/router.py, video branch, after insert_capture(...)
from app.vision.video.pipeline import enqueue_video_analysis
enqueue_video_analysis(capture_id)     # non-blocking; returns immediately
```

```python
# app/vision/video/pipeline.py
def enqueue_video_analysis(capture_id: str) -> str:
    """Submit analyze_video to the shared TaskOrchestrator. Returns task_id.
    Gated by Config.video_understanding_enabled(); no-op (logs) if disabled."""
```

`enqueue_video_analysis` uses the **existing** orchestrator so we inherit concurrency limits, progress, cancel, and the `background_tasks` mirror:

```python
from app.tasks.orchestrator import TaskOrchestrator   # process-wide singleton (as used elsewhere)
task_id = orchestrator.submit(
    name="video_analysis",
    fn=lambda **_: analyze_video(capture_id),
    description=f"Analyze video {capture_id}",
    priority=3,
)
```

The client keeps polling `GET /v1/capture/{id}`; the `captures.status` moves `received → processing → indexed|failed`. `GET /v1/capture/{id}` is extended to also return the `video_analysis` row (join on `capture_id`) so the poll surfaces analysis progress, not just ingest.

### 4.2 The pipeline

```python
# app/vision/video/pipeline.py
def analyze_video(capture_id: str) -> dict:
    """Full hybrid pipeline for one stored video. Idempotent per capture_id
    (returns the existing indexed analysis if one exists). Returns the
    video_analysis row as a dict."""
```

Steps (each updates `video_analysis.status` and emits orchestrator progress):

1. **Load + guard.** `cap = get_capture(capture_id)`; require `type=='video'` and `blob_path` present and inside `CAPTURES_DIR` (reuse the `_within` guard idiom). If a non-failed `video_analysis` exists for this capture, return it (idempotent). Insert a `video_analysis` row `status='queued'`, `models={}`.
2. **Audio first (cheap, high-value).** `audio_track.extract_and_transcribe(blob_path)` → demux with ffmpeg to PCM16 mono 16 kHz → `stt.transcribe_bytes(pcm, 16000)` → `(transcript, conf)`. Store on `video_analysis`. This is the reliable spine of "what's happening" and never depends on the VLM.
3. **Shot detection + frame extraction** (`frames.py`, §5). `status='extracting'`. Produce `shots: list[Shot]` and a capped, deduped set of frames on disk under `VISION_CACHE_DIR/video/<capture_id>/frames/`.
4. **Perception** (`perception.py`, §5). `status='perceiving'`. Run detector+tracker over sampled frames → `tracks`, `detections`; run pose over person tracks (best-effort); run OCR on scene-change frames. Assemble a `VideoEvidence`.
5. **Persist deterministic evidence FIRST** (`store.py`): write `video_tracks` (one per track) and `video_events` rows for `kind in {ocr, scene_change, action, audio_segment}` with `source` = the detector/pose/ocr/stt. **This is the ground truth; it exists even if the VLM step fails** → `status` can end `partial`.
6. **Per-shot VLM narration** (`narrate.py`, §6). `status='narrating'`. For each shot's keyframe, call the VLM **with the deterministic evidence injected into the prompt** and counts pinned. Write `video_events(kind='shot_narration', source='vlm', ...)`.
7. **Roll-up summary** (`summary.py`). Compose the note body from evidence + narrations + audio transcript; compute `overall_confidence` (§6). Write the note, embed once into FAISS, set `video_analysis.faiss_indexed=1`, `note_path`, `summary`, `status='indexed'`, `completed_at`. Also mirror the summary onto `captures.transcript`/`captures.note_path` and set `captures.status='indexed'`, `add_utterance(role="capture", text=summary[:...], meta={capture_id, analysis_id, kind:"video"})` so the desktop assistant's normal history/retrieval sees it — identical to how the ingest facet documents audio.
8. **Failure handling.** Any exception: `video_analysis.status='failed'` (or `'partial'` if evidence persisted but narration failed), `error=str(e)`, `captures.status` set accordingly; the audit event is written via the existing `log_audit_event`. No raise past the orchestrator worker.

### 4.3 Cost / latency controls (enforced in the pipeline, configurable)

- **Frame cap:** `Config.video_max_frames()` (default 64). After shot detection, if keyframes exceed the cap, keep one-per-shot then fill by uniform time sampling; never analyze every frame.
- **FPS sampling:** `Config.video_sample_fps()` (default 1.0) for detection between shots; shots drive keyframes for the VLM.
- **VLM call cap:** one VLM call **per shot**, hard-capped by `Config.video_max_vlm_calls()` (default 12). Long videos get merged shots. The VLM is the expensive/cloud part — cap it hardest.
- **Duration cap:** `Config.video_max_duration_s()` (default 600). Longer → analyze first N seconds, flag `meta.truncated=true`, say so in the summary.
- **Cache:** frame VLM narration reuses `analyzer.analyze_image`'s existing content-hash disk cache (keyed on image bytes + prompt), so re-runs and near-duplicate keyframes are free. Detection results cache per `(content_sha256, model, fps)` under `VISION_CACHE_DIR/video/<capture_id>/perception.json` so re-analysis after a crash resumes cheaply.
- **Async by default:** everything runs in the orchestrator; the ingest request is never blocked. Concurrency is bounded by the orchestrator's `max_workers` (video jobs use `priority=3`, below interactive skills).

---

## 5. Perception + frames (BUILDABLE-NOW, with a local/remote switch)

### 5.1 `frames.py`

```python
def detect_shots(video_path: str, *, threshold: float | None = None) -> list[Shot]:
    """PySceneDetect ContentDetector (fallback AdaptiveDetector). Returns shots
    with keyframe = middle frame of each shot, extracted to disk via ffmpeg."""

def sample_frames(video_path: str, *, fps: float, max_frames: int, out_dir: str) -> list[tuple[int, float, str]]:
    """Uniform time sampling via ffmpeg -vf fps=. Returns [(frame_idx, t, path)]."""

def probe_duration(video_path: str) -> float:   # ffprobe
```

Libraries: **ffmpeg** (already a hard dep of the ingest audio path), **PySceneDetect** (`ContentDetector`/`AdaptiveDetector`), **OpenCV** for keyframe grabs. All pip-installable, CPU-only.

### 5.2 `perception.py` — one interface, two backends

```python
def run_perception(evidence_frames: list[tuple[int, float, str]], shots: list[Shot],
                   *, capture_id: str) -> VideoEvidence:
    """Route to local or remote backend based on Config.video_perception_backend()
    ('local' | 'remote'). Both return the SAME VideoEvidence contract."""
```

- **`perception_local.py`** (default on the Mac, slow but self-contained): **Ultralytics YOLO** (`yolo11n`/`yolov8n` by default — small, CPU-tolerable) with **ByteTrack** (bundled: `model.track(..., tracker="bytetrack.yaml", persist=True)`) yields stable `track_id`s across frames. **MediaPipe Pose** per person crop for coarse action hints (best-effort, low confidence). Frame OCR via the existing `app/vision/ocr.py::extract_text`.
- **`perception_remote.py`** (default when a GPU host is configured): HTTP client to the Dockerized **perception** service (§8). Posts frame batches, receives detections/tracks/pose JSON matching `Detection`/`Track`. This is how "the Mac offloads heavy models."

The **counting rule** lives here and only here: `n_people = number of distinct person track_ids overlapping the queried span`. When the assistant answers "how many people," it reads `video_tracks`, **never** the VLM narration text.

### 5.3 CHOOSE/VALIDATE-AT-BUILD

Exact model weights are a config choice, not hardcoded: detector (`yolo11n` vs `yolo11m` vs `rt-detr`), tracker (`bytetrack` vs `botsort`), pose (`mediapipe` vs `movenet` vs `rtmpose`). The `perception.py` contract is fixed; the model id is `Config.video_detector_model()` etc. and recorded in `video_analysis.models` for provenance. Validate the CPU-vs-GPU latency budget and the specific weights at build time against real captures.

---

## 6. VLM narration & confidence discipline (BUILDABLE-NOW code, CHOOSE-AT-BUILD model)

### 6.1 `narrate.py`

```python
def narrate_shot(shot: Shot, evidence: VideoEvidence, *, capture_id: str) -> ShotNarration:
    """Build an evidence-grounded prompt for one shot's keyframe and call the VLM.
    Counts/IDs are STATED to the VLM, not asked of it."""
```

The prompt injects the deterministic facts for that shot's time span and instructs the VLM to describe/reason but **defer to the given counts**:

```
Here is a single keyframe from a video at 00:14.
GROUND TRUTH from detectors (do NOT recount — use these exact numbers):
  - people present: 2 (track ids 1, 2), det conf 0.88 / 0.74
  - other objects: laptop×1, cup×1
  - OCR text visible: "STUDIO A"
Describe what these people appear to be doing in this moment. If unsure, say so.
Do NOT assert identities. Do NOT state a count that differs from the ground truth above.
```

Implementation reuses `app/vision/analyzer.py::analyze_image(keyframe_path, prompt)` unchanged — including its disk cache and OCR fallback — so **any image VLM works** (Anthropic Vision by default; a local Qwen2-VL/MiniCPM-V/moondream server swapped in behind the same `analyze_image` by pointing the provider at it). Frame-based prompting is provider-agnostic, exactly as the verified tool facts state.

### 6.2 Confidence & provenance (mandatory)

- `source='detector'` events: `confidence = det conf` (as measured).
- `source='stt'`: `confidence` derived from `avg_logprob` proxy already returned by `stt.py`, mapped to 0..1.
- `source='ocr'`: tesseract per-line confidence when available, else fixed low prior.
- `source='pose'`/`action`: **capped ≤ 0.4** — action recognition from a single keyframe is weak; we say "appears to."
- `source='vlm'` narration: **capped ≤ 0.6** and never allowed to override a count. The summary explicitly attributes numbers to the detector and narration to the VLM.
- `video_analysis.overall_confidence = mean(event confidences weighted by span)`, floored by `min` of the load-bearing facts. Poor footage (few/low-conf detections) drags this down and the summary **must** print "low-confidence footage."

### 6.3 Blunt limits (written into every summary + returned by the skill)

- **No identity without enrollment.** Track ids are within-video only; "Person #1" ≠ a named human. We never claim who someone is.
- **Action labels are weak.** Single-frame pose → coarse guesses; multi-frame action models are out of scope for v1.
- **Lipreading is not attempted.** Spoken content comes from the audio track transcription; if audio is absent/noisy we say the speech is unknown.
- **Not forensic.** Degraded/low-light/occluded footage degrades all of the above; the confidence and the honesty line reflect it.
- **Cloud exposure is opt-in.** Frames are sent to a cloud VLM only when `Config.video_understanding_enabled()` **and** the cloud vision provider is active; the ingest facet's rule "photos/video must not go to a cloud LLM without explicit per-capture opt-in" is honored — a `Config.video_allow_cloud_vlm()` gate defaults to the local VLM when a Docker VLM URL is set.

---

## 7. The `video_qa` skill (ask the assistant about a stored video)

`app/skills/builtin/video_qa.py` — a `BaseSkill` so it drops into the existing registry/dispatch/permission/audit machinery. Read-only; grounded in stored evidence, not a fresh guess.

```python
class VideoQASkill(BaseSkill):
    name = "video_qa"
    description = "Answer questions about a captured/stored video (people, objects, actions, text, timeline)."
    examples = [
        "What are those two people doing in the video I just recorded?",
        "How many people are in capture cap_01J8Z...?",
        "What did the sign say in the studio clip?",
    ]
    risk_tier = RiskTier.READ_ONLY
    category = "perception"
    args_schema = {"capture_id": "target video capture id (optional; defaults to most recent video)",
                   "question": "natural-language question about the video"}
    output_schema = {"required_keys": ["answer", "confidence", "provenance"]}
    async_capable = True

    def execute(self, args: dict) -> dict:
        from app.vision.video.qa import answer_video_question
        return answer_video_question(args.get("capture_id"), args.get("question", ""))
```

```python
# app/vision/video/qa.py
def answer_video_question(capture_id: str | None, question: str) -> dict:
    """1. Resolve capture_id (default = latest captures row with type='video').
       2. Load video_analysis + video_tracks + video_events.
       3. If status != 'indexed'/'partial': return {"answer": "...still processing/failed",
          "status": ...} so the assistant can say so.
       4. Deterministic answers WITHOUT the VLM where possible:
            - "how many people/<class>" -> COUNT distinct track_id in video_tracks (by span).
            - "what did the sign/text say" -> OCR events.
            - "when did X happen" -> event timeline.
          These carry provenance = the track ids / event timestamps + detector confidence.
       5. Open-ended ("what are they doing") -> retrieve the relevant shot_narration events,
          synthesize a short answer, but present counts from tracks.
       Returns:
         {"answer": str, "confidence": float, "provenance":
            [{"t_start","t_end","source","track_refs","detector_conf"}...],
          "capture_id": str, "analysis_id": str}
    """
```

**Routing so a plain voice/chat question hits it.** The skill's `examples` feed the existing planner/router tool-selection (`app/router.py`, `app/skills/registry.py::get_tool_specs`). "What are those two people doing?" with a recent video capture selects `video_qa` with `capture_id` defaulted to the newest `type='video'` row. No new NL parser — reuse the current tool-selection path and register the skill in the builtins bootstrap (`app/skills/__init__.py` / `builtin/__init__.py`, next to `notes`/`knowledge_search`).

**It also surfaces via `knowledge_search`.** Because the summary note is embedded in the same FAISS index, "what did I record at the studio?" already returns the video note through the existing retrieval path — `video_qa` is the *precise* path (exact counts/timeline), `knowledge_search` is the *ambient* path.

---

## 8. Config flags (local-vs-cloud), `app/config.py` static-getter style

Add these getters (matching the existing `vision_enabled()`/`stt_model()` idiom) and add `CAPTURES`/video cache dirs to `_ensure_dirs()`:

```python
# --- Video understanding ---
@staticmethod
def video_understanding_enabled() -> bool:
    return os.environ.get("JARVIS_VIDEO_ENABLED", "false").lower() in ("1","true","yes")

@staticmethod
def video_perception_backend() -> str:        # "local" | "remote"
    return os.environ.get("JARVIS_VIDEO_PERCEPTION", "local")

@staticmethod
def video_perception_url() -> str | None:     # Docker perception service
    return os.environ.get("JARVIS_VIDEO_PERCEPTION_URL")   # e.g. http://gpuhost:8091

@staticmethod
def video_vlm_backend() -> str:               # "anthropic" | "openai_compat" | "local"
    return os.environ.get("JARVIS_VIDEO_VLM", Config.vision_provider())

@staticmethod
def video_vlm_url() -> str | None:            # local/self-hosted image-VLM (OpenAI-compat)
    return os.environ.get("JARVIS_VIDEO_VLM_URL")          # e.g. http://gpuhost:8010/v1

@staticmethod
def video_allow_cloud_vlm() -> bool:          # per-privacy gate; default false when a local URL exists
    return os.environ.get("JARVIS_VIDEO_ALLOW_CLOUD_VLM", "false").lower() in ("1","true","yes")

@staticmethod
def video_detector_model() -> str:  return os.environ.get("JARVIS_VIDEO_DETECTOR", "yolo11n")
@staticmethod
def video_tracker() -> str:         return os.environ.get("JARVIS_VIDEO_TRACKER", "bytetrack")
@staticmethod
def video_pose_model() -> str:      return os.environ.get("JARVIS_VIDEO_POSE", "mediapipe")
@staticmethod
def video_sample_fps() -> float:
    try: return float(os.environ.get("JARVIS_VIDEO_FPS", "1.0"))
    except ValueError: return 1.0
@staticmethod
def video_max_frames() -> int:
    try: return int(os.environ.get("JARVIS_VIDEO_MAX_FRAMES", "64"))
    except ValueError: return 64
@staticmethod
def video_max_vlm_calls() -> int:
    try: return int(os.environ.get("JARVIS_VIDEO_MAX_VLM_CALLS", "12"))
    except ValueError: return 12
@staticmethod
def video_max_duration_s() -> int:
    try: return int(os.environ.get("JARVIS_VIDEO_MAX_DURATION", "600"))
    except ValueError: return 600
```

**Local-first default:** with nothing set, `JARVIS_VIDEO_ENABLED=false` → the ingest handler stores the video and demuxes/transcribes audio (audio path already exists), but skips detection/narration. Flip `JARVIS_VIDEO_ENABLED=true` for local CPU perception + whatever `vision_provider()` is. Point `JARVIS_VIDEO_PERCEPTION=remote` + `JARVIS_VIDEO_PERCEPTION_URL` and `JARVIS_VIDEO_VLM=local` + `JARVIS_VIDEO_VLM_URL` to offload everything heavy to the GPU host.

---

## 9. Dockerized GPU deployment — extend `docker-compose.gpu.yml`

Add two services beside the existing `vllm`/`whisper`/`embeddings`. The Mac app stays a thin client: set the `JARVIS_VIDEO_*_URL` env vars to these hosts.

```yaml
  # Perception plane: YOLO detection + ByteTrack tracking + pose, GPU-accelerated.
  # Speaks the app/vision/video/perception.py contract over HTTP.
  perception:
    build: ./services/perception          # NEW: services/perception/{Dockerfile,server.py}
    command: ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8091"]
    environment:
      DETECTOR_MODEL: yolo11m              # choose/validate at build; GPU can afford 'm'
      TRACKER: bytetrack
      POSE_MODEL: rtmpose                  # or movenet/mediapipe
    ports: ["8091:8091"]
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: all
              capabilities: [gpu]
    volumes:
      - hf_cache:/root/.cache/huggingface

  # Video-capable image VLM server (OpenAI-compatible vision), e.g. Qwen2-VL / MiniCPM-V
  # served by vLLM. app/vision/analyzer.py points at :8010/v1 via JARVIS_VIDEO_VLM_URL,
  # so no cloud round-trip and frames never leave your hardware.
  vlm:
    image: vllm/vllm-openai:latest
    command: ["--model", "Qwen/Qwen2-VL-7B-Instruct", "--port", "8010"]   # validate exact repo/tag at build
    ports: ["8010:8010"]
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: all
              capabilities: [gpu]
    volumes:
      - hf_cache:/root/.cache/huggingface
```

`services/perception/server.py` (FastAPI): `POST /detect_track` (frame batch + fps → `{tracks, detections}`), `POST /pose` (person crops → keypoints/action), `GET /health`. It imports `ultralytics` on GPU; the JSON it returns maps 1:1 onto the `Detection`/`Track` dataclasses so `perception_remote.py` is a thin serializer. **The perception service is BUILDABLE-NOW (ultralytics + FastAPI); the exact detector/pose weights and the VLM repo id are CHOOSE/VALIDATE-AT-BUILD.**

---

## 10. Buildable-now vs choose/validate-at-build

**BUILDABLE-NOW in Python (this facet ships these):**
- Schema: `video_analysis`/`video_tracks`/`video_events` in `ensure_schema()`; `store.py` writers.
- `frames.py` (ffmpeg/ffprobe/PySceneDetect/OpenCV), `audio_track.py` (demux → `transcribe_bytes`).
- `perception_local.py` (ultralytics YOLO + ByteTrack + MediaPipe + tesseract) and the `perception.py` local/remote switch + `perception_remote.py` HTTP client.
- `narrate.py` reusing `analyzer.analyze_image` with evidence-grounded prompts; `summary.py` note+FAISS write; `pipeline.py::analyze_video`/`enqueue_video_analysis` on the existing `TaskOrchestrator`.
- `qa.py` + `video_qa` skill; the one-line hook in `ingest/router.py`; the `Config` getters; `_ensure_dirs()` additions.
- `services/perception/{Dockerfile,server.py}` and the compose extension (image tags are placeholders).
- **Tests** (headless, no GPU, no phone): `test_video_frames` (fixture mp4 → shots), `test_video_perception_contract` (stub backend → `VideoEvidence` shape + counting rule), `test_video_store` (schema + writers + idempotency), `test_video_pipeline_e2e` (fixture mp4, monkeypatched detector returning 2 person tracks + monkeypatched `analyze_image` → assert 2 `video_tracks`, a `shot_narration` event, a note on disk, one FAISS add, `captures.status='indexed'`), `test_video_qa` ("how many people" answered from tracks with provenance, VLM not consulted for the count).

**CHOOSE / VALIDATE-AT-BUILD (config, not code):**
- Exact detector weights (`yolo11n` vs `yolo11m` vs RT-DETR), tracker (`bytetrack` vs `botsort`), pose model (`mediapipe`/`movenet`/`rtmpose`).
- Which VLM narrates frames: cloud Anthropic Vision (default, via existing adapter) vs local Qwen2-VL/MiniCPM-V/moondream on the `vlm` service — validate quality/latency/cost on real captures.
- CPU-vs-GPU latency budget and the `video_max_frames`/`video_max_vlm_calls` defaults; PySceneDetect threshold tuning for the footage in practice.

---

## 11. Honest limits (restated, load-bearing)
- Counts and IDs are the detector's, within-video only; **identities are never asserted** without an enrollment system that does not exist here.
- **Lipreading is not attempted** — a deliberate non-goal; speech comes from the audio track and is flagged unknown when audio is poor.
- Action/intent narration is **capped-confidence** and phrased as "appears to"; single-keyframe pose is weak.
- Degraded footage degrades everything and the `overall_confidence` + summary say so explicitly.
- Nothing here is forensic/court-grade. Cloud VLM exposure of frames is per-capture opt-in and off by default when a local VLM URL is configured.

## 12. Key file paths (absolute)
- Pipeline/orchestration: `app/vision/video/` (new package: `pipeline.py`, `frames.py`, `perception.py`, `perception_local.py`, `perception_remote.py`, `narrate.py`, `audio_track.py`, `evidence.py`, `store.py`, `summary.py`, `qa.py`).
- Skill: `app/skills/builtin/video_qa.py`.
- Schema edit: `app/memory/sqlite_store.py` (`ensure_schema`).
- Ingest hook: `app/bridge/ingest/router.py` (video branch) — plan file `WEARABLES_PLAN.md`.
- Config: `app/config.py`.
- Reused primitives: `.../app/vision/analyzer.py`, `.../app/audio/stt.py`, `.../app/memory/facts.py` (embed+faiss pattern), `.../app/skills/builtin/notes.py` (note conventions), `.../app/tasks/orchestrator.py`.
- Deployment: `docker-compose.gpu.yml` (extended) and `.../services/perception/`.


## G5. Accuracy contract & non-goals

## Accuracy Contract & Non-Goals (video understanding)

**Owner facet:** `limits-contract`. This section is normative. Every other facet of the video-understanding design (frame extraction, detection/tracking, pose, OCR, VLM narration) MUST conform to the schemas, confidence bands, and refusal rules defined here. If any facet produces an answer that cannot carry the provenance and confidence defined below, it is a bug, not a feature.

The single governing rule: **counts, identities, track IDs, and timestamps come from deterministic detectors — never from the VLM. The VLM only narrates over evidence the detectors already produced.** When those two disagree, the detector wins and the answer says so.

---

### 0. Where this lives in the repo

New package `app/vision/video/` (the still-image `app/vision/analyzer.py`, `ocr.py`, `capture.py` are untouched and remain the image-Q&A path). Files this facet owns:

- `app/vision/video/contract.py` — all dataclasses, enums, confidence math, and the refusal gate defined below. Pure Python, no model deps, unit-testable headlessly.
- `app/vision/video/provenance.py` — evidence-record construction and the `answer_envelope()` builder.
- `app/config.py` — new static getters in the existing `Config` style (Section 7).
- `app/memory/sqlite_store.py` — new tables in `ensure_schema()` (Section 6).
- Consumed by (not owned here): `app/vision/video/pipeline.py` (orchestrator, other facet), the detector/tracker/pose/OCR/VLM adapters (other facets), and the bridge answer path.

Storage roots reuse the wearables plan: blobs under `~/.jarvis/captures/blobs/`, manifest row in the `captures` SQLite table (`JARVIS_HOME = ~/.jarvis`, per `app/config.py`). Extracted frames and per-video evidence live under a new `CAPTURES_DIR/derived/<capture_id>/` (Section 6.4), governed by the retention rules in Section 5.

---

### 1. Non-goals (hard limits — do not build, do not imply)

These are refused or degraded by contract. Each maps to a specific `RefusalReason` (Section 4.3) so the system says *why* rather than guessing.

1. **Lipreading / visual speech recognition is a NON-GOAL.** AV-HuBERT / Auto-AVSR exist only in research and are unreliable in the wild (uncontrolled pose, lighting, occlusion, non-frontal faces). Jarvis will **never** claim to know what a person said from video of their lips. The audio track is the *only* source of speech: demux it and route to `app/audio/stt.py::transcribe_bytes`. If a user asks "what did they say?" and there is no usable audio track, refuse with `NO_AUDIO_FOR_SPEECH` — do not substitute a lip-based guess. No config flag turns this on.

2. **No forensic / court-grade certainty.** Output is an assistant's best-effort description, never evidence. No answer may use words like "proven", "confirmed identity", "definitely", or a numeric certainty implying legal reliability. The `answer_envelope` carries a fixed `disclaimer` string (Section 4.4) on every `MEDIUM`-or-lower answer and on every identity-touching answer regardless of band. Detector confidences are model scores, not calibrated probabilities of real-world truth.

3. **Person identity requires opt-in face enrollment and is OFF by default.** Out of the box, Jarvis distinguishes people only as anonymous, per-video track IDs ("person #1", "person #2" = tracker IDs from ByteTrack/BoT-SORT). It does **not** name anyone. Putting a name to a face requires the user to explicitly enroll that face (`Config.face_enrollment_enabled()` returns `False` by default) and is gated behind the consent + legal checks in Section 3. Identity is privacy- and legally sensitive (two-party-consent recording law, biometric statutes such as Illinois BIPA, Texas CUBI, Washington, and GDPR/CCPA biometric categories). With enrollment off, an identity question is refused with `IDENTITY_DISABLED`; with enrollment on but no match above threshold, the answer names no one and says "unrecognized person."

4. **No re-identification across videos, no tracking a stranger between clips.** Track IDs are scoped to a single `capture_id`. "Person #2 in yesterday's video" and "person #2 in today's" are unrelated unless both faces are enrolled and matched. Do not persist cross-video appearance embeddings for un-enrolled people.

5. **No emotion, intent, deception, health, or demographic inference.** "Are they angry?", "is he lying?", "how old is she?", "what's their gender/ethnicity?" are refused with `INFERENCE_NOT_SUPPORTED`. Pose/action models report *physical actions* ("two people, one seated, one gesturing"), never internal states or protected attributes.

6. **No audio speaker identification by voice** in this facet (separate concern; not enabled here).

7. **Degraded-footage guarantee is one-directional.** The pipeline promises to *detect and declare* poor conditions (Section 2) and lower confidence or refuse. It does **not** promise to *recover* usable answers from dark/blurry/occluded/low-res/fast-motion footage. Enhancement/upscaling is explicitly out of scope; a bad frame stays a bad frame and the answer says "footage too degraded."

---

### 2. Footage-quality gate (deterministic, runs before any VLM call)

Accuracy degrades on dark, blurry, occluded, low-resolution, and fast-motion footage. Rather than let the VLM hallucinate over garbage, a cheap deterministic gate (OpenCV, no ML) scores each sampled frame and each scene, and *caps* the maximum achievable confidence.

`app/vision/video/contract.py`:

```python
from dataclasses import dataclass, field
from enum import Enum

@dataclass(frozen=True)
class FrameQuality:
    frame_index: int
    t_ms: int                     # presentation timestamp, ms from clip start
    resolution: tuple[int, int]   # (w, h) of the source frame
    blur_var: float               # cv2.Laplacian(gray).var(); lower = blurrier
    brightness: float             # mean luma 0-255
    motion_blur_score: float      # inter-frame optical-flow magnitude proxy
    is_dark: bool                 # brightness < DARK_LUMA (default 40)
    is_blurry: bool               # blur_var < BLUR_VAR_MIN (default 100.0)
    is_low_res: bool              # min(w,h) < MIN_SHORT_SIDE (default 240)
    is_fast_motion: bool          # motion_blur_score > MOTION_MAX
    usable: bool                  # none of the disqualifying flags set

    def quality_cap(self) -> "Confidence":
        """Hard ceiling this frame's evidence can contribute (Section 3.x math)."""
        if not self.usable:
            return Confidence.LOW
        if self.is_dark or self.is_blurry or self.is_low_res:
            return Confidence.MEDIUM
        return Confidence.HIGH
```

Thresholds live in `Config` (Section 7) so they are tunable without code change; the defaults above are starting points to validate at build time on real wearable footage, not physical constants. **A scene where fewer than `Config.min_usable_frame_ratio()` (default 0.4) of sampled frames are `usable` is declared degraded**; any answer resting on it is capped at `LOW` and carries the degraded-footage disclaimer, or is refused per Section 4.

---

### 3. Confidence bands (mandatory on every answer)

Confidence is an **enum band**, not a fake percentage, because the underlying detector scores are not calibrated real-world probabilities (and STT's `transcribe_bytes` confidence is an avg-logprob ≤ 0, not a 0–1 value — see `app/audio/stt.py`). Bands are honest; a spurious "0.87" is not.

```python
class Confidence(Enum):
    HIGH = "high"          # strong, corroborated deterministic evidence
    MEDIUM = "medium"      # detected but partial/short-lived/quality-limited
    LOW = "low"            # weak, degraded footage, or single-frame guess
    UNCERTAIN = "uncertain"# below reporting floor → must say "I'm not sure"
```

**Band assignment rules (in `contract.py::grade_evidence`):**

| Band | When it applies |
|---|---|
| `HIGH` | Object/person confirmed by the detector on ≥ `Config.high_persistence_frames()` (default 5) consecutive usable frames with a stable track ID, detector conf ≥ `Config.det_conf_high()` (default 0.70), and quality gate not degraded. Counts are `HIGH` only when the per-frame count is *stable* across the scene (mode agreement ≥ 0.8). |
| `MEDIUM` | Detected but short-lived (< high-persistence frames), OR any frame flag set (dark/blurry/low-res), OR detector conf in `[Config.det_conf_low(), det_conf_high())` (default `[0.40, 0.70)`), OR count varies frame-to-frame (report as a range, e.g. "2–3 people"). |
| `LOW` | Single-frame detection, fast-motion/occluded, scene declared degraded, OR VLM narration not anchored to any detector evidence. |
| `UNCERTAIN` | Below the reporting floor: detector conf < `Config.det_conf_low()` (default 0.40), or evidence exists on 0 usable frames. **Must render as "I'm not sure / I can't tell reliably," never as a fabricated fact.** |

**The VLM can only *lower* a band, never raise it.** The VLM narrates over the evidence pack; its fluent prose does not add certainty. If the detector says `MEDIUM`, the sentence the VLM writes is presented at `MEDIUM`.

**Counts and IDs are detector-authoritative.** If the VLM's narration mentions a number of people that disagrees with the tracker's distinct-track-ID count, the tracker count is used and the discrepancy is logged (`log_audit_event("video_count_conflict", ...)`). The VLM is re-prompted with the corrected count; it never overrides it.

---

### 4. The answer envelope (nothing leaves the pipeline without this)

#### 4.1 Evidence record (provenance unit)

Every claim is backed by one or more `Evidence` records. Provenance = **timestamp + track id + model + model confidence**, per the honesty mandate.

```python
@dataclass(frozen=True)
class Evidence:
    kind: str                 # "detection" | "track" | "pose" | "ocr" | "asr" | "vlm"
    model: str                # e.g. "yolo11m", "bytetrack", "rtmpose-m",
                              #      "tesseract-5", "faster-whisper-...", "claude-vision"
    model_version: str        # resolved at build/runtime; never "unknown" silently
    t_start_ms: int
    t_end_ms: int
    track_id: int | None      # tracker-assigned, per-capture scope; None for scene-level
    label: str | None         # "person", "dog", "laptop"; detector class name
    raw_score: float          # native model score (NOT a probability guarantee)
    frame_refs: list[int]     # frame indices supporting this evidence
    source_capture_id: str    # FK to captures table
    detail: dict = field(default_factory=dict)  # bbox, keypoints summary, ocr text, etc.
```

#### 4.2 Answer envelope

```python
@dataclass(frozen=True)
class VideoAnswer:
    capture_id: str
    question: str
    answer_text: str              # the narration; MUST hedge to match `confidence`
    confidence: Confidence
    evidence: list[Evidence]      # provenance for every load-bearing claim
    refused: bool = False
    refusal_reason: "RefusalReason | None" = None
    degraded_footage: bool = False
    disclaimer: str | None = None # set whenever required by Section 4.4
    cloud_frames_sent: int = 0    # how many frames left the machine (privacy, Section 5)
    local_only: bool = False      # True if answered without any network egress
```

**Invariant (enforced in `provenance.py::answer_envelope`, unit-tested):** if `refused is False` and `confidence != UNCERTAIN`, then `evidence` MUST be non-empty. An answer asserting a fact with zero evidence records is rejected before it reaches the user — the builder raises `ContractViolation`. This is the structural guarantee against fabrication.

#### 4.3 Refusal reasons

```python
class RefusalReason(Enum):
    NO_AUDIO_FOR_SPEECH = "no_audio_for_speech"        # lipreading non-goal
    IDENTITY_DISABLED = "identity_disabled"            # enrollment off
    IDENTITY_NO_CONSENT = "identity_no_consent"        # consent/legal gate
    INFERENCE_NOT_SUPPORTED = "inference_not_supported"# emotion/intent/demographics
    FOOTAGE_TOO_DEGRADED = "footage_too_degraded"      # quality gate failed
    NO_EVIDENCE = "no_evidence"                        # detectors found nothing
    CLOUD_BLOCKED_LOCAL_ONLY = "cloud_blocked_local_only" # local-only mode, no local VLM
    CAPTURE_NOT_FOUND = "capture_not_found"
```

**When to refuse (`contract.py::should_refuse`) — refuse rather than guess when any holds:**
- The question targets a non-goal (Sections 1.1, 1.3, 1.5) → the matching reason above.
- Quality gate declares the scene degraded **and** the question needs detail the footage can't support (counting occluded people, reading tiny/blurry text) → `FOOTAGE_TOO_DEGRADED`. (A coarse "it's a dim indoor scene, I can't make out details" at `LOW` is preferred over a hard refusal when *some* usable signal exists.)
- No detector produced evidence above the `UNCERTAIN` floor → `NO_EVIDENCE` ("I looked but couldn't reliably make anything out").
- Identity asked, enrollment off → `IDENTITY_DISABLED`; enrollment on but consent/legal gate unmet → `IDENTITY_NO_CONSENT`.
- Local-only mode is on and no local VLM is configured, for a question that needs narration → `CLOUD_BLOCKED_LOCAL_ONLY`.

A refusal is still a first-class `VideoAnswer` (`refused=True`, empty or partial `evidence`), so provenance and audit still apply.

#### 4.4 Disclaimer rules

`disclaimer` is set (non-null) whenever **any** of: `confidence in {MEDIUM, LOW, UNCERTAIN}`; `degraded_footage is True`; the answer names an enrolled person (identity is *always* hedged); or `cloud_frames_sent > 0`. Canonical strings live in `contract.py` as constants (e.g. `DISCLAIMER_DEGRADED`, `DISCLAIMER_IDENTITY`, `DISCLAIMER_CLOUD_EGRESS`) so wording is reviewed once. No answer touching identity or degraded footage is ever emitted without one.

---

### 5. Privacy, consent, and retention

#### 5.1 Frames leaving the machine (cloud VLM egress)

The existing image path (`analyze_image` in `app/vision/analyzer.py`) sends frames to the Anthropic vision API when `Config.vision_provider() == "anthropic"`. For video this is amplified — many sampled frames per clip. The contract:

- **`cloud_frames_sent` is counted and surfaced** on every `VideoAnswer`. If it is > 0, the cloud-egress disclaimer is attached. The user can always see how many frames left the device to answer their question.
- **Local-only mode (`Config.video_local_only()`, default `False`)** forces the deterministic detectors + a *local* VLM (Qwen2-VL / MiniCPM-V / moondream via the Docker GPU plane in `docker-compose.gpu.yml`) only. In this mode **zero frames egress**; if narration needs a VLM and none is local, refuse with `CLOUD_BLOCKED_LOCAL_ONLY` rather than silently falling back to cloud. `local_only=True` is stamped on the envelope.
- **Redaction before any cloud text.** Any OCR/ASR text bundled into a cloud VLM prompt passes through `app/privacy/redaction.py::redact_pii` first (frames themselves cannot be text-redacted — hence the local-only escape hatch for sensitive footage).
- **Enrolled-face templates never leave the machine.** Face matching, if enabled, runs locally only; face embeddings are never sent to a cloud VLM.

#### 5.2 Consent & recording law

- Uploading a video is treated as the uploader asserting they had the right to record it. Jarvis surfaces the acknowledgment once (recording laws vary; two-party-consent jurisdictions exist) and records it via `log_audit_event("video_recording_ack", ...)`.
- **Identity/enrollment requires an explicit, separate opt-in** beyond capture consent, gated by `Config.face_enrollment_enabled()` **and** a per-run consent flag. Enrolling a *third party's* face additionally surfaces the biometric-law warning (BIPA/CUBI/GDPR). Absent either, identity questions refuse with `IDENTITY_NO_CONSENT`.

#### 5.3 Retention of extracted frames & derived evidence

Extracted frames, pose/keypoint dumps, and evidence packs are derived data and default to **short-lived**:

- Location: `CAPTURES_DIR/derived/<capture_id>/` (frames, `evidence.jsonl`).
- **Default TTL `Config.video_frame_retention_hours()` (default 24h).** A purge job on the existing `app/scheduler.py` deletes expired `derived/` trees. The source blob in `captures/blobs/` follows the wearables plan's own retention, not this one.
- **What survives purge:** the `capture` manifest row, the compact `video_analysis` result row (Section 6.3: answer text, confidence, evidence *metadata* — model, track_id, timestamps, scores — but not the frame pixels), and the audit trail. So "what did that video show?" stays answerable from stored text long after the frames are gone; re-running detection later requires the source blob.
- Purge is auditable (`log_audit_event("video_frames_purged", ...)`). Deleting a capture cascades: `derived/` tree, `video_analysis` rows, and evidence are removed.

---

### 6. Data schemas (SQLite, added to `app/memory/sqlite_store.py::ensure_schema`)

Follows the existing `CREATE TABLE IF NOT EXISTS` + thread-local `_get_conn()` pattern already in that file.

#### 6.1 `video_analysis` — one row per answered question

```sql
CREATE TABLE IF NOT EXISTS video_analysis (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    capture_id    TEXT NOT NULL,              -- FK to captures.id
    question      TEXT NOT NULL,
    answer_text   TEXT NOT NULL,
    confidence    TEXT NOT NULL,              -- 'high'|'medium'|'low'|'uncertain'
    refused       INTEGER NOT NULL DEFAULT 0,
    refusal_reason TEXT,
    degraded_footage INTEGER NOT NULL DEFAULT 0,
    cloud_frames_sent INTEGER NOT NULL DEFAULT 0,
    local_only    INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
```

#### 6.2 `video_evidence` — provenance rows (survives frame purge)

```sql
CREATE TABLE IF NOT EXISTS video_evidence (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_id   INTEGER NOT NULL,           -- FK to video_analysis.id
    capture_id    TEXT NOT NULL,
    kind          TEXT NOT NULL,              -- detection|track|pose|ocr|asr|vlm
    model         TEXT NOT NULL,
    model_version TEXT NOT NULL,
    t_start_ms    INTEGER NOT NULL,
    t_end_ms      INTEGER NOT NULL,
    track_id      INTEGER,                    -- per-capture scope; NULL for scene-level
    label         TEXT,
    raw_score     REAL NOT NULL,
    frame_refs    TEXT,                       -- JSON list of frame indices
    detail        TEXT                        -- JSON (bbox, ocr text, keypoint summary)
);
CREATE INDEX IF NOT EXISTS idx_video_evidence_capture ON video_evidence(capture_id);
```

#### 6.3 `face_enrollment` — opt-in only; empty by default

```sql
CREATE TABLE IF NOT EXISTS face_enrollment (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    label         TEXT NOT NULL,              -- user-supplied name
    template_ref  TEXT NOT NULL,              -- path to LOCAL-ONLY embedding, never cloud
    consent_ack   INTEGER NOT NULL DEFAULT 0, -- biometric-law acknowledgment
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
```

#### 6.4 Derived-data layout (filesystem, not SQLite)

```
~/.jarvis/captures/blobs/<capture_id>.<ext>          # source (wearables plan)
~/.jarvis/captures/derived/<capture_id>/frames/*.jpg # TTL-governed extracted frames
~/.jarvis/captures/derived/<capture_id>/evidence.jsonl
```

---

### 7. Config getters (added to `app/config.py`, existing static-method style)

All read env vars with safe defaults, matching the `Config.vision_enabled()` pattern already present. Defaults are starting points to validate on real footage at build time.

```python
# --- video-understanding limits contract ---
@staticmethod
def video_local_only() -> bool:
    return os.environ.get("JARVIS_VIDEO_LOCAL_ONLY", "false").lower() in ("1","true","yes")

@staticmethod
def face_enrollment_enabled() -> bool:      # identity OFF by default
    return os.environ.get("JARVIS_FACE_ENROLL", "false").lower() in ("1","true","yes")

@staticmethod
def video_frame_retention_hours() -> int:
    return int(os.environ.get("JARVIS_VIDEO_FRAME_RETENTION_HOURS", "24"))

# quality gate
@staticmethod
def blur_var_min() -> float:   return float(os.environ.get("JARVIS_VIDEO_BLUR_VAR_MIN", "100.0"))
@staticmethod
def dark_luma() -> float:      return float(os.environ.get("JARVIS_VIDEO_DARK_LUMA", "40.0"))
@staticmethod
def min_short_side() -> int:   return int(os.environ.get("JARVIS_VIDEO_MIN_SHORT_SIDE", "240"))
@staticmethod
def min_usable_frame_ratio() -> float:
    return float(os.environ.get("JARVIS_VIDEO_MIN_USABLE_RATIO", "0.4"))

# confidence bands
@staticmethod
def det_conf_high() -> float:  return float(os.environ.get("JARVIS_VIDEO_DET_CONF_HIGH", "0.70"))
@staticmethod
def det_conf_low() -> float:   return float(os.environ.get("JARVIS_VIDEO_DET_CONF_LOW", "0.40"))
@staticmethod
def high_persistence_frames() -> int:
    return int(os.environ.get("JARVIS_VIDEO_HIGH_PERSIST_FRAMES", "5"))
```

---

### 8. Enforcement checklist (what the reviewer verifies)

The contract is only real if these are enforced by code, not by convention. Unit tests in `tests/test_video_contract.py` (headless, no models — same style as `tests/test_vision.py`):

1. `answer_envelope()` raises `ContractViolation` when `confidence != UNCERTAIN`, `refused is False`, and `evidence == []`. (No fact without provenance.)
2. A count claim whose value differs from the distinct-track-ID count is rejected/corrected; the VLM cannot raise a band. (Detector-authoritative.)
3. Any question classified as lipreading, emotion/intent/demographics, or identity-with-enrollment-off yields `refused=True` with the correct `RefusalReason`. (Non-goals refuse, not guess.)
4. A scene below `min_usable_frame_ratio` sets `degraded_footage=True` and caps `confidence` at `LOW`, with a non-null degraded disclaimer.
5. `video_local_only()` true ⇒ `cloud_frames_sent == 0` and `local_only == True`; if no local VLM, `CLOUD_BLOCKED_LOCAL_ONLY`.
6. Identity answer ⇒ non-null identity disclaimer regardless of band; face templates never appear in any cloud request payload.
7. Purge job removes `derived/<capture_id>/` after TTL while `video_analysis` + `video_evidence` rows persist and remain queryable.

**Bottom line (state it to the user, plainly):** Jarvis describes video by *measuring first and narrating second*. It counts and tracks with specialized models, reads text with OCR, transcribes speech from the audio track, and uses the VLM only to explain that evidence — always with a confidence band and provenance. It will not read lips, will not name people unless you enroll them, will not infer feelings or protected traits, will not pretend to be court-grade, and will tell you "I'm not sure" on bad footage instead of making something up.

**Key repo paths referenced:** `app/vision/analyzer.py` (existing image path, unchanged), `.../app/vision/video/contract.py` + `provenance.py` (new, this facet), `.../app/config.py` (new getters), `.../app/memory/sqlite_store.py` (new tables in `ensure_schema()`), `.../app/audio/stt.py::transcribe_bytes` (audio-track speech, avg-logprob confidence), `.../app/privacy/redaction.py::redact_pii` + `.../app/privacy/audit.py::log_audit_event` (cloud-text redaction + audit), `.../app/scheduler.py` (frame-purge job), `.../docker-compose.gpu.yml` (local VLM plane), `.../tests/test_video_contract.py` (new headless tests).

