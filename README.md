# OpenRGD Voice — local-first audio laboratory

**Status: source candidate, not an installed or admitted Console module.**
Provider-agnostic speech input/output laboratory: faster-whisper, Piper,
OpenAI, ElevenLabs, Voice Studio, local output profiles and usage accounting.
No identity, cognition, Chronon, motor, CAN or firmware authority.

## Quick start (Linux host)

Use a dedicated Python environment (CI covers 3.10 and 3.12). Install the
reviewed optional provider packages in that environment; the project does not
automatically install model weights or providers. PulseAudio-compatible audio
tools (including PipeWire's PulseAudio compatibility), and optional FFmpeg,
must be available on the host.

    python -m pip install -e .
    python -m unittest discover -s tests -v
    RGD_VOICE_VISUAL_FEEDBACK=0 python server.py

Open http://127.0.0.1:8765. Select and save the exact enumerated microphone and
speaker in Audio Devices before recording or playing. A missing or disconnected
selection never falls back to another device. Install a model explicitly in
the catalog. Cloud inference always requires explicit confirmation.

Default scope is local-host. An operator can supply RGD_VOICE_INSTANCE_ID for
a different local output profile. This is a label, NOT a verified robot identity
or an authorization grant. Audio settings remain local to the configured data
directory. See [host-neutral configuration and migration](docs/VOICE-UNIVERSAL-01A.md).

The service binds loopback only. Do not expose it to LAN or through the Console
gateway without a reviewed authenticated bridge. Credentials stay outside the
repository (local .env, private permissions; not a vault). No model weights,
keys, recordings or instance configuration belong in Git.

## Owner boundaries

PERIPH owns future discovery, identity, permission and acquisition lifecycle.
Voice owns speech processing and audio selection; the present host inventory
is a transitional direct local lab, not a PERIPH lease. Console consumes
passive diagnostics until a reviewed authenticated bridge exists. Registry and
Manager own distribution/admission; no automatic registration or installation.
Visual Feedback remains an optional external owner, never a Voice BLE driver.

Historical benchmark reports, source archive hashes and prior canaries remain
in Git for evidence only. They are not setup instructions for a new host.
See [Italian README](README_IT.md).
