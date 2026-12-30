# VOICE-PREVIEW-01A — One-click audible preview

Status: Draft, stacked on #12 host-neutral source. No deployment, no claim of
measured acoustic improvement, no new model, SDK or audio backend.

## Operator experience

- Lab: **Ascolta subito** speaks the entered text with the selected model,
  voice and controls, on the saved host speaker. **Genera WAV** preserves
  the existing explicit file workflow and playback controls.
- Model catalogue: ready TTS cards have an Ascolta action. A Piper model
  identifies its voice; a cloud model needs an already chosen matching
  voice or a selection in the lab. No arbitrary paid voice selection.
- Voice library: ready voice cards speak immediately using a short sample
  in that language, no secondary play click. Shared voices that are not
  usable by the account retain their existing admission/add flow.
- No new stored clip for audible-only previews. Existing saved profiles,
  generated WAVs, credentials and model weights are not modified.

## One audio path, measured honestly

POST /api/preview reuses strict local Host/Origin checks and the existing
JSON/setup header. Validate TTS/voice/text/controls, require explicit cloud
consent and the saved enumerated sink before generation. No device fallback.
One non-queued process-local slot shared with existing lab operations;
ordinary server playback uses the same slot. It does not own external
processes or browser-native playback, and is not a PERIPH lease.

For Piper, reuse progressive_audio.speak, resident PiperEngine and bounded
pacat queue from #7/#6. The first complete sentence can be written while
another is being synthesized. This is sentence-chunk streaming, not token
audio streaming. Keep the existing pre-first-PCM fallback to full WAV for
unsupported API, local effects or raw player unavailability; never replay
after partial PCM. Existing full-WAV synth/play supports cloud providers
with the same consent and cost ledger. No automatic cloud or new cloud
streaming implementation. Local progressive success is accounted once.
Temporary WAVs are cleaned on completion/handled errors (abrupt host/process
failure may leave temp files).

The HTTP call completes after playback. Report first produced PCM and first
write to player for progressive mode; full WAV reports request-to-playback
invocation instead. Neither equals time to audible sound. Browser-native
audio lifecycle remains a separate already-existing #4 concern. No Stop or
duplex claims in this increment; cancellation during inference/drain,
ownership and echo reference require the follow-up duplex work. Existing
Piper worker cancellation/timeout limitations remain.

## Physical acceptance (Fedora, then N150)

On the reviewed revision, run the existing unittest suite, stop only the
foreground Voice process, and launch the same host-local environment.
Save explicit speaker. Test direct play from all three surfaces with
installed local model(s), compare two-sentence cold/warm preview and full
WAV, observe complete words and timing. Try speed/pitch requiring WAV, an
unavailable sink, an overlapping preview, and a declined cloud confirmation.
No model download or cloud request solely for acceptance. If a cloud model
is deliberately tested, record provider mode and cost separately.

## January follow-up — full-duplex P01

See canonical issue #13. Streaming output alone is not full-duplex. Qualify
simultaneous input and output on the real device pair, echo-reference/AEC
(or measured equivalent isolation), double-talk and intentional barge-in.
Reuse existing provider/PCM contracts and owner boundaries; COG cancels its
own generation and Voice its own playback. Do not equate server-side
timestamps with acoustic onset or stop. Keep one bounded session/turn owner
with cancellation fencing and no automatic capture outside an explicitly
started conversation. Compare Piper progressive and a genuine streaming
cloud provider only with explicit consent and matched measurements.
