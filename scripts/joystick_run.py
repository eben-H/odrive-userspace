#!/usr/bin/env python3
"""Drive an ODrive S1 with a gamepad through Chimera and the GatewayV2 bridge,
with a time limit and a torque limit around RetroPilot's rp_cli programs.

It starts three programs of rp_cli, in this order, and stops them in the order
that leaves the ODrive idle:

    examples/log_can.py FILE                 the recorder
    build/rpctl serve --relay-on --bus B     closes the Chimera's power relay: THE GATEWAY POWERS UP. From then on it
                                             sends 0x300, 0x200 and 0x400 on Chimera bus B, fifty times a second, with
                                             nothing enabled
    examples/gamepad.py --mode torque --steer-limit L
                                             opens the window "RP gamepad controls". While that window is the selected
                                             one and LB is held, 0x300 carries ENABLE, and the left stick asks for
                                             torque, up to L percent at full stick (100 % is 1 Nm)

THIS SCRIPT CAN MOVE THE MOTOR. With LB held the bridge puts the ODrive into
closed-loop torque control, and with the stick moved the motor gets torque.
--check, --self-test and --rehearse move nothing.

    python3 scripts/joystick_run.py --check
    python3 scripts/joystick_run.py --self-test
    python3 scripts/joystick_run.py --rehearse --seconds 30 --tag try1 [--torque-limit-pct P]
    python3 scripts/joystick_run.py --seconds 60 --tag run1 [--torque-limit-pct P]

Where rp_cli is: --rp-cli DIR, or the environment variable RP_CLI, or ~/rp_cli. The Python that runs rp_cli's
examples (it needs pygame-ce, pyzmq and pycapnp): --rp-python FILE, or RP_PYTHON, or ~/rp_venv/bin/python.
Which Chimera bus the gateway's CAN1 is wired to: --bus, default 2 (the wiring this was tested with).

The limits:
  --seconds            how long the gamepad window is open, 10 to 300. Then the window is closed for you.
  --torque-limit-pct   the request at full stick, 0 to 10 percent of 1 Nm. The default is 0: gamepad.py is then
                       started with --steer-limit 0.004, and rpctl rounds every request to zero, so LB engages the
                       bridge and the stick asks for nothing. A run with torque has to name its limit. Nothing above
                       10 % has been tested, so this script takes no more.
The ending, the same after the time is up, on Ctrl-C, on an error and when one of the three programs ends by itself:
  1. gamepad.py is stopped. Its last word to serve is "everything off" (and serve takes a gamepad that says nothing
     for 250 ms as off), so 0x300 goes on with enable clear and the bridge sends the ODrive zero torque and IDLE.
  2. 1.5 s later serve is stopped. It hands over one last set with everything off; then the relay opens and the
     gateway loses its power, with the ODrive idle.
  3. The recorder is stopped.
What this script does NOT do: it does not watch the gateway's feedback (0x301) while the gamepad is live and take
enable away. Between the hands on the gamepad and the gateway there is only what rp_cli does. If this script itself
is killed, the three programs get the stop signal together: serve then opens the relay at once, and if LB was held at
that moment the gateway loses its power while engaged. The ODrive's watchdog then stops the motor within about a
quarter of a second and the ODrive keeps a watchdog error until it is restarted or its errors are cleared.

--rehearse runs the same three steps with `rpctl serve --dry-run`: serve then opens no USB device and prints the
frames it would send. No hardware is touched, the relay stays off. It is for the hands (the window, LB, the stick)
and for reading what the stick asks for.

Files written to the log folder (--log-dir, default logs/ beside this folder), all with the same date and time in front:
    <stamp>_can1_<tag>.csv           every frame the Chimera saw or sent, from log_can.py (not with --rehearse)
    <stamp>_can1_<tag>_run.log       what this script did and what the three programs printed
    <stamp>_can1_<tag>_summary.txt   a summary of the capture, then the part about the gamepad
    <stamp>_can1_<tag>_dryframes.txt with --rehearse: the frames serve would have sent, with the time it printed them
"""
import argparse
import csv
import ctypes
import datetime
import glob
import math
import os
import signal
import statistics
import struct
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import can1_summary  # noqa: E402

HOME = Path.home()
# Set in main() from --rp-cli and --rp-python.
RP_CLI = Path(os.environ.get("RP_CLI", HOME / "rp_cli"))
RP_PYTHON = Path(os.environ.get("RP_PYTHON", HOME / "rp_venv" / "bin" / "python"))
RPCTL = RECORDER = GAMEPAD = CHIMERA_TOOL = None
CHIME = Path("/usr/share/sounds/freedesktop/stereo/bell.oga")

BUS = 2                    # the Chimera bus the gateway's CAN1 wires are on, in the wiring this was tested with
MAX_LIMIT_PCT = 10.0       # nothing above 10 % (0.1 Nm) has been tested
ZERO_STEER_LIMIT = 0.004   # gamepad.py wants a limit above 0; rpctl rounds 0.004 % (0.4 of a count) to 0
SETTLE_S = 3.0             # serve alone before the gamepad window opens
AFTER_PAD_S = 1.5          # serve alone after gamepad.py: 0x300 with enable clear, the bridge sends the ODrive to idle
WARN_S = 5.0               # chimes this long before the window is closed
COMMAND_ID, FEEDBACK_ID = 0x300, 0x301
_LIBC = ctypes.CDLL("libc.so.6", use_errno=True)


def set_paths(rp_cli, rp_python):
    global RP_CLI, RP_PYTHON, RPCTL, RECORDER, GAMEPAD, CHIMERA_TOOL
    RP_CLI, RP_PYTHON = Path(rp_cli).expanduser(), Path(rp_python).expanduser()
    RPCTL = RP_CLI / "build" / "rpctl"
    RECORDER = RP_CLI / "examples" / "log_can.py"
    GAMEPAD = RP_CLI / "examples" / "gamepad.py"
    CHIMERA_TOOL = RP_CLI / "examples" / "chimera_tool.py"


def usb_devices():
    """Every USB device with the identity bbaa:ddcc (Chimera, and a running GatewayV2), from the kernel's list. Opens nothing."""
    found = []
    for path in sorted(glob.glob("/sys/bus/usb/devices/*/idVendor")):
        d = os.path.dirname(path)

        def read(name):
            try:
                with open(os.path.join(d, name), encoding="utf-8", errors="replace") as f:
                    return f.read().strip()
            except OSError:
                return ""
        if (read("idVendor").lower(), read("idProduct").lower()) == ("bbaa", "ddcc"):
            found.append({"bus": int(read("busnum") or 0), "dev": int(read("devnum") or 0), "product": read("product")})
    return found


def die_with_parent():
    """Runs in the child before it starts: get SIGTERM if this script's process dies."""
    _LIBC.prctl(1, signal.SIGTERM)   # PR_SET_PDEATHSIG


def lround(x):
    """C's lround, as rpctl uses it: halves away from zero."""
    return int(math.copysign(math.floor(abs(x) + 0.5), x))


def steer_limit(limit_pct):
    """What gamepad.py gets as --steer-limit, and the largest request in counts that can come of it."""
    if not 0 <= limit_pct <= MAX_LIMIT_PCT:
        raise ValueError("--torque-limit-pct must be between 0 and %g" % MAX_LIMIT_PCT)
    value = ZERO_STEER_LIMIT if limit_pct == 0 else limit_pct
    return value, abs(lround(value * 100))


def chime(times):
    if not CHIME.exists():
        return
    def play():
        for _ in range(times):
            subprocess.run(["pw-play", str(CHIME)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    threading.Thread(target=play, daemon=True).start()


class Run:
    def __init__(self, logfile):
        self.logfile = logfile
        self.lock = threading.Lock()
        self.recorder = self.serve = self.pad = None
        self.pad_ready = threading.Event()
        self.pad_lines = Counter()

    def say(self, text):
        line = "%s  %s" % (datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3], text)
        with self.lock:
            print(line, flush=True)
            if self.logfile:
                self.logfile.write(line + "\n")
                self.logfile.flush()

    def tool(self, command):
        """Run chimera_tool.py with one read-only command and log what it prints."""
        try:
            r = subprocess.run([str(RP_PYTHON), str(CHIMERA_TOOL), command], capture_output=True, text=True, timeout=10)
        except subprocess.TimeoutExpired:
            self.say("chimera_tool.py %s: no answer within 10 s" % command)
            return False
        for line in ((r.stdout + r.stderr).strip() or "(printed nothing)").splitlines():
            self.say("chimera_tool.py %s: %s" % (command, line))
        return r.returncode == 0

    def start(self, name, command, sink=None, env=None, note=""):
        self.say("starting %s%s: %s" % (name, note, " ".join(str(c) for c in command)))
        proc = subprocess.Popen([str(c) for c in command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, bufsize=1, start_new_session=True,
                                preexec_fn=die_with_parent, env=env)

        def pump():
            for raw in proc.stdout:
                line = raw.rstrip("\n")
                if sink is None or not sink(line):
                    self.say("%s printed: %s" % (name, line))
        threading.Thread(target=pump, daemon=True).start()
        return proc

    def pad_sink(self, line):
        """gamepad.py prints its state twice a second: keep the lines, and note the ones that matter."""
        if line.startswith("Ready."):
            self.pad_ready.set()
        self.pad_lines[line.split(" | ")[0].split(" - ")[0]] += 1 if " | stick " in line else 0
        return False

    def stop(self, proc, name):
        if proc is None or proc.poll() is not None:
            return
        for sig, wait in ((signal.SIGINT, 3), (signal.SIGTERM, 3), (signal.SIGKILL, 3)):
            proc.send_signal(sig)
            try:
                proc.wait(wait)
                self.say("%s stopped (signal %s, exit code %s)" % (name, sig.name, proc.returncode))
                return
            except subprocess.TimeoutExpired:
                self.say("%s did not stop on %s" % (name, sig.name))

    def stop_all(self, live):
        # 1. The gamepad first: serve goes on by itself with everything disabled.
        if self.pad is not None and self.pad.poll() is None:
            self.stop(self.pad, "gamepad.py")
        if self.serve is not None and self.serve.poll() is None:
            if self.pad is not None:
                self.say("serve alone for %.1f s: 0x300 with enable clear, the bridge sends the ODrive zero torque and IDLE" % AFTER_PAD_S)
                time.sleep(AFTER_PAD_S)
            # 2. serve: one last set with everything off, then the relay opens.
            self.stop(self.serve, "rpctl serve")
            if live:
                self.say("relay released: the gateway is losing power now")
                time.sleep(1.5)
        # 3. The recorder, after it had time to write what it still held.
        self.stop(self.recorder, "recorder")


def feedback_rows(path, bus=BUS):
    """(monotonic_ns, status, torque field) of every good 0x301 received on `bus`. Tolerates a file still being written."""
    out = []
    try:
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                try:
                    if r["direction"] != "rx" or int(r["can_id"], 16) != FEEDBACK_ID or int(r["bus"]) != bus:
                        continue
                    data = bytes.fromhex(r["data_hex"])
                    if len(data) == 8 and can1_summary.crc8(data[1:]) == data[0]:
                        out.append((int(r["monotonic_ns"]), data[7] >> 4, data[3] | (data[4] << 8)))
                except (KeyError, ValueError, TypeError):
                    continue
    except FileNotFoundError:
        pass
    return out


def stretches(receipts):
    """Unbroken runs of acknowledged 0x300 with enable set: [(index of first, index of last), ...]."""
    out, start = [], None
    for i, (_, enabled, _) in enumerate(receipts):
        if enabled and start is None:
            start = i
        if not enabled and start is not None:
            out.append((start, i - 1))
            start = None
    if start is not None:
        out.append((start, len(receipts) - 1))
    return out


def joystick_summary(path, t0_ns, limit_counts, out, bus=BUS):
    """The part of the summary that is about the gamepad: what the laptop sent and what the bridge said to it.

    Returns a dict for the self-test and the exit code.
    """
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    ms = lambda ns: (ns - t0_ns) / 1e6
    sent = Counter()
    receipts = []                      # (monotonic_ns, enable, request in counts) of acknowledged 0x300 on the bus
    odd = 0
    others = Counter()
    for r in rows:
        if r["extended"] != "False" or r["remote"] != "False":
            continue
        can_id, this_bus = int(r["can_id"], 16), int(r["bus"])
        if r["direction"] == "tx_receipt":
            sent[(this_bus, can_id)] += 1
            if can_id == COMMAND_ID and this_bus == bus:
                data = bytes.fromhex(r["data_hex"])
                if len(data) != 6 or can1_summary.crc8(data[1:]) != data[0] or data[3:5] != bytes(2) or data[5] & 0x70:
                    odd += 1
                    continue
                receipts.append((int(r["monotonic_ns"]), bool(data[5] & 0x80), struct.unpack("<h", data[1:3])[0]))
        elif this_bus == bus and can_id != FEEDBACK_ID:
            others[can_id] += 1
    fb = feedback_rows(path, bus)
    result = {"receipts": len(receipts), "stretches": 0, "largest": 0, "over_limit": 0, "status3_ms": None,
              "last_enable": None, "statuses": dict(Counter(s for _, s, _ in fb))}

    out("")
    out("THE GAMEPAD PATH (rpctl serve --bus %d, gamepad.py --mode torque). Times count from the start of serve;" % bus)
    out("they are the laptop's reading times, in steps of 20 ms.")
    out("  acknowledged on bus %d, by ID: %s" % (bus, ", ".join(
        "0x%03X %d" % (i, n) for (b, i), n in sorted(sent.items()) if b == bus) or "nothing"))
    elsewhere = sorted((b, i, n) for (b, i), n in sent.items() if b != bus and i in (0x200, 0x300, 0x400, 0x600))
    if elsewhere:
        out("  THE LAPTOP'S MESSAGES ACKNOWLEDGED ON ANOTHER BUS: %s" % ", ".join("bus %d 0x%03X %d" % x for x in elsewhere))
    out("  received on bus %d besides 0x301: %s" % (bus, ", ".join("0x%03X %d" % kv for kv in sorted(others.items())) or "nothing"))
    if not receipts:
        out("  no 0x300 was acknowledged: the command did not reach the gateway")
        return result
    if odd:
        out("  0x300 with a wrong length, layout or checksum: %d" % odd)
    gaps = [(b[0] - a[0]) / 1e6 for a, b in zip(receipts, receipts[1:])]
    if gaps:
        out("  0x300: %d acknowledged, %.0f ms to %.0f ms. Time from one to the next, ms: median %.0f, longest %.0f; "
            "40 ms or more: %d, 100 ms or more (the bridge then reports status 5): %d" % (
                len(receipts), ms(receipts[0][0]), ms(receipts[-1][0]), statistics.median(gaps), max(gaps),
                sum(1 for g in gaps if g >= 40), sum(1 for g in gaps if g >= 100)))
    largest = max(receipts, key=lambda x: abs(x[2]))[2]
    over = sum(1 for _, _, c in receipts if abs(c) > limit_counts)
    stray = sum(1 for _, e, c in receipts if c and not e)
    result.update(largest=largest, over_limit=over, last_enable=receipts[-1][1])
    out("  largest request in any acknowledged 0x300: %+d counts (%+.2f %%). The limit of this run: %d counts (%.2f %%). "
        "Frames above the limit: %d%s. Frames with a request and enable clear: %d" % (
            largest, largest / 100, limit_counts, limit_counts / 100, over, "  <-- ABOVE THE LIMIT" if over else "", stray))
    out("  the last acknowledged 0x300: enable %s, request %+d" % ("SET" if receipts[-1][1] else "clear", receipts[-1][2]))

    runs = stretches(receipts)
    result["stretches"] = len(runs)
    out("  LB held (unbroken runs of 0x300 with enable set): %d" % len(runs))
    for n, (a, b) in enumerate(runs, 1):
        t_on, t_off = receipts[a][0], receipts[b][0]
        t_end = receipts[b + 1][0] if b + 1 < len(receipts) else t_off
        asked = [c for _, _, c in receipts[a:b + 1]]
        during = [x for x in fb if t_on <= x[0] <= t_end]
        zero_run, zero_from, engaged = 0, None, None
        for t, status, _ in during:
            if status != 0:
                zero_run = 0
                continue
            zero_from = t if zero_run == 0 else zero_from
            zero_run += 1
            if zero_run == 10 and any(s == 4 for tt, s, _ in during if tt <= t):
                engaged = zero_from
                break
        out("    %d. %.0f ms to %.0f ms, %.2f s, %d frames. Request: lowest %+d, highest %+d counts (%+.2f %% to %+.2f %%)" % (
            n, ms(t_on), ms(t_off), (t_off - t_on) / 1e9, b - a + 1, min(asked), max(asked), min(asked) / 100, max(asked) / 100))
        fields = [x[2] for x in during]
        out("       0x301 in that time: %d frames, status %s; ten frames of status 0 in a row after a 4 (engaged): %s; "
            "torque field %s" % (len(during), dict(sorted(Counter(x[1] for x in during).items())),
                                 "never" if engaged is None else "%.0f ms after the first enabled frame" % ((engaged - t_on) / 1e6),
                                 "-" if not fields else "lowest %d, highest %d (2048 is zero, 10 counts are 1 %%)" % (min(fields), max(fields))))
        # The stick at its stop: unbroken runs of one request other than zero, ten frames or more. The four longest.
        holds, i = [], a
        while i <= b:
            j = i
            while j + 1 <= b and receipts[j + 1][2] == receipts[i][2]:
                j += 1
            if receipts[i][2] and j - i + 1 >= 10:
                holds.append((i, j))
            i = j + 1
        for i, j in sorted(sorted(holds, key=lambda h: h[0] - h[1])[:4]):
            inside = [x[2] for x in fb if receipts[i + 4][0] <= x[0] <= receipts[j][0]]
            if inside:
                mean = sum(inside) / len(inside)
                out("       while the request stood at %+d counts (%.0f ms to %.0f ms, %.2f s): torque field mean %.1f, which is %+.3f Nm "
                    "for %+.3f Nm asked" % (receipts[i][2], ms(receipts[i][0]), ms(receipts[j][0]),
                                            (receipts[j][0] - receipts[i][0]) / 1e9, mean, (mean - 2048) / 1000, receipts[i][2] / 10000))
        if len(holds) > 4:
            out("       (%d such stretches in all; the four longest are listed)" % len(holds))
        after = [x for x in fb if t_end < x[0] <= t_end + 1_000_000_000]
        out("       in the second after it: %d frames of 0x301, status %s, torque field %s" % (
            len(after), dict(sorted(Counter(x[1] for x in after).items())),
            "-" if not after else "lowest %d, highest %d" % (min(x[2] for x in after), max(x[2] for x in after))))
    if fb:
        three = next((t for t, s, _ in fb if s == 3), None)
        result["status3_ms"] = None if three is None else (three - fb[0][0]) / 1e6
        out("  status 3 (CAN fault, latched): %s" % (
            "none in %.1f s of 0x301 (%d frames)" % ((fb[-1][0] - fb[0][0]) / 1e9, len(fb)) if three is None else
            "FIRST AT %.0f ms, %.2f s after the first 0x301 recorded" % (ms(three), (three - fb[0][0]) / 1e9)))
    else:
        out("  no 0x301 on bus %d" % bus)
    return result


def dry_summary(path, limit_counts, out):
    """--rehearse: read back the frames serve printed. Returns a dict for the self-test."""
    sets = Counter()
    steer = []                         # (ms, enable, request)
    with open(path, encoding="utf-8") as f:
        for line in f:
            parts = line.split()
            if len(parts) != 4 or not parts[1].startswith("bus="):
                continue
            can_id, data = int(parts[2][3:], 16), bytes.fromhex(parts[3][5:])
            sets[(int(parts[1][4:]), can_id)] += 1
            if can_id == COMMAND_ID and len(data) == 6:
                steer.append((float(parts[0]), bool(data[5] & 0x80), struct.unpack("<h", data[1:3])[0]))
    out("")
    out("REHEARSAL: what serve would have sent (it opened no USB device; no hardware was touched).")
    out("  frames by bus and ID: %s" % (", ".join("bus %d 0x%03X %d" % (b, i, n) for (b, i), n in sorted(sets.items())) or "none"))
    result = {"steer": len(steer), "stretches": 0, "largest": 0, "over_limit": 0}
    if not steer:
        return result
    largest = max(steer, key=lambda x: abs(x[2]))[2]
    over = sum(1 for _, _, c in steer if abs(c) > limit_counts)
    runs = stretches(steer)
    result.update(stretches=len(runs), largest=largest, over_limit=over)
    out("  0x300: %d frames. Largest request %+d counts (%+.2f %%); the limit of this run %d counts; above it: %d%s" % (
        len(steer), largest, largest / 100, limit_counts, over, "  <-- ABOVE THE LIMIT" if over else ""))
    out("  the last 0x300: enable %s, request %+d" % ("SET" if steer[-1][1] else "clear", steer[-1][2]))
    out("  LB held (unbroken runs of 0x300 with enable set): %d" % len(runs))
    for n, (a, b) in enumerate(runs, 1):
        asked = [c for _, _, c in steer[a:b + 1]]
        out("    %d. %.0f ms to %.0f ms, %.2f s, %d frames. Request: lowest %+d, highest %+d counts (%+.2f %% to %+.2f %%)" % (
            n, steer[a][0], steer[b][0], (steer[b][0] - steer[a][0]) / 1000, b - a + 1, min(asked), max(asked),
            min(asked) / 100, max(asked) / 100))
    return result


def preflight(live):
    """Returns a list of reasons not to start. Reads only."""
    problems = ["missing: %s  (rp_cli is not in this repository; see the README, and --rp-cli / --rp-python)" % x
                for x in (RPCTL, RP_PYTHON, RECORDER, GAMEPAD, CHIMERA_TOOL) if not x.exists()]
    if subprocess.run(["pgrep", "-x", "rpctl"], capture_output=True).returncode == 0:
        problems.append("rpctl is already running. Stop it first: only one program can hold the Chimera and the local ports.")
    if subprocess.run(["pgrep", "-f", "examples/gamepad.py"], capture_output=True).returncode == 0:
        problems.append("gamepad.py is already running. Close its window first.")
    if not any(Path("/dev/input").glob("js*")):
        problems.append("no gamepad on the laptop (no /dev/input/js*)")
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        problems.append("no desktop to open the gamepad window on (DISPLAY is not set)")
    if live:
        # rpctl takes the first bbaa:ddcc device, and a running GatewayV2 on USB has that identity too.
        same_id = usb_devices()
        if [d["product"] for d in same_id] != ["Chimera"]:
            problems.append("need exactly one USB device with the identity bbaa:ddcc, and it must be the Chimera. Found %d: %s"
                            % (len(same_id), "; ".join("bus %d device %d \"%s\"" % (d["bus"], d["dev"], d["product"]) for d in same_id) or "none"))
    return problems


def self_test():
    import tempfile
    checks = []

    def check(name, ok):
        checks.append(ok)
        print("%s  %s" % ("ok  " if ok else "FAIL", name))

    check("limit 0 becomes --steer-limit 0.004 and at most 0 counts", steer_limit(0) == (0.004, 0))
    check("limit 5 becomes --steer-limit 5 and at most 500 counts", steer_limit(5) == (5, 500))
    check("limit 10 is the largest taken", steer_limit(10) == (10, 1000))
    for bad in (-1, 10.5, 100):
        try:
            steer_limit(bad)
            check("limit %g is refused" % bad, False)
        except ValueError:
            check("limit %g is refused" % bad, True)
    check("lround as in C: 0.4 -> 0, 0.5 -> 1, -0.5 -> -1, -0.4 -> 0", [lround(x) for x in (0.4, 0.5, -0.5, -0.4)] == [0, 1, -1, 0])
    check("stretches of enable", stretches([(0, False, 0), (1, True, 0), (2, True, 5), (3, False, 0), (4, True, 0)]) == [(1, 2), (4, 4)])

    def frame300(counter, enable, counts):
        d = bytearray([0, counts & 0xFF, (counts >> 8) & 0xFF, 0, 0, (counter & 15) | (0x80 if enable else 0)])
        d[0] = can1_summary.crc8(d[1:])
        return bytes(d)

    def frame301(counter, status, field):
        d = bytearray([0, 0x00, 0x08, field & 0xFF, field >> 8, 0, 0, (status << 4) | (counter & 15)])
        d[0] = can1_summary.crc8(d[1:])
        return bytes(d)

    # A made-up capture: 2 s nothing enabled, 1 s LB with a ramp to +500 and a plateau, LB let go, then status 3.
    fields = ["monotonic_ns", "bus", "can_id", "extended", "remote", "direction", "dlc", "data_hex"]
    rows = []
    for tick in range(200):                       # 4 s of serve at 20 ms
        t = 1_000_000_000 + tick * 20_000_000
        lb = 100 <= tick < 150
        counts = min(500, (tick - 100) * 50) if lb else 0
        rows.append((t, 2, "0x300", "tx_receipt", frame300(tick, lb, counts)))
        rows.append((t, 2, "0x200", "tx_receipt", frame300(tick, lb, 0)))
        rows.append((t, 2, "0x400", "tx_receipt", frame300(tick, False, 0)))
        for half in (0, 1):
            n = tick * 2 + half
            status = 3 if tick >= 190 else (4 if 100 <= tick < 107 else 0)
            field = 2048 + (counts // 10 if lb and tick >= 107 else 0)
            rows.append((t + half * 10_000_000, 2, "0x301", "rx", frame301(n, status, field)))
        rows.append((t, 1, "0x050", "rx", bytes(6)))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "made_up.csv"
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(fields)
            for t, bus, can_id, direction, data in rows:
                w.writerow([t, bus, can_id, "False", "False", direction, len(data), data.hex()])
        lines = []
        got = joystick_summary(path, 1_000_000_000, 500, lines.append)
        check("made-up capture: 200 acknowledged 0x300, one run of enable", got["receipts"] == 200 and got["stretches"] == 1)
        check("made-up capture: largest request +500, none above a limit of 500", got["largest"] == 500 and got["over_limit"] == 0)
        check("made-up capture: status 3 found at 3.8 s", got["status3_ms"] is not None and abs(got["status3_ms"] - 3800) < 1)
        check("made-up capture: the last 0x300 has enable clear", got["last_enable"] is False)
        check("made-up capture: the plateau is reported with its torque field",
              any("stood at +500 counts" in line and "+0.050 Nm" in line for line in lines))
        check("made-up capture: engagement found 140 ms after the first enabled frame",
              any("engaged): 140 ms after" in line for line in lines))
        got = joystick_summary(path, 1_000_000_000, 400, lambda _line: None)
        check("made-up capture: a limit of 400 is reported as passed over", got["over_limit"] > 0)

        dry = Path(tmp) / "dry.txt"
        with open(dry, "w", encoding="utf-8") as f:
            for tick in range(50):
                lb = 10 <= tick < 30
                f.write("%.1f bus=2 id=0x300 data=%s\n" % (tick * 20.0, frame300(tick, lb, -300 if lb else 0).hex()))
                f.write("%.1f bus=2 id=0x200 data=%s\n" % (tick * 20.0, frame300(tick, lb, 0).hex()))
        got = dry_summary(dry, 500, lambda _line: None)
        check("rehearsal file: 50 frames of 0x300, one run of enable, largest -300", got == {"steer": 50, "stretches": 1, "largest": -300, "over_limit": 0})

    # The real rpctl, with no device: does a request of 0.004 % really leave as zero, and 5 % as 500?
    if RPCTL.exists() and RP_PYTHON.exists():
        serve = subprocess.Popen([str(RPCTL), "serve", "--dry-run", "--bus", str(BUS), "--endpoint", "tcp://127.0.0.1:8031",
                                  "--telemetry-endpoint", "tcp://127.0.0.1:8032"], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        publisher = ("import sys, time; sys.path.insert(0, %r)\n"
                     "from rp_controls import ControlsPublisher\n"
                     "with ControlsPublisher('tcp://127.0.0.1:8031') as p:\n"
                     "    time.sleep(0.5)\n"
                     "    for steer in (0.004, -0.004, 5.0, -5.0):\n"
                     "        for _ in range(15):\n"
                     "            p.send(steer=steer, throttle=0.0, relay_mask=0); time.sleep(0.02)\n"
                     % str(RP_CLI / "python"))
        try:
            subprocess.run([str(RP_PYTHON), "-c", publisher], timeout=20, check=True)
            time.sleep(0.4)
        finally:
            serve.send_signal(signal.SIGINT)
            text = serve.communicate(timeout=5)[0]
        seen = Counter()
        ids = Counter()
        for line in text.splitlines():
            parts = line.split()
            if len(parts) == 3 and parts[0] == "bus=%d" % BUS:
                ids[parts[1]] += 1
                data = bytes.fromhex(parts[2][5:])
                if parts[1] == "id=0x300" and data[5] & 0x80:
                    seen[struct.unpack("<h", data[1:3])[0]] += 1
        check("real rpctl serve --dry-run: enabled 0x300 carry exactly the requests 0, +500 and -500 (%s)" % dict(seen),
              set(seen) == {0, 500, -500} and seen[0] >= 20)
        check("real rpctl serve --dry-run: every frame on bus %d, the IDs 0x300, 0x200, 0x400 and 0x600 (%s)" % (BUS, dict(ids)),
              set(ids) == {"id=0x300", "id=0x200", "id=0x400", "id=0x600"} and
              not any(l.startswith("bus=") and not l.startswith("bus=%d " % BUS) for l in text.splitlines()))
    else:
        check("rpctl and its Python are there", False)

    print("%d of %d checks passed" % (sum(checks), len(checks)))
    return 0 if all(checks) else 1


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seconds", type=float, help="how long the gamepad window is open, 10 to 300")
    p.add_argument("--tag", help="short name for the files, letters and digits, for example run1")
    p.add_argument("--torque-limit-pct", type=float, default=0.0,
                   help="the request at full stick in percent of 1 Nm, 0 to %g (default 0: LB engages, the stick asks for nothing)" % MAX_LIMIT_PCT)
    p.add_argument("--rp-cli", default=str(RP_CLI), help="folder of RetroPilot's rp_cli (default: $RP_CLI or ~/rp_cli)")
    p.add_argument("--rp-python", default=str(RP_PYTHON),
                   help="the Python that runs rp_cli's examples (default: $RP_PYTHON or ~/rp_venv/bin/python)")
    p.add_argument("--bus", type=int, choices=(0, 1, 2), default=BUS,
                   help="the Chimera bus the gateway's CAN1 is wired to (default %d, the wiring this was tested with)" % BUS)
    p.add_argument("--log-dir", default=str(ROOT / "logs"), help="where the files go (default: logs/ beside the scripts folder)")
    p.add_argument("--rehearse", action="store_true", help="serve with --dry-run: no USB device is opened, the relay stays off")
    p.add_argument("--check", action="store_true", help="only check that everything is in place; start nothing")
    p.add_argument("--self-test", action="store_true", help="check this script's own arithmetic and the real rpctl without a device")
    args = p.parse_args()

    set_paths(args.rp_cli, args.rp_python)
    if args.self_test:
        return self_test()
    try:
        limit_arg, limit_counts = steer_limit(args.torque_limit_pct)
    except ValueError as e:
        p.error(str(e))
    live = not args.rehearse
    problems = preflight(live)
    if problems:
        sys.exit("not started:\n  " + "\n  ".join(problems))

    if args.check:
        run = Run(None)
        run.say("check only: nothing is started, the relay is not touched")
        ok = run.tool("version") and run.tool("health")
        run.say("Chimera answers over USB" if ok else "Chimera does not answer over USB")
        run.say("gamepad: %s" % ", ".join(str(x) for x in sorted(Path("/dev/input").glob("js*"))))
        return 0 if ok else 2

    if args.seconds is None or not 10 <= args.seconds <= 300 or not args.tag or not args.tag.isalnum():
        p.error("--seconds (10 to 300) and --tag (letters and digits) are both needed")

    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M")
    logs = Path(args.log_dir).expanduser()
    logs.mkdir(parents=True, exist_ok=True)
    base = logs / ("%s_can1_%s" % (stamp, args.tag + ("_REHEARSAL" if args.rehearse else "")))
    csv_path, log_path, summary_path, dry_path = (Path(str(base) + s) for s in (".csv", "_run.log", "_summary.txt", "_dryframes.txt"))
    for path in (csv_path, log_path, summary_path, dry_path):
        if path.exists():
            sys.exit("%s exists already. Wait a minute or use another --tag." % path)

    def on_term(signum, _frame):
        raise KeyboardInterrupt("signal %d" % signum)
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGHUP, on_term)

    t0_ns = None
    result = 4
    with open(log_path, "w", encoding="utf-8") as logfile:
        run = Run(logfile)
        run.say("%s, tag %s: the gamepad window open for %.0f s, torque limit %g %% (gamepad.py --steer-limit %g, at most %d counts)" % (
            "REHEARSAL without hardware" if args.rehearse else "JOYSTICK RUN", args.tag, args.seconds, args.torque_limit_pct,
            limit_arg, limit_counts))
        if live and not (run.tool("version") and run.tool("health")):
            run.say("Chimera does not answer over USB. Nothing was started.")
            return 2
        dry_file = open(dry_path, "w", encoding="utf-8") if args.rehearse else None
        try:
            if live:
                run.recorder = run.start("the recorder", [RP_PYTHON, "-u", RECORDER, csv_path])
                time.sleep(0.7)
            t0_ns = time.monotonic_ns()

            def serve_sink(line):
                if dry_file is not None and line.startswith("bus="):
                    dry_file.write("%.1f %s\n" % ((time.monotonic_ns() - t0_ns) / 1e6, line))
                    return True
                return False
            serve_cmd = [RPCTL, "serve", "--bus", args.bus] + (["--relay-on"] if live else ["--dry-run"])
            run.serve = run.start("rpctl serve", serve_cmd, serve_sink,
                                  note=" (THE RELAY CLOSES, THE GATEWAY POWERS UP)" if live else " (dry: no USB device is opened)")
            run.say("serve started at monotonic clock %d ns; times in the summary count from here" % t0_ns)

            # serve alone first: is the gateway there and ready?
            deadline = time.monotonic() + SETTLE_S
            while time.monotonic() < deadline and run.serve.poll() is None:
                time.sleep(0.05)
            if run.serve.poll() is not None:
                run.say("rpctl serve ended by itself, exit code %s. The gamepad window is not opened." % run.serve.returncode)
                raise SystemExit
            if live:
                fb = feedback_rows(csv_path, args.bus)
                wait_until = time.monotonic() + 3.0
                while len(fb) < 50 and time.monotonic() < wait_until:
                    time.sleep(0.25)
                    fb = feedback_rows(csv_path, args.bus)
                recent = Counter(s for _, s, _ in fb[-50:])
                run.say("0x301 on bus %d so far: %d frames, by status %s; the last 50: %s" % (
                    args.bus, len(fb), dict(sorted(Counter(s for _, s, _ in fb).items())), dict(sorted(recent.items()))))
                if len(fb) < 50 or set(recent) != {0}:
                    run.say("THE BRIDGE IS NOT READY (status 0 in the last 50 frames of 0x301 is needed). The gamepad window "
                            "is not opened; recording 3 s more.")
                    time.sleep(3.0)
                    raise SystemExit
            run.pad = run.start("gamepad.py", [RP_PYTHON, "-u", GAMEPAD, "--mode", "torque", "--steer-limit", "%g" % limit_arg],
                                run.pad_sink)
            ready_by = time.monotonic() + 20
            while not run.pad_ready.is_set() and run.pad.poll() is None and time.monotonic() < ready_by:
                time.sleep(0.05)
            if not run.pad_ready.is_set():
                run.say("gamepad.py did not get ready (exit code %s). No gamepad run." % run.pad.poll())
                raise SystemExit
            run.say("THE GAMEPAD WINDOW IS OPEN for %.0f s. Click it once; LB held is enable." % args.seconds)
            chime(1)
            start = time.monotonic()
            warned = False
            while True:
                time.sleep(0.05)
                elapsed = time.monotonic() - start
                ended = [(name, proc.returncode) for name, proc in (("rpctl serve", run.serve), ("gamepad.py", run.pad),
                                                                    ("the recorder", run.recorder))
                         if proc is not None and proc.poll() is not None]
                if ended:
                    run.say("%s ended by itself after %.1f s, exit code %s" % (ended[0][0], elapsed, ended[0][1]))
                    break
                if not warned and elapsed >= args.seconds - WARN_S:
                    warned = True
                    run.say("%.0f s left: three chimes. LET GO OF THE STICK AND OF LB NOW." % WARN_S)
                    chime(3)
                if elapsed >= args.seconds:
                    run.say("time is up after %.1f s" % elapsed)
                    result = 0
                    break
        except KeyboardInterrupt as e:
            run.say("interrupted (%s)" % (e or "Ctrl-C"))
        except SystemExit:
            pass
        finally:
            run.stop_all(live)
            time.sleep(0.3)                      # the readers of the three programs write their last lines
            if dry_file is not None:
                dry_file.close()
            if live:
                run.tool("health")
            said = {k: v for k, v in run.pad_lines.items() if v}
            if said:
                run.say("gamepad.py's state lines, by their first word: %s" % dict(sorted(said.items())))

    with open(summary_path, "w", encoding="utf-8") as f:
        def out(text):
            print(text)
            f.write(text + "\n")
        if live and csv_path.exists():
            can1_summary.summarize(str(csv_path), t0_ns, out, ref_name="the start of serve")
            got = joystick_summary(csv_path, t0_ns, limit_counts, out, args.bus)
            if got["over_limit"] or got["last_enable"]:
                result = 4
        elif dry_path.exists():
            got = dry_summary(dry_path, limit_counts, out)
            if got["over_limit"]:
                result = 4
    print("\nfiles: %s" % ", ".join(x.name for x in (csv_path, log_path, summary_path, dry_path) if x.exists()))
    return result


if __name__ == "__main__":
    sys.exit(main())
