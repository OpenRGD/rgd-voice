# VOICE-0.5A.2C — Audio Gain & Signal Characterization

Status: source-only laboratory candidate, physical acceptance pending. Stacked on
Voice #10 at 5e8a1ceeb433227d437a0db00c0e2c2c155e2555. No runtime default
changes, no provider calls, no PERIPH/Visual/Console changes.

## Motivation and prior evidence

The earlier matched VAD captures compared five decoder profiles, with the
legacy software multiplier 6x applied **before** the saved WAV. The second
physical run (microphone moved out from behind the monitor) produced BASE-IT
3/55 WER errors (5.45%), warm median 1.212 s; SMALL-IT also 3/55, median 3.282 s.
The earlier run has one operator-reported incorrect spoken reference (case 02);
the resulting 7-case exploratory WER is 5/48 Base IT vs 0/48 Small IT. Do not
silently replace or discard its original 8-case scores. These observations
justify a controlled BASE-IT gain comparison, not a causal acoustic conclusion.

## Matched experiment

- Use the existing Voice PCM capture implementation, explicitly selected
  PulseAudio source, 16 kHz mono signed PCM16. No legacy VAD or software gain
  during capture. "1x" means the PCM returned by the host audio stack, not an
  analog or hardware-calibrated measurement. Host mixer/resampling/AGC may
  already affect the PCM; leave those unchanged.
- Two 4-second ambient quiet windows, before and after the eight existing fixed
  prompts. Capture each prompt in a 7-second window (including silence). Read
  the literal prompt once; reject misread/cut-off recordings before inference.
  Do not repeat the preceding sentence when prompt 02 asks a question.
- Apply 1, 3, 6, 9, 12, 18, 24x independently to each original window using
  deterministic integer PCM16 saturation, never cascade gains. One unscored
  6x warm-up, one local resident Base model, CPU INT8, it/beam5, no internal
  VAD or previous-text conditioning, rotate gain order per case. 56 scored
  transcriptions. Count saturation before limiting as well as near-rail PCM.
- Whole-window peak/RMS and separately measured quiet-window RMS are reported
  at every gain. The RMS window-to-noise ratio is a descriptive proxy, NOT a
  calibrated SNR: the speech window contains silence and the noise was
  recorded separately. A uniform digital multiplier does not improve linear
  SNR; clipping/quantization or model preprocessing can change results.
- Corpus lexical WER (existing tokenizer) and CER (same normalization,
  excluding spaces), per-case edit counts, full warm decoding latency and RTF.
  RTF is relative to the fixed audio window, not the voiced duration. Segment
  avg_logprob mean, max no_speech_prob and max compression_ratio are diagnostic,
  not calibrated confidence or safe fallback decisions. Missing values are n/a.
- No comparison of these absolute latencies with the previous VAD-trimmed
  benchmark as if the inputs were identical. The old 6x profile and the new
  6x profile apply gain at different stages. VAD effectiveness is not measured
  in this wave.

## Paky-01 operator runbook

Use the existing voice virtualenv. Stop other active audio capture/playback
tests before starting; the read-only source-output guard is not a resource
lease. No reinstall, no systemd changes. Keep the microphone at its new position
and the distance, direction, room conditions and mixer constant.

    PY="$HOME/openrgd/rgd-voice-paky01-smoke-v0.1/.venv/bin/python"
    "$PY" -m rgd_voice_lab.benchmark_audio_gain --check
    pactl list short sources

Select the exact already enumerated physical microphone, not a monitor source.
The current known BC-Master example (instance-specific operator input only):

    SOURCE='alsa_input.usb-BC_Master_1610USB_BC_Master_1610USB_BC_Master_1610USB-00.mono-fallback'
    RGD_VOICE_VISUAL_FEEDBACK=0 "$PY" -m rgd_voice_lab.benchmark_audio_gain --record --source "$SOURCE"

The default report never prints transcript text. Optional --show-text displays
the actual recognized text locally for the fixed corpus; review before sharing
the output. No automatic uploads or persistent report storage. Explicit SI
consent and interactive terminal are required. The temporary directory is
private and automatically cleaned on normal exit and handled exceptions;
SIGKILL/power failure can leave temporary WAVs, which must be deleted locally.
Never use personal speech for this experiment.

## Acceptance and interpretation

1. Offline regression CI and local preflight pass. One explicit source, no
   automatic device fallback, no network/Visual/RI or runtime modifications.
2. Eight accepted captures and two quiet windows; same 55 reference words and
   same input duration per gain, 56 scored decoding calls. No incomplete corpus.
3. Identify raw PCM rail samples, clipping risk for all gains, before/after
   noise drift, WER/CER, warm latency and per-case differences. Do not pick a
   clipped/near-rail gain as the runtime candidate. If the original is already
   clipped, gain cannot restore it; investigate acquisition instead.
4. Repeat on a second matched session before any recommendation becomes a
   runtime change. Favor a non-clipped profile with consistent WER/CER and
   headroom, not the loudest signal. This is exploratory (single speaker,
   repeated eight prompts). No automatic gain choice or thresholds promoted.
5. Subsequent 0.5A.2D may test normalization; a separate VAD replay study is
   needed before moving any gain change into the real acquisition pipeline.
   Keep ElevenLabs for a separate explicitly consented cloud comparison.

PERIPH owns discovery, identity, authorization and lifecycle; this experiment
is transitional lab reuse only. It adds no competing hardware registry, device
driver, authority, fallback selection or acquisition service.
