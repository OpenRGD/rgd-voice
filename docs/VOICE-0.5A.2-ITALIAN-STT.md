# VOICE-0.5A.2 — Italian Speech Recognition Optimization

Status: **candidate, measurement-first, operator canary pending.** Branches from
main after VOICE-0.5A.1 (ccfb4a434e60bc97ecdd0777d59f0c84fe0d2bdd).

## A. Decision and boundary

Improve Italian recognition without sacrificing conversational responsiveness.
Voice Studio's existing local profiles already explicitly request Italian,
CPU/int8, no additional VAD filter and no previous-text conditioning. The
foreground ECHO canary still delegates model loading/transcription to a legacy
host-only script; its effective decoder parameters have not been independently
inspected. Do not call an experimental profile a measured legacy baseline.

This first wave adds **only an independent measurement tool** and offline
tests. It does not change Voice Studio, legacy VAD, microphone gain, Whisper
defaults, Piper/PCM, Visual Feedback, PERIPH, RI, Cognition, or robot movement.
No installation, cloud transfer, or runtime rollout is implied.

## B. Matched comparison

| Profile | Model | Language | Beam |
|---|---|---|---:|
| BASE-AUTO | base | automatic | 5 |
| BASE-IT-FAST | base | it | 1 |
| BASE-IT | base | it | 5 |
| SMALL-IT-FAST | small | it | 1 |
| SMALL-IT | small | it | 5 |

Eight fixed Italian prompts span conversational speech, accented words and
technical vocabulary. The operator reads each reference exactly and accepts
or retries the recording. Every decoder consumes the same eight accepted
WAV files; a new recording is not made for each model. We deliberately keep
the currently commissioned capture settings (VAD mode 2, gain 6x, gate 0.4%,
900 ms endpoint gap, etc.). Never infer a raw microphone level from the
already processed WAV; its RMS/peak/near-clipping statistics describe that
recorded signal only.

Each model is loaded serially from local files (CPU/int8); tokenizer must also
be local. No automatic download. Each profile warms up on the first sample;
warmup and model load are reported separately and excluded from timed scores.
Rotate the order of profiles within each model across cases. Model-group order
and host CPU/thermal conditions can still bias timing; repeat later if close.

Report corpus WER = total minimum word-level edits / total reference words.
Unicode NFC and casefold; punctuation separates words, accents retained;
numeric spellings are not equated. WER can exceed 100% (insertions). It is a
lexical, not a semantic metric. Report median/max warm latency, median real-time
factor, per-case edit counts, signal duration, peak, RMS and near-clipping.
Eight utterances from a single speaker are a pilot, not statistically
representative of Italian recognition generally.

## C. Run on the operator's audio host

Use the existing Voice virtualenv and an isolated checkout of this PR.
Stop other microphone capture/foreground VAD tests first; do not stop or
reconfigure unrelated services or Bluetooth. The conservative PulseAudio
source-output snapshot rejects an occupied capture session; it is NOT an
OS-level lease or a PERIPH replacement. Keep one logical microphone owner.

From the reviewed checkout and active dedicated Python environment:

    python -m unittest discover -s tests -q
    python -m rgd_voice_lab.benchmark_italian_stt --check

If the worktree already exists, inspect git status and its commit before
updating; do not overwrite local changes. Preflight performs no capture
or playback. A missing model or tokenizer stops the benchmark before capture.
Use the existing explicitly authorized Voice Studio model installation flow
if needed, then rerun the check. To test Base only, explicitly add
--models base; that does NOT complete the full five-profile matrix.

Once both models are READY:

    pactl list short sources
    read -r -p "Exact source name: " SOURCE
    read -r -p "Path to reviewed external VAD Python file: " VAD_FILE
    RGD_VOICE_LEGACY_VAD_FILE="$VAD_FILE" RGD_VOICE_VISUAL_FEEDBACK=0 \
      python -m rgd_voice_lab.benchmark_italian_stt --record --source "$SOURCE"

The legacy VAD is explicitly selected local Python code, not automatically
installed or discovered. It is not required for the fixed-window gain
benchmark or the Voice Studio UI. See VOICE-UNIVERSAL-01A.

This command asks the operator to type SI to authorize a finite session.
Follow each prompt: press Enter to record, read exactly, then accept with Enter
or retry with r. q or Ctrl+C aborts. No synthetic voice playback. The original
capture owner is reused sequentially. The session uses a private temporary
directory, normally removed on success, exception or Ctrl+C. An abrupt process
kill/host failure can leave temporary files; do not assume secure erasure.
No report file is created automatically; no audio, provider key or
transcription is uploaded or written to Git. Default stdout includes fixed
reference prompts and derived counts/timings, not recognized text. Optional
--show-text is explicitly local and should not be pasted into shared logs
without reviewing it. Do not speak personal or ambient conversation.

## D. Acceptance and follow-up

1. Offline metrics, format validation, decoder parameters, local model
   preflight, no-device default and one-owner guard pass on Python 3.10/3.12.
2. Operator completes the real microphone benchmark on all eight prompts.
   Compare BASE-AUTO/BASE-IT for language, FAST/normal for beam, Base/Small
   for model capacity. Do not select automatically on a single small corpus.
3. Review any low-signal or near-clipped WAV and per-case errors. If indicated,
   perform a separate gain sweep under controlled distance/noise (changing gain
   before/during a new capture is not the same as a matched decoder comparison).
4. Inspect the legacy host script's actual STT options before choosing an
   explicit opt-in decoder profile for the foreground ECHO integration. Preserve
   the existing legacy default until an operator-approved A/B regression.
5. Validate accuracy/latency on an independent held-out phrase set, then
   the three-turn VAD/STT/TTS/Visual canary with progressive PCM. Maintain
   full-WAV default and pre-first-PCM fallback. Keep AEC/full duplex and
   source-owner/RI privacy work separate.

No physical WER/latency result or winning model is claimed by this PR.
