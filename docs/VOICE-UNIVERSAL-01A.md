# VOICE-UNIVERSAL-01A — Host-neutral Voice Lab

Status: source candidate, stacked on the matched gain experiment #11,
not a new stable release or automatic deployment.

## Scope

Remove pilot-specific defaults from the active package, browser, API,
profile file selector, optional Visual transport, and benchmark entry points.
Preserve existing provider adapters, model catalog, authorization and loopback
boundaries, manual device preferences, local model cache and historical Git
evidence. No PERIPH/Console/Manager runtime integration, no robot actuation.

## Host configuration

| Option | Default / semantics |
|---|---|
| RGD_VOICE_INSTANCE_ID | local-host; lower-case ASCII letters, digits and hyphens, 1–64 chars, local operator label only |
| RGD_VOICE_LAB_DATA | existing per-user data directory; models, clips, preferences.json and profiles |
| RGD_VOICE_VISUAL_FEEDBACK | off unless explicitly set to 1 |
| RGD_VOICE_VISUAL_SOCKET | unset; explicit absolute private same-UID Unix socket directly in XDG_RUNTIME_DIR (or /run/user/<uid>) |
| RGD_VOICE_LEGACY_VAD_FILE | unset; optional trusted operator-reviewed local Python adapter for legacy VAD experiments |
| PIPER_VOICE_PATH | optional existing compatibility override for Paola Medium; no hardcoded host fallback |

Discovery still uses the host PulseAudio-compatible server. It enumerates
real endpoints; the user saves exact names in Audio Devices. A missing,
unselected or disconnected endpoint cannot fall back to the first device,
the OS default or another vendor. The browser lists the names as returned
by the host. A hardware endpoint's availability is not identity, ownership,
permission or evidence of acoustic output. PERIPH remains the future owner
of those contracts. No parallel peripheral registry is introduced.

The configured profile scope is reported by the backend and displayed in
the UI, together with the actual host name. A POST cannot choose another
profile ID. No RGD identity is inferred from host name, label or profile.
This is one local operator lab, not a multi-tenant identity service.
Endpoint settings belong to its data directory, not an authenticated robot
binding; operators wanting independent simultaneous contexts need separate
data directories and independently authorized device ownership.

## Existing installations (no destructive migration)

Stop only the foreground Voice process before switching to the reviewed
checkout. Keep the existing Python environment and local data/config paths.
No pip reinstall or model download is needed merely for this change.

    python -m unittest discover -s tests -v
    RGD_VOICE_VISUAL_FEEDBACK=0 python server.py --port 8765

On a new host the default is local-host. If the operator has an existing
named voice profile, set RGD_VOICE_INSTANCE_ID to the exact original profile
ID (inspect the local profiles folder yourself; do not upload its contents).
This keeps the existing filename and schema. An old profile is not silently
copied or renamed; a different context must save its own profile. The existing
preferences.json is unchanged. If a selected endpoint is gone, reselect it.
For a previously external Paola model, set PIPER_VOICE_PATH to its explicitly
reviewed existing .onnx path (with its .json sidecar) or install it normally.
No saved model, audio, provider key or preference file is deleted.

For optional Visual on a previously commissioned host, set the exact approved
private socket path in RGD_VOICE_VISUAL_SOCKET and set
RGD_VOICE_VISUAL_FEEDBACK=1. Use the same environment for the read-only monitor:
python scripts/voice_visual_monitor.py. No BLE access from Voice. A missing
or unapproved socket cannot authorize any transport. Existing logical events
and schema are unchanged. The progressive laboratory metric previously named
after a specific speaker is now physical_audio_observed=false.

## Legacy VAD (optional)

Voice Studio and the matched gain laboratory do not require external legacy
files. For the older VAD experiments, select a trusted, locally reviewed
Python file explicitly via RGD_VOICE_LEGACY_VAD_FILE. This executes the
operator's code in the Voice process; do not use untrusted files. It is an
unqualified compatibility path and not a universal discovery implementation.
The bridge never invokes the old resolver or Bluetooth profile activation.
Check explicit source and sink without importing the external adapter:

    python -m rgd_voice_lab.legacy_vad_studio --check --source "$SOURCE" --sink "$SINK"

A real ECHO test additionally requires the explicitly configured legacy file
and saved output profile. The historical root script is only a deprecated
alias to the generic bridge; it no longer assumes the original host.
Existing prior canary reports/commands remain labeled historical evidence.
No live physical acceptance is claimed for the rewritten legacy path.

## Acceptance

- CI Python 3.10/3.12; active package has no pilot-specific device or identity
  literals, private socket transport, invalid scope and no-device-fallback tests.
- Browser on Fedora: actual host label, two discovered inputs/outputs, blank
  choice on a clean profile, preserved saved selections, unavailable selection
  cannot capture, save a local voice, local STT and TTS, no cloud unless confirmed.
- Previously commissioned host: explicitly restore named profile and configured
  Visual socket, verify real capture/playback and visible LED separately.
- Source-only until actual results reviewed. Historical docs, archive manifest
  and old commit history are preserved; no force-push or history rewrite.
