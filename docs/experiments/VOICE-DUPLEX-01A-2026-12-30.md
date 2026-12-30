# VOICE-DUPLEX-01A — Experimental record, 2026-12-30

**Status: first complete Fedora post-readiness comparison observed; cross-host
qualification and conversational full-duplex remain HOLD.**
[Draft PR #15](https://github.com/OpenRGD/rgd-voice/pull/15) ·
[Roadmap #13](https://github.com/OpenRGD/rgd-voice/issues/13) ·
[Method and runbook](../VOICE-DUPLEX-01A.md).

This is a research record, not a release, a general AEC performance claim or an
admission of a runtime peripheral. Retain unfavorable, aborted and invalid runs
alongside favorable observations. The scope is the sequence of reported
VOICE-DUPLEX-01A attempts available in the operator conversation on this date;
unknown runs or missing data are not reconstructed.

## 1. Question and apparatus

Can an explicitly selected local input/output pair sustain simultaneous capture
and playback, with observable far-end digital reference, an attributable
WebRTC echo-cancel route and a comparable post-initialization signal?

- Test host: Fedora workstation, Ryzen HD Audio Controller Analog Stereo.
  Pulse-compatible server reported **PipeWire 1.6.8**, server version 15.0.0.
  This is not a Paky-01 N150 measurement.
- Explicit master input: `alsa_input.pci-0000_63_00.6.analog-stereo`.
  Master output: `alsa_output.pci-0000_63_00.6.analog-stereo`.
  The output's monitor source was independently enumerated by the server.
  These are historical observations, never runtime defaults.
- Local Piper `piper:it_IT-serena-medium`, the probe's default; fixed Italian
  synthetic speech, no STT, LLM or cloud call, no motion. Operator asked to
  remain silent; independent room recording and speaker/mic distance unavailable.
- Captures: signed PCM16 mono at 16 kHz; actual player/recorders with route and
  process observations. Early runs used WAV files; R04 used continuous raw PCM.
  Hardware/driver gain and native processing are not independently calibrated.
- RAW then AEC within each run; same generated playback sample within a run,
  not across separate Piper generations. Unique sample hashes below.
- All results are from operator-provided stdout / diagnostic excerpts, not
  independent lab measurements or signed hardware receipts. Audio samples were
  temporary; no original waveform is available for retrospective analysis.

## 2. Chronological attempt register

A blocked preflight, software regression or diagnostic-only session is not an
acoustic trial. The local test counts below are offline synthetic regressions
run on the workstation, not physical measurements. No data are silently
discarded. IDs are assigned for this report, in observed order.

| ID | Tested source / mode | Observation and outcome | Disposition |
|---|---|---|---|
| P00 | [26d0f50](https://github.com/OpenRGD/rgd-voice/commit/26d0f504d5445ec168f68a581dfd664819e85995), initial acoustic preflight | HOLD: existing audio stream. Actual graph showed a null-sink / remap-source chain with no visible physical-device link: the obsolete assistant-audio service. No test capture or AEC load. | The lab's global isolation guard was conservative. Host legacy service retired separately; not a new Voice dependency or a proof that every virtual route is isolated. |
| S01 | [f35f623](https://github.com/OpenRGD/rgd-voice/commit/f35f6235716f2668053e8797c4367f2aafb58e8e), offline tests | 14 tests, 1 error: `inventory()` shadowed source/sink parameters with row dictionaries, raising invalid endpoint name. | Software regression; no physical result. Fixed without weakening validation in 9c936d5. |
| R01 | [9c936d5](https://github.com/OpenRGD/rgd-voice/commit/9c936d550c52ee89939850d5855be31ddd534031), 15/15 local tests | 55 RAW simultaneous observations, 10 s captures, valid digital reference but clipped microphone. AEC load succeeded, then HOLD: `ID del modulo temporaneo non verificato`. No AEC comparison. | Preserve RAW evidence; fix missing module ID in JSON representation. Cleanup not verified by that run. |
| R02 | [e93dfb6](https://github.com/OpenRGD/rgd-voice/commit/e93dfb6074b2a2a07b7b08b4172ee7ffc325770f), 19/19 local tests | RAW capture started, then HOLD: `Riferimento digitale assente o saturo`. No numeric trial report, no new AEC load observed. | Cannot distinguish absent from saturated reference from this output. Add full failure report and source headroom. |
| R03 | [94c587a](https://github.com/OpenRGD/rgd-voice/commit/94c587a9e5435cdb7c64e81d0e038cf7d5491ac0), 21/21 local tests | 55 RAW overlap observations; attenuated sample and valid monitor, microphone saturated during startup. AEC load succeeded, then HOLD: `ID modulo testuale non valido o duplicato`. | Actual short inventory contained literal multiline native PipeWire configurations, not evidence of duplicate module IDs. Existing filter remained loaded. Preserve evidence and fix framing. |
| D01 | [c3f5cf4](https://github.com/OpenRGD/rgd-voice/commit/c3f5cf42fea29fd64787f645a22cc59e7bd8a93b), 22/22 local tests and `--check` | Real inventory passed. Both internal AEC streams attributed to module 536870916 (capture 889 → input 82; playback 892 → output 81); consistent group and link group, both corked while idle; defaults physical and unchanged. | Confirms identity and idle routing on this host, not active overlap or AEC efficacy. Prior module removed by exact matching ID before R04; empty capture/playback lists observed. |
| R04 | [8438162](https://github.com/OpenRGD/rgd-voice/commit/84381627309d1a5c8be53d52109764f803a34848), 24/24 local tests | Both RAW and AEC pre-playback readiness passed; valid 10 s operational windows, 55/54 overlap observations, 54 active AEC master-route observations, automatic cleanup confirmed, comparison complete. | First complete exploratory post-readiness comparison on this host. See §§4–6 and original event payloads. |

The initial local software failure and all three incomplete acoustic runs remain
in the register. A HOLD is not an AEC failure unless AEC itself was actually
measured. Fixes address observed software/measurement limitations; they do not
retroactively qualify older runs. The local synthetic unit-test output includes
fake AEC create/cleanup messages; these are not counted as physical actions.

## 3. Earlier observations retained (R01–R03)

| Reported metric | R01 RAW | R02 RAW | R03 RAW |
|---|---:|---:|---:|
| Piper duration, s | 8.88 | 8.9 | 8.951292517 |
| Digital playback peak limit | none in revision | none in revision | 50% FS |
| Capture duration, s | 10 | not reported | 10 |
| Simultaneous observations | 55 | not reported | 55 |
| Microphone RMS, % FS | 26.441049 | not reported | 25.190053 |
| Microphone peak, % FS | 100 | not reported | 100 |
| Microphone near-rail samples, % | 4.918125 | not reported | 5.01625 |
| First 0.5 s mic RMS, % FS | 99.490160 | not reported | 99.994599 |
| Monitor RMS, % FS | 15.389259 | not reported | 8.052018 |
| Monitor peak, % FS | 99.511719 | not reported | 50.405884 |
| Monitor near-rail samples, % | 0 | not reported | 0 |
| First 0.5 s monitor RMS, % FS | 0 | not reported | 0 |
| Raw window mic/reference ratio, dB | 4.701220 | not reported | 9.906487 |

Reported sample SHA-256 (generated WAV in R01/R02, attenuated playback WAV in
R03):

- R01: `3ada52510b7b14963bf0332cba30b5397bb85d5b8097ad3416cbfda5125c8041`
- R02: `3c16c6a99117b26a9c10c1ae96228d37562d79f5cbb4a7aee234356f3cd26c32`
- R03: `c01cee1976da1f207033d00820eeb5a48660d2fa09f3c883cf48a067ac867058`

R03 microphone signed mean: -99.992106% FS at 0–0.5 s (99.9875% near rail);
-35.445284% FS at 0.5–1 s (0.3375% near rail). No near-rail samples in the
remaining reported half-second windows. The reference was silent for the
first second. R01 also exhibited startup saturation while the first monitor
window was silent. A capture-start/DC transient is supported; its physical
origin (hardware, driver, resampling, other processing) is not established.
Reducing source playback level fixes monitor headroom in R03; it does not
remove the startup anomaly. R01–R03 are not comparable AEC effectiveness
measurements and must not be averaged with R04.

## 4. R04 — first complete matched comparison

**Tested revision:** `84381627309d1a5c8be53d52109764f803a34848`.
Source log SHA-256: `1eb03089fb24597e1cf0c28bd849e995185c20a11e842a828f9f246d6c033c9b` (22907 bytes).
[Exact extracted JSON event payloads and cleanup outcome](VOICE-DUPLEX-01A-2026-12-30-R04.jsonl)
are stored as data, excluding terminal prompts, private host/user identifiers
and fake unit-test events. The original source hash records provenance; it
does not authenticate the measurement or recover the deleted audio.
Sample hash: `f86ad4860697dfe3e048634b74a0e7c188dbf02a6d06ff17532f9d682247fba7`.

Playback: 195072 frames, 22050 Hz, 8.846802721 s,
peak limited to 50% FS; attenuation -6.020334837 dB.
Original synthesized peak 99.996948242% FS, near-rail
0.001537894%; attenuation cannot reconstruct
previously clipped synthesis. Stable observed master mixer values in both
trials: microphone left/right 30802, speaker left/right 27525, neither muted.
These are Pulse volume values, not calibrated dB SPL.

| Metric | RAW | AEC |
|---|---:|---:|
| Startup polling elapsed, s | 4.013462 | 1.857596 |
| Startup captured duration, s | 4 | 2 |
| Pre-playback sample boundary (both streams) | 64000 frames | 32000 frames |
| Startup microphone RMS, % FS | 41.390145 | 0.287901 |
| Startup near-rail samples, % | 14.790625 | 0.000000 |
| Full mic capture duration, s | 14 | 12 |
| Full mic capture RMS, % FS | 22.639433 | 1.120878 |
| Full mic near-rail samples, % | 4.225893 | 0.000000 |
| Operational duration, s (both streams) | 10 | 10 |
| Operational mic RMS, % FS | 5.683648637 | 1.221091068 |
| Operational mic peak, % FS | 53.454590 | 27.197266 |
| Operational mic near-rail samples, % | 0 | 0 |
| Operational monitor RMS, % FS | 8.000427006 | 8.000425234 |
| Operational monitor peak, % FS | 51.095581 | 50.439453 |
| Operational monitor near-rail samples, % | 0 | 0 |
| Observations of concurrent capture/playback | 55 | 54 |
| Attributed active AEC master overlap observations | not applicable | 54 |
| Operational mic/reference RMS ratio, dB | -2.969718903 | -16.327300333 |

Polling elapsed starts after the route preflight, while capture duration starts
when the recorder acquired data; the two values are not interchangeable. The
AEC trial followed RAW, so its shorter apparent readiness time cannot establish
that AEC inherently shortens physical microphone initialization.

RAW startup half-second windows (speaker monitor RMS = 0 throughout startup):

| Window start, s | RMS, % FS | Signed mean, % FS | Near rail, % |
|---:|---:|---:|---:|
| 0.0 | 99.994599 | -99.992106 | 99.987500 |
| 0.5 | 60.432829 | -51.378881 | 18.337500 |
| 1.0 | 5.924941 | -5.063071 | 0.000000 |
| 1.5 | 2.451475 | -1.674609 | 0.000000 |
| 2.0 | 1.812911 | -0.833461 | 0.000000 |
| 2.5 | 1.704303 | -0.486790 | 0.000000 |
| 3.0 | 1.528941 | -0.325632 | 0.000000 |
| 3.5 | 2.112436 | -0.388943 | 0.000000 |

All four AEC startup windows had zero near-rail samples. Full startup and
operational half-second data are retained in the JSONL, not just the favorable
averages. The new readiness boundary was decided before playback from actual
sample windows (minimum 2 s, two consecutive complete clean quiet windows),
not retrospectively trimmed to obtain a positive result. RAW full capture
still contains startup clipping and is not reported as clean.

## 5. Interpretation and negative findings

The probe reported `comparable_windows=true`, `aec_quality_verified=false`,
`double_talk_tested=false`, and cleanup `endpoint rimossi; default invariati`.
Its completion line explicitly says acoustic quality and duplex conversation
are not accepted. The metric is a post-readiness-window residual RMS proxy:

```text
ratio(mode) = 20 log10(microphone_RMS(mode) / monitor_RMS(mode))
relative_residual_reduction = ratio(RAW) - ratio(AEC)
                             = 13.357581429975 dB
reference_level_change       = -0.0000019235748626438723 dB
```

The measured microphone RMS decreased by 78.516%
(approximately 4.655×
lower amplitude), with nearly unchanged monitor RMS and no operational
clipping. The observed attenuation is consistent with the intended AEC path;
it is **not calibrated ERLE, a statistical confidence interval, a measure of
human speech quality, or a claim that self-activation is eliminated**.
Independent capture clocks, AGC/noise suppression, sample onset, room noise
and the sequential order can influence this proxy. R04 is a single matched
pair on one host. The test did not verify near-end speech preservation,
double-talk, STT WER, interruption latency, independent acoustic onset/stop,
or operator hearing confirmation separately. No speech data retained to
reanalyze. This result is neither a Paky-01 N150 qualification nor a reason to
enable AEC automatically on all hosts.

Lessons from unfavorable runs:
- A quiet-host experimental policy is not the final product's coexistence
  policy. Resolve actual routing and ownership; never add a device-name
  exception or stop unrelated modules automatically.
- Treat endpoint identities and module inventory as versioned host interface
  data; JSON missing IDs and literal multiline text are real interoperability
  failures, not DSP failures. Confirm exact cleanup; module IDs can be reused.
- Preserve rejected trial metrics and distinguish no signal, clipping and
  incompatible windows. Use controlled source headroom instead of modifying
  host mixer settings.
- Qualify capture startup separately. Continuous capture avoids reopening at
  every conversational turn; it does not guarantee no transient after
  suspension, disconnect or other state change.

## 6. Gate status and next experiment

| Gate | Disposition |
|---|---|
| Selected Fedora raw concurrent capture/playback and digital reference | observed repeatedly |
| Native AEC module identity, master route and cleanup during R04 | observed |
| Post-readiness matched residual proxy (one pair) | PASS of probe comparison only |
| Repeated/counterbalanced cold/warm runs | not measured |
| Independent actual acoustic observation and near-end retention | not established |
| Paky-01 Ubuntu N150 actual microphone/output pair | not tested in this experiment |
| Double-talk / false activation / barge-in / COG integration | not tested |
| VOICE-DUPLEX-01A cross-host qualification | HOLD |
| VOICE-P01-READY full-duplex conversational acceptance | HOLD |

Do not make another software change solely to improve this proxy. Next use
the same reviewed implementation for the real N150 pair, repeat controlled
RAW/AEC trials (including order/cold-start controls when the method is
extended), then measure near-end-only, far-end-only and double-talk speech
retention with existing STT. Retain unsuccessful results. Avoid claiming
audible stop or real-time conversation from this probe. Existing roadmap
01B/01C governs cancellation and Cognition integration; no new parallel DSP,
PERIPH, or cognitive service.

## 7. Research record convention for later Voice experiments

For each meaningful experimental attempt, retain a short Markdown record in
`docs/experiments/` (or extend an existing relevant dated record), and link
the original reviewed revision / issue or PR. Record the hypothesis, apparatus
and explicit configuration, procedure, actual data and measurement scope,
status (PASS of stated gate / FAIL / HOLD / not tested), anomalies and next
decision. Keep machine-readable operator-supplied metrics if available and
safe to publish, with provenance and hashes. Distinguish observations from
interpretation, synthetic tests from physical measurements, and exploratory
analysis from acceptance. Preserve earlier records or append a new result;
never overwrite an unfavorable attempt with a successful one. Report
missing data explicitly. Use existing documentation and Git history, not
a parallel tracking platform. No personal speech/audio, secrets or private
terminal details in the public repository. Consent and temporary-data
policies remain unchanged.
