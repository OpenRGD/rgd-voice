# VOICE-DUPLEX-01A — Simultaneous Audio I/O & Acoustic Echo Reference

Status: source-only laboratory candidate, stacked on #14, physical host
qualification pending. See roadmap #13 and the [dated experimental record](experiments/VOICE-DUPLEX-01A-2026-12-30.md) (including blocked and unsuccessful trials). No conversational full-duplex,
barge-in, AEC quality acceptance, installation/activation or physical authority.

## Reuse the host's DSP, not a second Voice audio stack

PipeWire's Pulse-compatible module-echo-cancel and PulseAudio's
module-echo-cancel expose an echo-filtered virtual source and a paired
virtual playback sink. Use both. Playing directly to the hardware sink
while recording from the filter does not provide the intended far-end
reference. Do not select a monitor as the speech microphone.

References:
- https://docs.pipewire.org/page_pulse_module_echo_cancel.html
- https://docs.pipewire.org/page_module_echo_cancel.html
- https://www.freedesktop.org/projects/pulseaudio/Documentation/User/Modules/
- https://manpages.debian.org/bookworm/pulseaudio-utils/parecord.1.en.html

The independent observation in this laboratory is the actual selected
master sink's monitor source (reported by the audio server), NOT the
AEC internal DSP reference, acoustic loudspeaker measurement or authenticated
peripheral identity. The reference is captured locally only during the test.
Actual AEC-master source/output route must also be observed; if the host's
Pulse compatibility interface does not expose attributable native filter
streams, the AEC comparison is HOLD, not an inference from names. Use that
host's native graph evidence in the next targeted follow-up if necessary.

## Run on a real host

Use the reviewed checkout, the existing dedicated Voice Python environment,
and a previously installed local Piper model. Close all other recording
and playback applications/tests (including the foreground Voice server).
Do not use a virtual assistant route or a monitor as the physical microphone.
Keep room, distance, speaker volume, microphone gain and Bluetooth profile
constant. Normal comfortable volume only. No robot motion required.

    python -m rgd_voice_lab.duplex_probe --check

This is inventory only, using the current user's local Pulse-compatible
Unix socket and pactl JSON. It prints exact source/sink names, server
version, defaults, monitor relation, stream counts and existing AEC count.
Each visible stream is reported with its server index, route, application,
module (if attributable) and corked state. With both explicit endpoints
the report distinguishes selected microphone/output/monitor routes from
other unverified routes or unknown targets. It never treats a virtual
name or corked state as proof of acoustic isolation. The strict isolated
lab guard remains intentional; this is not a requirement for normal Voice
Studio or a future full-duplex runtime. Resolve conflicting streams
externally with operator consent; no automatic stop/unload of foreign
services or host-specific exceptions. Production coexistence and native
graph/ownership qualification belong to the subsequent reviewed audio
routing/PERIPH work.
Module identity is read from the numeric short text inventory, because
some versions of pactl omit module IDs in JSON. The tab-delimited short
inventory may contain literal multiline native PipeWire configurations;
record framing preserves those arguments and separates the optional
usage counter from module arguments. Decimal-string stream owner IDs
are normalized to numeric IDs at the transport boundary.
Module ownership still requires exact matching arguments and route.
The PCM metrics include half-second RMS, signed mean and near-rail
sample counts. Each trial starts the existing parecord streams in raw
PCM16 mode, retaining the same open streams through playback. Before
starting the player, require at least two seconds of complete captured
samples and two consecutive complete half-second windows per stream:
no near-rail samples, absolute signed mean <=1% FS, microphone RMS <=10%
FS and monitor RMS <=0.05% FS. These are explicit provisional quiet-lab
readiness thresholds, not a universal speech detector. Timeout after
eight seconds of startup polling without readiness: no playback; print
observed startup metrics. Use only a boundary decided before playback,
never trim retrospectively. Report startup separately, retain full-capture
aggregate metrics and evaluate all operational samples after the boundary
(including partial-window tails); operational clipping still fails the
comparison. This is measured initialization, not a calibrated acoustic
clock or proof of real microphone sensitivity. Both streams retain their
own sample offsets; native timing alignment remains unqualified.
A missing tool/socket/required field is HOLD; no packages are installed.

    read -r -p "Exact physical microphone source: " SOURCE
    read -r -p "Exact physical speaker sink: " SINK
    python -m rgd_voice_lab.duplex_probe --check --source "$SOURCE" --sink "$SINK"
    python -m rgd_voice_lab.duplex_probe --run --source "$SOURCE" --sink "$SINK" --compare-aec

Read the consent prompt. Remain silent throughout both playback-only
trials; no bystanders or other media. If only raw overlap is wanted, omit
--compare-aec. A different already-installed Piper model can be explicitly
selected via --model. No cloud calls, STT, microphone capture before SI,
or external upload. One local sample generated once, attenuated only if
its PCM16 peak exceeds 50% full scale (~ -6 dBFS), keeping sample rate,
length and the original synthesis file unchanged. Report the original
peak/near-rail percentage, applied attenuation and playback SHA256.
Both sequential trials use the same attenuated WAV. Attenuation provides
headroom but cannot repair clipping already present in the generated
waveform or guarantee the downstream monitor will not clip. No Voice
data/profile/model or host mixer changes.

--compare-aec expressly authorizes loading one temporary WebRTC module with
unique names and exact master endpoints, then unloading the exact module.
No set-default, volume adjustment, persistent PipeWire/Pulse config, sudo,
service restart, other module unload or Bluetooth profile activation.
The audio server may apply its own default/mixer policies: the probe checks
defaults and observable master levels, refuses changed/unknown evidence
and does not automatically rewrite user settings. Server-side automatic
changes or an unobservable native stream are a possible real-host blocker.

The probe stops/reaps its own recorders/player and removes temporary WAVs on
normal completion or handled failure. It checks the module's unique arguments
before unloading it. No promise of cleanup after SIGKILL, host crash, server
loss, or a failed identity check. If cleanup is not confirmed, inspect
pactl list modules and the exact printed AEC CREATE/AEC MODULE details
before unloading only that matching module ID; compare defaults and
mixer values with the preflight. Do not unload all echo-cancel modules,
reset the sound server or delete any other user's audio data.

## Evidence and limits

- RAW and AEC: one selected mic (raw or filter output) and the selected
  master sink's monitor, both recorded as PCM16/16 kHz mono during real
  playback. Two or more non-corked overlap observations with actual
  stream IDs/routes and live processes, capture continuity and stable
  endpoint indexes. Stop on visible unrelated streams or route changes.
- AEC: module arguments and observed filter-owned master capture/playback
  streams. No fallback to a different device. Point-in-time sequential
  graph observations, not atomic shared clock, PERIPH resource lease,
  guarantee against hidden native streams, or physical identity proof.
- Report duration, peak, RMS, near-clipping, startup readiness and full
  capture aggregates, post-readiness mic-to-digital-monitor RMS ratio,
  observed master mixer levels. Only report exploratory residual reduction
  if both trials have verified pre-playback readiness, comparable
  operational durations, monitor level within 3 dB, observed stable
  master mixer, no operational microphone clipping, and observed AEC master
  route. Startup saturation remains reported, never called a clean
  full-window result.
  The threshold and two overlap observations are provisional test choices,
  not accuracy guarantees. Post-readiness window ratio is NOT ERLE or
  calibrated acoustic echo loss; independent capture windows are not sample-aligned,
  noise suppression/AGC can affect levels, and residual reduction alone
  could also mean unwanted speech suppression. No automatic AEC selection.
  If the reference is below the RMS threshold, near clipping, or the
  capture durations are incompatible, emit the complete trial metrics
  and specific failure reason before HOLD. Do not waive the signal gate
  or proceed to AEC from a failed raw reference.
- Operator confirms hearing the same sample both times; no proof of actual
  acoustic onset/stop from process, PCM monitor or module status.
- Stdout metrics only, no recorded audio or transcript retained/uploaded by
  default. Temporary data may remain after abrupt host/process failure.
  No Visual lifecycle or conversational state claims from this probe.

## Exit criteria

Offline tests validate endpoint/monitor relation, route mismatch/busy rejection,
owned module cleanup, waveform metrics, gating, no capture on check/refusal.
Then a real Fedora and Ubuntu run must demonstrate raw overlap, selected
digital reference and actual AEC master route with comparable windows and
verified cleanup. If Pulse cannot expose the master route, qualify its
native graph, not a fabricated report. Record actual acoustic observation
and no changes to existing Voice configuration. Results are not transferable
between hardware pairs (especially Bluetooth).

01B: evaluate far-end-only echo rejection and near-end speech during playback
on the selected pair, independently measured retention/WER and false
activation, streaming cancellation/drain and session fencing; actual
barge-in latency and double-talk are still pending. 01C: integrate the existing
Cognition turn path, not another cognitive engine. PERIPH owns production
device identity, discovery, authorization and lifecycle.
