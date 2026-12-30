"""Opt-in local acoustic duplex probe. Not the conversational runtime.

Sequential raw/AEC trials use the same local Piper WAV. Each trial captures
one selected input and the actual hardware-sink monitor while a real player
runs. Never interpret a module name, monitor or process as acoustic proof.
"""
from __future__ import annotations

import argparse
from array import array
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid
import wave

from . import core, piper_engine

RATE = 16000
MAX_SECONDS = 40
STARTUP_MIN_FRAMES = 2 * RATE
STARTUP_WINDOW_FRAMES = RATE // 2
STARTUP_TIMEOUT_SECONDS = 8.0
STARTUP_DC_LIMIT_PCT = 1.0
STARTUP_MIC_RMS_LIMIT_PCT = 10.0
STARTUP_REFERENCE_RMS_LIMIT_PCT = .05
SAMPLE_PEAK_LIMIT = 16384  # ~ -6 dBFS, attenuation only in the laboratory.
TEXT = ("Questa è una prova di ascolto. Il sistema riproduce una frase "
        "mentre il microfono resta attivo. Stiamo misurando il ritorno "
        "acustico senza inviare dati a servizi esterni.")
DEVICE_RE = re.compile(r"[A-Za-z0-9_.:-]{1,255}\Z")


def endpoint_name(value):
    if not isinstance(value, str) or not DEVICE_RE.fullmatch(value) or value.startswith("@"):
        raise ValueError("Nome endpoint esplicito non valido")
    return value


def pulse_index(value):
    """Decode a Pulse uint32 object index, excluding PA_INVALID_INDEX."""
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,10}", value):
        value = int(value)
    if type(value) is int and 0 <= value < 0xFFFFFFFF:
        return value
    return None


def parse_modules(raw):
    """Read tab-framed pactl records, including native multiline arguments.

    pactl emits index, name, argument and usage counter (possibly empty).
    PipeWire native module configuration can contain literal newlines.
    Never interpret an indented configuration line as a module ID.
    """
    header = re.compile(r"([0-9]{1,10})\t([A-Za-z0-9_.-]+)(?:\t(.*))?\Z")
    rows, seen = [], set()
    current = None
    argument_lines = []

    def finish():
        if current is None:
            return
        argument = "\n".join(argument_lines)
        # The final field is the optional usage counter, not a module arg.
        if "\t" in argument:
            head, tail = argument.rsplit("\t", 1)
            if not tail or re.fullmatch(r"[0-9]+", tail):
                argument = head
        argument = argument.strip()
        # Native SPA-JSON configurations are brace-delimited; an
        # unterminated multiline record cannot establish identity.
        if len(argument_lines) > 1 and not (
                argument.startswith("{") and argument.endswith("}")):
            raise RuntimeError("Argomenti multilinea del modulo incompleti")
        rows.append({**current, "argument": argument})

    for line in raw.splitlines():
        match = header.fullmatch(line)
        if match:
            finish()
            index = pulse_index(match.group(1))
            if index is None or index in seen:
                raise RuntimeError("ID modulo testuale non valido o duplicato")
            seen.add(index)
            current = {"index": index, "name": match.group(2)}
            argument_lines = [match.group(3) or ""]
        elif current is not None and argument_lines[0].lstrip().startswith("{") and (
                not line.strip() or line[0].isspace() or line.startswith("}")):
            argument_lines.append(line)
        elif not line.strip():
            continue
        else:
            raise RuntimeError("Inventario moduli testuale non valido")
    finish()
    return rows


class Pulse:
    """Only the current local user's Pulse-compatible socket; no remote audio."""
    def __init__(self):
        runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
        path = runtime / "pulse" / "native"
        meta = path.stat()
        if not stat.S_ISSOCK(meta.st_mode) or meta.st_uid != os.getuid():
            raise RuntimeError("Socket audio locale non verificato")
        for tool in ("pactl", "parecord", "paplay"):
            if not shutil.which(tool):
                raise RuntimeError(f"Strumento mancante: {tool}")
        self.env = {**os.environ, "PULSE_SERVER": f"unix:{path}", "LC_ALL": "C"}

    def command(self, *args, timeout=3):
        result = subprocess.run(["pactl", *args], env=self.env, check=True,
                                capture_output=True, text=True, timeout=timeout)
        return result.stdout.strip()

    def listing(self, kind):
        if kind not in ("sources", "sinks", "source-outputs", "sink-inputs", "modules"):
            raise ValueError("Inventario non ammesso")
        if kind == "modules":
            # PulseAudio pactl 17 omits index in BOTH module JSON variants;
            # the same client can talk to PipeWire. Never infer ID by order.
            return parse_modules(self.command("list", "short", "modules"))
        result = json.loads(self.command("--format=json", "list", kind))
        if not isinstance(result, list) or not all(isinstance(x, dict) for x in result):
            raise RuntimeError("Inventario audio JSON non supportato")
        for row in result:
            # The JSON client also serializes owner_module as a decimal
            # string (or null); normalize once at the transport boundary.
            if "owner_module" in row:
                row["owner_module"] = pulse_index(row["owner_module"])
        return result

    def defaults(self):
        return (self.command("get-default-source"), self.command("get-default-sink"))

    def spawn(self, argv):
        return subprocess.Popen(argv, env=self.env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)


def named(rows, name):
    endpoint_name(name)
    hits = [r for r in rows if r.get("name") == name]
    if len(hits) != 1 or type(hits[0].get("index")) is not int:
        raise RuntimeError(f"Endpoint assente o ambiguo: {name}")
    return hits[0]


def monitor_name(sink, sources):
    """Use the server's actual sink->monitor relation, not a guessed suffix."""
    value = sink.get("monitor_source_name", sink.get("monitor_source"))
    if type(value) is int:
        matches = [r for r in sources if r.get("index") == value]
        if len(matches) != 1:
            raise RuntimeError("Monitor dell'uscita non identificato")
        value = matches[0].get("name")
    if not isinstance(value, str):
        raise RuntimeError("Relazione sink/monitor non disponibile")
    return named(sources, value)["name"]


def pair(pulse, source, sink):
    sources, sinks = pulse.listing("sources"), pulse.listing("sinks")
    inp, out = named(sources, source), named(sinks, sink)
    monitors = {row.get("monitor_source_name", row.get("monitor_source")) for row in sinks}
    if (source in monitors or inp["index"] in monitors or source.endswith(".monitor")
            or (inp.get("properties") or {}).get("device.class") == "monitor"):
        raise ValueError("Il microfono non puo essere un monitor di uscita")
    ref = named(sources, monitor_name(out, sources))
    if inp.get("mute") is True or out.get("mute") is True:
        raise RuntimeError("Ingresso o uscita in mute; nessuna modifica automatica")
    return inp, out, ref


def stream_diagnostics(pulse, source=None, sink=None, *, source_rows=None, sink_rows=None):
    """Describe observed stream routes, not a physical resource lease.

    A route outside the selected endpoints may still share an acoustic path.
    Do not infer isolation from a virtual name, missing client or cork state.
    """
    sources, sinks = pulse.listing("sources"), pulse.listing("sinks")
    protected_source, protected_sink = set(), set()
    if source is not None and sink is not None:
        inp, out = named(sources, source), named(sinks, sink)
        ref = named(sources, monitor_name(out, sources))
        protected_source = {inp["index"], ref["index"]}
        protected_sink = {out["index"]}
    modules = {m.get("index"): m.get("name") for m in pulse.listing("modules")
               if type(m.get("index")) is int}
    result = []
    for kind, field, endpoints, selected, rows in (
        ("source-outputs", "source", sources, protected_source, source_rows),
        ("sink-inputs", "sink", sinks, protected_sink, sink_rows),
    ):
        names = {row.get("index"): row.get("name") for row in endpoints
                 if type(row.get("index")) is int}
        if rows is None:
            rows = pulse.listing(kind)
        for row in rows:
            target = row.get(field)
            props = row.get("properties") or {}
            index = row.get("index")
            relation = ("selected_route" if target in selected else
                        "other_route_unverified" if target in names and source is not None else
                        "route_unclassified")
            result.append({
                "kind": kind, "stream": index, "endpoint_index": target,
                "endpoint": names.get(target), "application": props.get("application.name"),
                "module_index": row.get("owner_module"),
                "module": modules.get(row.get("owner_module")),
                "corked": row.get("corked"), "relation": relation,
            })
    return result


def print_stream_diagnostics(rows):
    for row in rows:
        print("[STREAM DETAIL] " + json.dumps(row, ensure_ascii=True, sort_keys=True),
              flush=True)


def quiet(pulse, source=None, sink=None):
    source_rows = pulse.listing("source-outputs")
    sink_rows = pulse.listing("sink-inputs")
    if source_rows or sink_rows:
        print_stream_diagnostics(stream_diagnostics(pulse, source, sink,
                                                   source_rows=source_rows, sink_rows=sink_rows))
        raise RuntimeError("Sono presenti stream audio: il benchmark richiede isolamento; "
                           "vedi STREAM DETAIL. Nessuna modifica automatica")


def module_args(source, sink, token):
    return {
        "source_master": endpoint_name(source),
        "sink_master": endpoint_name(sink),
        "source_name": f"rgd_duplex_{token}_source",
        "sink_name": f"rgd_duplex_{token}_sink",
        "aec_method": "webrtc",
    }


def module_match(row, args):
    if row.get("name") != "module-echo-cancel":
        return False
    try:
        parts = shlex.split(row.get("argument") or "")
        parsed = dict(part.split("=", 1) for part in parts if "=" in part)
    except (ValueError, TypeError):
        return False
    return all(parsed.get(k) == v for k, v in args.items())


def lookup_module(pulse, args):
    found = [r for r in pulse.listing("modules") if module_match(r, args)]
    if len(found) > 1:
        raise RuntimeError("Modulo temporaneo ambiguo: non rimuovere moduli estranei")
    if found:
        if type(found[0].get("index")) is not int:
            raise RuntimeError("ID del modulo temporaneo non verificato")
        return found[0]["index"]
    return None


@contextmanager
def temporary_aec(pulse, source, sink):
    """Explicit lab mutation only. Never change OS defaults or unload by name."""
    quiet(pulse, source, sink)
    defaults = pulse.defaults()
    args = module_args(source, sink, uuid.uuid4().hex[:12])
    # Names are unique; no adoption of an existing filter.
    existing = pulse.listing("sources") + pulse.listing("sinks")
    if any(row.get("name") in (args["source_name"], args["sink_name"]) for row in existing):
        raise RuntimeError("Collisione endpoint temporanei")
    loaded = None
    print("[AEC CREATE] " + json.dumps(args, sort_keys=True), flush=True)
    try:
        returned = pulse.command("load-module", "module-echo-cancel",
                                 *(f"{k}={v}" for k, v in args.items()), timeout=10)
        if not returned.isdecimal():
            raise RuntimeError("ID restituito dal server non valido")
        loaded = int(returned)
        print(f"[AEC MODULE] id={loaded}", flush=True)
        deadline = time.monotonic() + 5
        while True:
            if pulse.defaults() != defaults:
                raise RuntimeError("Il server ha cambiato i default audio: prova interrotta")
            if lookup_module(pulse, args) == loaded:
                sources, sinks = pulse.listing("sources"), pulse.listing("sinks")
                if (any(r.get("name") == args["source_name"] for r in sources)
                        and any(r.get("name") == args["sink_name"] for r in sinks)):
                    break
            if time.monotonic() >= deadline:
                raise RuntimeError("Argomenti/identita/endpoint del modulo non verificabili")
            time.sleep(.15)
        yield args["source_name"], args["sink_name"], loaded
    finally:
        # Even if the load command timed out after creation, recover ONLY
        # an exact matching unique module, never a previously existing one.
        match = lookup_module(pulse, args)
        if match is not None:
            if loaded is not None and match != loaded:
                raise RuntimeError("Identita del modulo cambiata; pulizia manuale necessaria")
            pulse.command("unload-module", str(match), timeout=10)
        elif loaded is not None:
            raise RuntimeError(f"Impossibile verificare il modulo {loaded} per la pulizia; controlla pactl list modules")
        deadline = time.monotonic() + 5
        while True:
            names = {r.get("name") for r in pulse.listing("sources") + pulse.listing("sinks")}
            gone = (lookup_module(pulse, args) is None
                    and args["source_name"] not in names and args["sink_name"] not in names)
            if gone and pulse.defaults() == defaults:
                break
            if time.monotonic() >= deadline:
                raise RuntimeError("Pulizia/default non confermati; controllare il modulo e i default manualmente")
            time.sleep(.15)
        print("[AEC CLEANUP] endpoint rimossi; default invariati", flush=True)


def check_routes(rows, field, expected, module_id=None, master_index=None):
    """Confirm real stream identity and server-selected endpoint.

    Unknown streams fail closed. Only filter-owned streams on the declared
    master are permitted. An unobservable native backend link stays HOLD.
    """
    seen, matched = set(), set()
    for row in rows:
        props = row.get("properties") or {}
        name = props.get("application.name")
        if name in expected:
            proc, target = expected[name]
            pid = props.get("application.process.id")
            if pid is not None and str(pid) != str(proc.pid):
                raise RuntimeError("Identita stream cambiata")
            if name in matched or row.get(field) != target:
                raise RuntimeError("Stream duplicato o instradato a un endpoint diverso")
            matched.add(name)
            if row.get("corked") is False:
                seen.add(name)
            else:
                # A corked stream is not evidence of live overlap.
                continue
        elif (module_id is not None and row.get("owner_module") == module_id
              and row.get(field) == master_index):
            continue
        else:
            raise RuntimeError("Stream estraneo/non attribuibile: "
                               f"tipo={field}, stream={row.get('index')!r}, "
                               f"endpoint_index={row.get(field)!r}; prova interrotta")
    return seen


def stop_process(proc, capture=False):
    if proc.poll() is None:
        proc.send_signal(signal.SIGINT if capture else signal.SIGTERM)
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)
            raise RuntimeError("Processo audio terminato forzatamente")
    if capture and proc.returncode not in (0, 130, -signal.SIGINT):
        raise RuntimeError("Recorder terminato con errore")


def stop_all(jobs):
    errors = []
    for proc, capture in reversed(jobs):
        try:
            stop_process(proc, capture)
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            errors.append(str(exc))
    if errors:
        raise RuntimeError("Pulizia audio incompleta: " + "; ".join(errors))


def module_route(rows, field, module_id, target):
    return module_id is not None and any(
        row.get("owner_module") == module_id and row.get(field) == target
        and row.get("corked") is False for row in rows)


def prepare_playback_sample(generated, output):
    """Provide headroom before routing; preserve native rate and sample count.

    Attenuation cannot reconstruct a sample already clipped by synthesis.
    The original clipping statistics remain visible. Never change host mixer.
    """
    if not generated.is_file() or generated.stat().st_size > 4 * 1024 * 1024:
        raise RuntimeError("Campione Piper assente o oltre il limite")
    with wave.open(str(generated), "rb") as wav:
        rate, frames = wav.getframerate(), wav.getnframes()
        if (wav.getnchannels(), wav.getsampwidth(), wav.getcomptype()) != (1, 2, "NONE"):
            raise RuntimeError("Campione Piper non PCM16 mono")
        if not 8000 <= rate <= 48000 or not 4 * rate <= frames <= 20 * rate:
            raise RuntimeError("Durata/frequenza campione non ammessa")
        data = wav.readframes(frames)
    if len(data) != 2 * frames:
        raise RuntimeError("Campione Piper troncato")
    samples = array("h")
    samples.frombytes(data)
    if sys.byteorder != "little":
        samples.byteswap()
    peak = max(abs(x) for x in samples)
    if not peak:
        raise RuntimeError("Campione Piper senza segnale")
    near_clip_pct = 100 * sum(abs(x) >= 32760 for x in samples) / frames
    gain = min(1.0, SAMPLE_PEAK_LIMIT / peak)
    scaled = array("h", (int(x * gain) for x in samples))
    scaled_peak = max(abs(x) for x in scaled)
    if sys.byteorder != "little":
        scaled.byteswap()
    with wave.open(str(output), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(scaled.tobytes())
    return {
        "seconds": frames / rate, "sample_rate": rate, "frames": frames,
        "original_peak_pct": 100 * peak / 32768,
        "original_near_clip_pct": near_clip_pct,
        "playback_peak_pct": 100 * scaled_peak / 32768,
        "attenuation_db": 20 * math.log10(gain),
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
    }


def pcm_stats(path):
    if not path.is_file() or path.stat().st_size > MAX_SECONDS * RATE * 2 + 65536:
        raise RuntimeError("WAV di cattura assente o oltre il limite")
    with wave.open(str(path), "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth(), wav.getcomptype()) != (RATE, 1, 2, "NONE"):
            raise RuntimeError("Cattura non PCM16 mono 16 kHz")
        n = wav.getnframes()
        data = wav.readframes(n)
    if not 0 < n <= MAX_SECONDS * RATE or len(data) != n * 2:
        raise RuntimeError("Cattura vuota/troncata")
    return summarize_pcm(decode_pcm(data))


def decode_pcm(data):
    if len(data) % 2:
        raise RuntimeError("PCM16 troncato")
    samples = array("h")
    samples.frombytes(data)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def read_raw_capture(path, *, live=False):
    """Read bounded PCM16 from the same ongoing recorder, without reopening it."""
    if not path.is_file():
        if live:
            return array("h")
        raise RuntimeError("Cattura PCM assente")
    with path.open("rb") as stream:
        data = stream.read(MAX_SECONDS * RATE * 2 + 1)
    if len(data) > MAX_SECONDS * RATE * 2:
        raise RuntimeError("Cattura PCM oltre il limite")
    if live and len(data) % 2:
        # A concurrent write may expose only the first byte of a sample.
        # The final read still requires exact even length.
        data = data[:-1]
    if not live and not data:
        raise RuntimeError("Cattura PCM vuota")
    return decode_pcm(data)


def summarize_pcm(samples):
    n = len(samples)
    if not 0 < n <= MAX_SECONDS * RATE:
        raise RuntimeError("Cattura PCM vuota o oltre il limite")
    rms = math.sqrt(sum(x * x for x in samples) / n) / 32768
    prefix = samples[:RATE // 2]
    prefix_rms = math.sqrt(sum(x * x for x in prefix) / len(prefix)) / 32768
    # Bins are relative to the supplied sample slice, not a shared clock.
    # Startup samples remain visible in their own report.
    windows = []
    step = RATE // 2
    for start in range(0, n, step):
        segment = samples[start:start + step]
        size = len(segment)
        windows.append({
            "start_seconds": start / RATE,
            "seconds": size / RATE,
            "rms_pct": 100 * math.sqrt(sum(x * x for x in segment) / size) / 32768,
            "mean_pct_fs": 100 * sum(segment) / (size * 32768),
            "near_clip_pct": 100 * sum(abs(x) >= 32760 for x in segment) / size,
        })
    return {"seconds": n / RATE, "rms_pct": 100 * rms,
            "initial_halfsecond_rms_pct": 100 * prefix_rms,
            "peak_pct": 100 * max(abs(x) for x in samples) / 32768,
            "near_clip_pct": 100 * sum(abs(x) >= 32760 for x in samples) / n,
            "halfsecond_windows": windows}


def ready_prefix(samples, *, reference=False):
    """A candidate boundary proved by complete pre-playback samples.

    Require at least two seconds and the last two complete half-second
    windows to have no near-rail samples, small signed mean, and quiet
    RMS. Any trailing partial window stays in the operational capture.
    """
    step = STARTUP_WINDOW_FRAMES
    end = len(samples) // step * step
    if end < STARTUP_MIN_FRAMES:
        return None
    limit = STARTUP_REFERENCE_RMS_LIMIT_PCT if reference else STARTUP_MIC_RMS_LIMIT_PCT
    for start in (end - 2 * step, end - step):
        segment = samples[start:start + step]
        if (any(abs(x) >= 32760 for x in segment)
                or abs(100 * sum(segment) / (step * 32768)) > STARTUP_DC_LIMIT_PCT
                or 100 * math.sqrt(sum(x * x for x in segment) / step) / 32768 > limit):
            return None
    return end


def startup_snapshot(paths):
    captures = {role: read_raw_capture(path, live=True) for role, path in paths.items()}
    offsets = {role: ready_prefix(samples, reference=(role == "reference"))
               for role, samples in captures.items()}
    return captures, offsets


def relative_db(mic, ref):
    if mic <= 0 or ref <= 0:
        return None
    return 20 * math.log10(mic / ref)


def mixer_snapshot(inp, out):
    """Report observable host mixer levels without changing them."""
    def state(row):
        volume = row.get("volume")
        values = {k: v.get("value") for k, v in volume.items()
                  if isinstance(v, dict)} if isinstance(volume, dict) else {}
        return {"mute": row.get("mute"), "volume_values": values}
    return {"input": state(inp), "output": state(out)}


def mixer_known(state):
    return all(isinstance(item.get("mute"), bool)
               and bool(item.get("volume_values"))
               and all(type(value) is int for value in item["volume_values"].values())
               for item in state.values())


def reference_issues(mic, ref):
    """Return each failed signal gate; never hide a failed trial's metrics."""
    issues = []
    if min(mic["seconds"], ref["seconds"]) < 3 or abs(mic["seconds"] - ref["seconds"]) > 2:
        issues.append("capture_windows_not_comparable")
    if ref["rms_pct"] < .05:
        issues.append("reference_below_rms_threshold")
    if ref["near_clip_pct"] > 0:
        issues.append("reference_near_clip")
    return issues


def trial(pulse, source, sink, master_source, master_sink, folder, sample,
          *, label, module_id=None):
    # The physical sink's monitor is the independent digital output reference,
    # including for the virtual AEC sink. It is not a microphone.
    inp, out, _ = pair(pulse, source, sink)
    master_in, master_out, reference = pair(pulse, master_source, master_sink)
    mixer_before = mixer_snapshot(master_in, master_out)
    token = "rgd-duplex-" + uuid.uuid4().hex[:12]
    jobs = []
    cap = {}
    paths = {}
    playback = {}
    overlap = 0
    master_overlap = 0

    def snapshot():
        source_rows, sink_rows = pulse.listing("source-outputs"), pulse.listing("sink-inputs")
        inputs = check_routes(source_rows, "source", cap, module_id, master_in["index"])
        outputs = check_routes(sink_rows, "sink", playback, module_id, master_out["index"])
        master_observed = (module_route(source_rows, "source", module_id, master_in["index"])
                           and module_route(sink_rows, "sink", module_id, master_out["index"]))
        return inputs, outputs, master_observed

    try:
        snapshot()  # No unrelated input/output before any capture.
        for role, endpoint in (("mic", inp), ("reference", reference)):
            name = token + "-" + role
            path = folder / f"{label}-{role}.pcm"
            proc = pulse.spawn(["parecord", f"--client-name={name}",
                                f"--stream-name={name}", f"--device={endpoint['name']}",
                                "--raw", "--format=s16le", f"--rate={RATE}",
                                "--channels=1", str(path)])
            jobs.append((proc, True))
            cap[name] = (proc, endpoint["index"])
            paths[role] = path

        deadline = time.monotonic() + 6
        while True:
            if any(proc.poll() is not None for proc, _ in jobs):
                raise RuntimeError("Acquisizione interrotta prima della riproduzione")
            observed, _, _ = snapshot()
            if observed == set(cap):
                break
            if time.monotonic() >= deadline:
                raise RuntimeError("Stream di cattura non osservati sul server")
            time.sleep(.15)
        print(f"[{label}] inizializzazione audio; resta in silenzio", flush=True)
        startup_origin = time.monotonic()
        while True:
            if any(proc.poll() is not None for proc, _ in jobs):
                raise RuntimeError("Cattura persa durante inizializzazione")
            observed, _, _ = snapshot()
            if observed != set(cap):
                raise RuntimeError("Cattura non continua durante inizializzazione")
            captures, offsets = startup_snapshot(paths)
            if all(value is not None for value in offsets.values()):
                if abs(offsets["mic"] - offsets["reference"]) > 2 * RATE:
                    raise RuntimeError("Inizializzazione: finestre PCM disallineate")
                startup = {role: summarize_pcm(samples[:offsets[role]])
                           for role, samples in captures.items()}
                print("[STARTUP] " + json.dumps({
                    "trial": label, "ready": True,
                    "elapsed_seconds": time.monotonic() - startup_origin,
                    "operational_start_frames": offsets,
                    "microphone": startup["mic"], "speaker_monitor": startup["reference"],
                }, sort_keys=True), flush=True)
                break
            if time.monotonic() - startup_origin >= STARTUP_TIMEOUT_SECONDS:
                print("[STARTUP] " + json.dumps({
                    "trial": label, "ready": False,
                    "microphone": summarize_pcm(captures["mic"]) if captures["mic"] else None,
                    "speaker_monitor": summarize_pcm(captures["reference"]) if captures["reference"] else None,
                    "candidate_offsets": offsets,
                }, sort_keys=True), flush=True)
                raise RuntimeError("Inizializzazione audio non qualificata; riproduzione non avviata")
            time.sleep(.15)
        name = token + "-play"
        player = pulse.spawn(["paplay", f"--client-name={name}", f"--stream-name={name}",
                              f"--device={sink}", str(sample)])
        jobs.append((player, False))
        playback[name] = (player, out["index"])
        deadline = time.monotonic() + 25
        while player.poll() is None:
            if time.monotonic() >= deadline or any(proc.poll() is not None for proc, is_cap in jobs if is_cap):
                raise RuntimeError("Timeout/perdita di uno stream durante il duplex")
            observed_in, observed_out, masters = snapshot()
            # Observations are sequential server queries, not a shared clock.
            if observed_in != set(cap):
                raise RuntimeError("Cattura non continua durante il playback")
            if player.poll() is None and observed_out == set(playback):
                overlap += 1
                master_overlap += int(masters)
            time.sleep(.15)
        if player.returncode != 0:
            raise RuntimeError("Riproduzione interrotta")
        if overlap < 2:
            raise RuntimeError("Overlap non dimostrato da almeno due osservazioni")
        time.sleep(1.0)
        observed, _, _ = snapshot()
        if observed != set(cap):
            raise RuntimeError("Cattura persa alla fine del playback")
    finally:
        stop_all(jobs)

    # Recheck exact endpoint names and indexes; no silent reconnect/fallback.
    after_in, after_out, _ = pair(pulse, source, sink)
    after_master_in, after_master_out, after_ref = pair(pulse, master_source, master_sink)
    if tuple(x["index"] for x in (inp, out, master_in, master_out, reference)) != tuple(
            x["index"] for x in (after_in, after_out, after_master_in, after_master_out, after_ref)):
        raise RuntimeError("Endpoint cambiato durante il test")
    all_mic, all_ref = read_raw_capture(paths["mic"]), read_raw_capture(paths["reference"])
    # The boundary was decided from actual samples BEFORE playback.
    # No retrospective selection, trimming of operational clipping, or reopen.
    if len(all_mic) <= offsets["mic"] or len(all_ref) <= offsets["reference"]:
        raise RuntimeError("Cattura operativa vuota")
    mic = summarize_pcm(all_mic[offsets["mic"]:])
    ref = summarize_pcm(all_ref[offsets["reference"]:])
    full = {role: {k: v for k, v in summarize_pcm(samples).items()
                   if k != "halfsecond_windows"}
            for role, samples in (("mic", all_mic), ("reference", all_ref))}
    issues = reference_issues(mic, ref)
    mixer_after = mixer_snapshot(after_master_in, after_master_out)
    report = {"trial": label, "overlap_observations": overlap,
              "startup_ready": True, "operational_start_frames": offsets,
              "full_capture": full,
              "master_mixer_before": mixer_before, "master_mixer_after": mixer_after,
              "master_mixer_stable": mixer_known(mixer_before) and mixer_before == mixer_after,
              "aec_master_overlap_observations": master_overlap if module_id is not None else None,
              "aec_master_route_observed": master_overlap >= 2 if module_id is not None else None,
              "microphone": mic, "speaker_monitor": ref,
              "reference_valid": not issues, "reference_issues": issues,
              "window_mic_to_reference_db": None if issues else relative_db(mic["rms_pct"], ref["rms_pct"]),
              "acoustic_onset_verified": False, "aec_quality_verified": False}
    print("[TRIAL] " + json.dumps(report, sort_keys=True), flush=True)
    if issues:
        raise RuntimeError("Riferimento/finestre non qualificati: " + ", ".join(issues))
    return report


def compare(raw, filtered):
    before, after = raw["window_mic_to_reference_db"], filtered["window_mic_to_reference_db"]
    ref_shift = relative_db(filtered["speaker_monitor"]["rms_pct"], raw["speaker_monitor"]["rms_pct"])
    comparable = (filtered.get("aec_master_route_observed") is True
                  and raw.get("startup_ready") is True
                  and filtered.get("startup_ready") is True
                  and raw.get("master_mixer_stable") is True
                  and filtered.get("master_mixer_stable") is True
                  and raw["master_mixer_before"] == filtered["master_mixer_before"]
                  and before is not None and after is not None and ref_shift is not None
                  and abs(ref_shift) <= 3
                  and raw["microphone"]["near_clip_pct"] == filtered["microphone"]["near_clip_pct"] == 0
                  and abs(raw["microphone"]["seconds"] - filtered["microphone"]["seconds"]) <= 2
                  and abs(raw["speaker_monitor"]["seconds"] - filtered["speaker_monitor"]["seconds"]) <= 2)
    return {"reference_level_change_db": ref_shift,
            "comparable_windows": comparable,
            "relative_residual_reduction_db": before - after if comparable else None,
            "metric": "post_readiness_window_relative_rms_proxy_not_ERLE",
            "aec_quality_verified": False, "double_talk_tested": False}


def inventory(pulse, source=None, sink=None):
    for line in pulse.command("info").splitlines():
        if line.startswith(("Server Name:", "Server Version:")):
            print("[HOST] " + line)
    print("[DEFAULTS] " + json.dumps(pulse.defaults()))
    sources = pulse.listing("sources")
    sinks = pulse.listing("sinks")
    for source_row in sources:
        print("[SOURCE] " + str(source_row.get("name")))
    for sink_row in sinks:
        print("[SINK] " + str(sink_row.get("name")) + " reference=" + monitor_name(sink_row, sources))
    source_rows, sink_rows = pulse.listing("source-outputs"), pulse.listing("sink-inputs")
    print("[STREAMS] capture=%d playback=%d" % (len(source_rows), len(sink_rows)))
    print_stream_diagnostics(stream_diagnostics(pulse, source, sink,
                                                source_rows=source_rows, sink_rows=sink_rows))
    print("[AEC EXISTING] " + str(sum(r.get("name") == "module-echo-cancel" for r in pulse.listing("modules"))))
    print("[NOTE] Inventory only; no capture, module load or default change.")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="Read-only inventory (default)")
    modes.add_argument("--run", action="store_true", help="Explicit acoustic playback/capture test")
    p.add_argument("--source")
    p.add_argument("--sink")
    p.add_argument("--compare-aec", action="store_true", help="Opt-in temporary WebRTC echo module")
    p.add_argument("--model", default="piper:it_IT-serena-medium")
    a = p.parse_args(argv)
    if a.compare_aec and not a.run:
        p.error("--compare-aec requires --run")
    if a.run and (not a.source or not a.sink or not sys.stdin.isatty()):
        p.error("--run requires explicit source, sink and interactive terminal")
    pulse = Pulse()
    if not a.run:
        if bool(a.source) != bool(a.sink):
            p.error("Specificare entrambi gli endpoint")
        inventory(pulse, a.source, a.sink)
        if a.source and a.sink:
            inp, out, ref = pair(pulse, a.source, a.sink)
            print("[PAIR] " + json.dumps({"source": inp["name"], "sink": out["name"],
                                          "reference": ref["name"]}))
        return 0
    pair(pulse, a.source, a.sink)
    quiet(pulse, a.source, a.sink)
    model = core.MODELS.get(a.model)
    if not model or model["provider"] != "Piper" or core.availability(model) != "ready":
        p.error("Select an already-installed local Piper model; no download")
    defaults = pulse.defaults()
    print("[CONSENT] Local only: the speaker plays synthetic speech while the mic "
          "and its output monitor are recorded. Stay silent; no other people/audio apps. "
          "Temporary WAVs deleted; no upload, no STT, no motion.", flush=True)
    if a.compare_aec:
        print("[CONSENT] Also create and remove one temporary WebRTC echo filter; "
              "no persistent config or deliberate OS default change.", flush=True)
    if input("Type SI to proceed: ").strip().upper() != "SI":
        print("[STOP] Not authorized")
        return 0
    original_in, original_out, _ = pair(pulse, a.source, a.sink)
    mixer_before = mixer_snapshot(original_in, original_out)
    with tempfile.TemporaryDirectory(prefix="rgd_voice_duplex_") as name:
        folder = Path(name)
        generated, sample = folder / "generated.wav", folder / "test.wav"
        piper_engine.ENGINE.synthesize_wav(core.piper_path(model["model"]), TEXT, generated)
        sample_report = prepare_playback_sample(generated, sample)
        print("[SAMPLE] " + json.dumps(sample_report, sort_keys=True), flush=True)
        quiet(pulse, a.source, a.sink)
        raw = trial(pulse, a.source, a.sink, a.source, a.sink, folder, sample, label="RAW")
        if a.compare_aec:
            with temporary_aec(pulse, a.source, a.sink) as (source, sink, mid):
                filtered = trial(pulse, source, sink, a.source, a.sink, folder, sample,
                                 label="AEC", module_id=mid)
            report = compare(raw, filtered)
            print("[COMPARE] " + json.dumps(report, sort_keys=True), flush=True)
            if not report["comparable_windows"]:
                raise RuntimeError("AEC non qualificato: routing master o finestre comparabili non dimostrati")
        if pulse.defaults() != defaults:
            raise RuntimeError("Default audio modificati esternamente o dal server")
        final_in, final_out, _ = pair(pulse, a.source, a.sink)
        if mixer_snapshot(final_in, final_out) != mixer_before:
            raise RuntimeError("Livelli mixer cambiati: controllare e ripristinare manualmente")
        if raw["microphone"]["rms_pct"] <= 0:
            raise RuntimeError("Microfono senza segnale misurabile")
    print("[DONE] Local PCM overlap observed; acoustic quality and duplex conversation not accepted.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyboardInterrupt, EOFError):
        print("\n[STOP] Interrupted by operator.", file=sys.stderr)
        raise SystemExit(130)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, wave.Error) as exc:
        print(f"[HOLD] {exc}", file=sys.stderr)
        raise SystemExit(1)
