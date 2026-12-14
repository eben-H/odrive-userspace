#!/usr/bin/env python3
"""Summarise a CAN capture made by rp_cli's examples/log_can.py.

Reads the CSV and prints what was on the bus and what the gateway's feedback
message 0x301 said: status code, torque field, missing frames. Touches no hardware.

    python3 scripts/can1_summary.py logs/<capture>.csv
    python3 scripts/can1_summary.py --self-test

The checksum, status code and counter are worked out here from the raw bytes
(layout in docs/CAN-INTERFACE.md) and compared with the columns the recorder
decoded by itself.

Times: the recorder stamps a frame when the PC reads it from USB, in batches.
They are good to a few tens of milliseconds, not better. Frames that went
missing are counted from the counter in 0x301, not from the times.
"""
import argparse
import csv
import statistics
import struct
import sys
from collections import Counter, OrderedDict

FEEDBACK_ID = 0x301
STATUS_NAMES = {
    0: "ready or engaged", 1: "bad checksum on 0x300", 3: "CAN fault, latched",
    4: "waiting or engaging", 5: "no 0x300 for 100 ms", 6: "bad layout of 0x300",
    7: "counter of 0x300 out of sequence", 8: "S1 axis error, or engaging too long",
    9: "S1 heartbeat or torque reply stale", 10: "S1 check failed",
}


def crc8(data):
    """CRC-8, polynomial 0x1D, start 0xFF, result inverted."""
    crc = 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1D) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc ^ 0xFF


def self_test():
    # Known good 0x301 and 0x300 frames.
    vectors = ["4200080008000050", "5f00080008000051", "c500080008000070", "9200080008000041",
               "86e803000080", "100000000000", "370000000003"]
    bad = [v for v in vectors if crc8(bytes.fromhex(v)[1:]) != bytes.fromhex(v)[0]]
    print("checksum self-test: %d of %d known frames check out" % (len(vectors) - len(bad), len(vectors)))
    return 1 if bad else 0


def ms(ns_from, ns_to):
    return (ns_to - ns_from) / 1e6


def summarize_command(rows, ref_ns, out):
    """The command 0x300 as the Chimera sent it (its transmit receipts in the capture)."""
    COMMAND_ID = 0x300
    cmd = [r for r in rows if int(r["can_id"], 16) == COMMAND_ID and r["extended"] == "False" and r["remote"] == "False"]
    written = [r for r in cmd if r["direction"] == "usb_write"]
    receipts = [r for r in cmd if r["direction"] == "tx_receipt"]
    if not written and not receipts:
        return
    out("")
    out("0x300, the command from the laptop:")
    out("  acknowledged on the bus (tx_receipt): %d, on bus %s" % (
        len(receipts), ", ".join("%s (%d)" % kv for kv in Counter(r["bus"] for r in receipts).items()) or "-"))
    for name, group in (("handed over", written), ("acknowledged", receipts)):
        if group:
            out("  %s: first at %.0f ms, last at %.0f ms" % (name, ms(ref_ns, int(group[0]["monotonic_ns"])),
                                                           ms(ref_ns, int(group[-1]["monotonic_ns"]))))
    for name, group in (("handed over", written), ("acknowledged", receipts)):
        if not group:
            continue
        wrong = enabled = torque = 0
        for r in group:
            data = bytes.fromhex(r["data_hex"])
            if len(data) != 6 or crc8(data[1:]) != data[0] or data[3:5] != bytes(2) or data[5] & 0x70:
                wrong += 1
                continue
            enabled += 1 if data[5] & 0x80 else 0
            torque += 1 if data[1:3] != bytes(2) else 0
        out("  of the %d %s: enable set in %d, torque other than zero in %d, wrong length, layout or checksum in %d" % (
            len(group), name, enabled, torque, wrong))
    jumps = 0
    gaps = []
    for a, b in zip(receipts, receipts[1:]):
        ca, cb = bytes.fromhex(a["data_hex"]), bytes.fromhex(b["data_hex"])
        if len(ca) == 6 and len(cb) == 6 and (cb[5] - ca[5] - 1) & 0xF:
            jumps += 1
        gaps.append(ms(int(a["monotonic_ns"]), int(b["monotonic_ns"])))
    if gaps:
        out("  acknowledged frames: places where the counter jumps: %d. Time between them, ms: median %.1f, longest %.1f; "
            "gaps of 50 ms or more: %d, of 100 ms or more (the bridge then reports status 5): %d" % (
                jumps, statistics.median(gaps), max(gaps), sum(1 for g in gaps if g >= 50), sum(1 for g in gaps if g >= 100)))

    if not any(r.get("phase") for r in rows):
        return
    out("")
    out("0x301 status by part of the run (good frames only):")
    phases = OrderedDict()
    for r in rows:
        if int(r["can_id"], 16) != FEEDBACK_ID or r["direction"] != "rx":
            continue
        data = bytes.fromhex(r["data_hex"])
        if len(data) == 8 and crc8(data[1:]) == data[0]:
            phases.setdefault(r.get("phase") or "?", Counter())[data[7] >> 4] += 1
    for phase, counts in phases.items():
        out("  %-10s %s" % (phase, dict(sorted(counts.items()))))
    if receipts:
        first_ack, last_ack = int(receipts[0]["monotonic_ns"]), int(receipts[-1]["monotonic_ns"])
        after = Counter()
        first_zero = None
        for r in rows:
            if int(r["can_id"], 16) != FEEDBACK_ID or r["direction"] != "rx":
                continue
            t = int(r["monotonic_ns"])
            data = bytes.fromhex(r["data_hex"])
            if len(data) != 8 or crc8(data[1:]) != data[0] or not first_ack <= t <= last_ack:
                continue
            status = data[7] >> 4
            if first_zero is None and status == 0:
                first_zero = t
            if first_zero is not None:
                after[status] += 1
        if first_zero is None:
            out("  between the first and the last acknowledged 0x300: status 0 never came")
        else:
            out("  first status 0: %.0f ms after the first acknowledged 0x300. From then to the last acknowledged 0x300: %s" % (
                ms(first_ack, first_zero), dict(sorted(after.items()))))

    # Enable.
    def enabled(r):
        data = bytes.fromhex(r["data_hex"])
        return len(data) == 6 and bool(data[5] & 0x80)
    on_written = [r for r in written if enabled(r)]
    on_acked = [r for r in receipts if enabled(r)]
    if not on_written and not on_acked:
        return
    out("")
    out("enable (bit 7 of the last byte of 0x300):")
    out("  frames with enable set, acknowledged: %d" % len(on_acked))
    if not on_acked:
        out("  none was acknowledged, so the bridge never had enable")
        return
    t_on, t_off = int(on_acked[0]["monotonic_ns"]), int(on_acked[-1]["monotonic_ns"])
    later = [r for r in receipts if int(r["monotonic_ns"]) > t_off]
    t_clear = int(later[0]["monotonic_ns"]) if later else None
    out("  first acknowledged at %.0f ms, last at %.0f ms: %.2f s. First acknowledged frame with enable clear after "
        "that: %s" % (ms(ref_ns, t_on), ms(ref_ns, t_off), (t_off - t_on) / 1e9,
                      "none" if t_clear is None else "%.0f ms" % ms(ref_ns, t_clear)))
    stretches = sum(1 for a, b in zip(receipts, receipts[1:]) if enabled(b) and not enabled(a)) + (1 if enabled(receipts[0]) else 0)
    out("  unbroken stretches of enabled frames: %d" % stretches)
    good = []
    for r in rows:
        if int(r["can_id"], 16) != FEEDBACK_ID or r["direction"] != "rx":
            continue
        data = bytes.fromhex(r["data_hex"])
        if len(data) == 8 and crc8(data[1:]) == data[0]:
            good.append((int(r["monotonic_ns"]), data[7] >> 4, data[3] | (data[4] << 8)))
    during = [g for g in good if t_on <= g[0] <= (t_clear if t_clear is not None else t_off)]
    out("  0x301 from the first acknowledged enabled frame to the first one with enable clear again: %d frames, status %s"
        % (len(during), dict(sorted(Counter(g[1] for g in during).items()))))
    changes, last = [], None
    for t, status, _ in during:
        if status != last:
            changes.append("+%.0f ms: %d" % (ms(t_on, t), status))
            last = status
    out("    every change, counted from the first acknowledged enabled frame: %s" % ", ".join(changes[:30])
        + (" ... %d more" % (len(changes) - 30) if len(changes) > 30 else ""))
    first_four = next((t for t, status, _ in during if status == 4), None)
    steady = None
    run_start, run_len = None, 0
    for t, status, _ in during:
        if first_four is None or t < first_four:
            continue
        if status == 0:
            run_start = t if run_len == 0 else run_start
            run_len += 1
            if run_len == 10:
                steady = run_start
                break
        else:
            run_len = 0
    out("    first status 4: %s. Steady status 0 (ten frames in a row after a 4), which is the bridge engaged: %s" % (
        "never" if first_four is None else "+%.0f ms" % ms(t_on, first_four),
        "never" if steady is None else "from +%.0f ms" % ms(t_on, steady)))
    if steady is not None:
        held = [g for g in during if g[0] >= steady]
        out("    from there to the end of enable: %d frames, status %s; torque field lowest %d, highest %d (2048 is zero)" % (
            len(held), dict(sorted(Counter(g[1] for g in held).items())), min(g[2] for g in held), max(g[2] for g in held)))
    if t_clear is not None:
        after_clear = [g for g in good if t_clear < g[0] <= t_clear + 1_000_000_000]
        changes, last = [], None
        for t, status, _ in after_clear:
            if status != last:
                changes.append("+%.0f ms: %d" % (ms(t_clear, t), status))
                last = status
        out("  in the second after the first frame with enable clear: %d frames of 0x301, status %s; changes: %s" % (
            len(after_clear), dict(sorted(Counter(g[1] for g in after_clear).items())), ", ".join(changes) or "-"))

    # Torque.
    def torque_of(r):
        data = bytes.fromhex(r["data_hex"])
        return struct.unpack("<h", data[1:3])[0] if len(data) == 6 else 0
    if not any(torque_of(r) for r in written + receipts):
        return
    out("")
    out("torque (bytes 1 and 2 of 0x300: 10000 is 100 %, 1 Nm; in the torque field of 0x301 2048 is zero and 10 counts are 1 %):")
    out("  frames with a torque other than zero, acknowledged: %d; of them with enable clear: %d" % (
        sum(1 for r in receipts if torque_of(r)),
        sum(1 for r in receipts if torque_of(r) and not enabled(r))))
    start = steady if steady is not None else t_on
    end = t_clear if t_clear is not None else t_off
    parts = []                                  # [first receipt, request in counts, frames]
    for r in receipts:
        t = int(r["monotonic_ns"])
        if not start <= t < end or not enabled(r):
            continue
        if parts and parts[-1][1] == torque_of(r):
            parts[-1][2] += 1
        else:
            parts.append([t, torque_of(r), 1])
    out("  acknowledged enabled frames from the bridge engaged to the end of enable, by request. Times count from the first "
        "acknowledged enabled frame. The torque field follows the request by two to four frames, so the mean leaves "
        "out the first 4 frames of each part:")
    if len(parts) > 40:
        # A request that changes from frame to frame (the gamepad's ramp): a line for each value says nothing.
        out("    %d different stretches (a request that moves, as from the gamepad): not listed one by one" % len(parts))
        return
    for i, (t, counts, frames) in enumerate(parts):
        until = parts[i + 1][0] if i + 1 < len(parts) else end
        inside = [g for g in good if t <= g[0] < until]
        fields = [g[2] for g in inside]
        late = fields[4:]
        out("    +%5.0f ms to +%5.0f ms: request %+5d (%+5.1f %%, asks for %4d in the torque field), %3d frames of 0x300; "
            "0x301: %3d frames, status %s, torque field %s" % (
                ms(t_on, t), ms(t_on, until), counts, counts / 100, 2048 + counts // 10 if counts >= 0 else 2048 - (-counts) // 10,
                frames, len(inside), dict(sorted(Counter(g[1] for g in inside).items())),
                "-" if not fields else "lowest %d, highest %d, mean %s" % (
                    min(fields), max(fields), "%.1f (%+.1f from 2048)" % (sum(late) / len(late), sum(late) / len(late) - 2048)
                    if late else "-")))


def summarize(path, t0_ns=None, out=print, ref_name=None):
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    out("capture: %s" % path)
    if not rows:
        out("no frames in the file")
        return {"rows": 0, "feedback": 0}

    first_ns = int(rows[0]["monotonic_ns"])
    last_ns = int(rows[-1]["monotonic_ns"])
    span_s = (last_ns - first_ns) / 1e9
    ref_ns = t0_ns if t0_ns is not None else first_ns
    ref_name = ref_name or ("the start of rpctl" if t0_ns is not None else "the first recorded frame")
    out("frames recorded: %d over %.1f s. Times below are counted from %s." % (len(rows), span_s, ref_name))
    if t0_ns is not None:
        out("first frame of any kind: %.0f ms" % ms(ref_ns, first_ns))
    lost = sum(int(r["lost_before"] or 0) for r in rows)
    out("recorder: first sequence number %s (frames published before it connected), "
        "frames lost between rpctl and the recorder afterwards: %d" % (rows[0]["sequence"], lost))

    out("")
    out("what was on the bus:")
    groups = OrderedDict()
    for r in rows:
        key = (r["bus"], r["can_id"], r["direction"])
        g = groups.setdefault(key, {"n": 0, "dlc": Counter(), "first": int(r["monotonic_ns"])})
        g["n"] += 1
        g["dlc"][r["dlc"]] += 1
    out("  %-4s %-7s %-11s %8s %9s  %-8s %s" % ("bus", "ID", "direction", "frames", "per sec", "length", "first seen, ms"))
    for (bus, can_id, direction), g in sorted(groups.items(), key=lambda kv: (kv[0][0], int(kv[0][1], 16), kv[0][2])):
        rate = g["n"] / span_s if span_s > 0 else float("nan")
        out("  %-4s %-7s %-11s %8d %9.1f  %-8s %.0f" % (
            bus, can_id, direction, g["n"], rate, ",".join(sorted(g["dlc"])), ms(ref_ns, g["first"])))

    fb = [r for r in rows if int(r["can_id"], 16) == FEEDBACK_ID and r["direction"] == "rx"
          and r["extended"] == "False" and r["remote"] == "False"]
    out("")
    if not fb:
        out("0x301: none received")
        summarize_command(rows, ref_ns, out)
        return {"rows": len(rows), "feedback": 0}

    buses = Counter(r["bus"] for r in fb)
    out("0x301 from the gateway: %d frames, on bus %s" % (len(fb), ", ".join("%s (%d)" % kv for kv in buses.items())))
    if len(buses) > 1:
        # Two of Chimera's buses joined: every frame is seen twice. Count each frame once.
        keep = min(buses, key=int)
        fb = [r for r in fb if r["bus"] == keep]
        out("  seen on more than one Chimera bus (buses joined?): everything below is from bus %s alone, %d frames"
            % (keep, len(fb)))
    out("  first at %.0f ms, last at %.0f ms" % (ms(ref_ns, int(fb[0]["monotonic_ns"])), ms(ref_ns, int(fb[-1]["monotonic_ns"]))))

    wrong_len = bad_crc = disagree_crc = disagree_status = 0
    fixed, torque, tail = Counter(), Counter(), Counter()
    seq = []          # (monotonic_ns, status, counter) of frames with good length and checksum
    for r in fb:
        data = bytes.fromhex(r["data_hex"])
        if len(data) != 8:
            wrong_len += 1
            continue
        good = crc8(data[1:]) == data[0]
        if r.get("checksum_valid") not in ("", None) and (r["checksum_valid"] == "True") != good:
            disagree_crc += 1
        if not good:
            bad_crc += 1
            continue
        status, counter = data[7] >> 4, data[7] & 0xF
        if r.get("steer_state") not in ("", None) and int(float(r["steer_state"])) != status:
            disagree_status += 1
        fixed[data[1] | (data[2] << 8)] += 1
        torque[data[3] | (data[4] << 8)] += 1
        tail[data[5] | (data[6] << 8)] += 1
        seq.append((int(r["monotonic_ns"]), status, counter))

    out("  length other than 8 bytes: %d. Checksum wrong: %d. Good frames: %d" % (wrong_len, bad_crc, len(seq)))
    out("  recorder's own decoding disagrees with this script: checksum %d times, status %d times" % (disagree_crc, disagree_status))
    if not seq:
        summarize_command(rows, ref_ns, out)
        return {"rows": len(rows), "feedback": len(fb), "good": 0}
    out("  fixed field (bytes 1, 2), expected 2048: %s" % dict(sorted(fixed.items())))
    lo, hi = min(torque), max(torque)
    out("  torque field (bytes 3, 4), 2048 is zero: lowest %d, highest %d, %d different values" % (lo, hi, len(torque)))
    out("  bytes 5, 6, expected 0: %s" % dict(sorted(tail.items())))

    out("")
    out("status code (high nibble of byte 7), every change:")
    changes = []
    last = None
    for t, status, _ in seq:
        if status != last:
            changes.append((t, status))
            last = status
    for t, status in changes[:60]:
        out("  %9.0f ms: status %d  (%s)" % (ms(ref_ns, t), status, STATUS_NAMES.get(status, "not a known code")))
    if len(changes) > 60:
        out("  ... %d more changes" % (len(changes) - 60))
    totals = Counter(s for _, s, _ in seq)
    out("  frames per status: %s" % dict(sorted(totals.items())))

    out("")
    out("missing 0x301 frames, from the counter (low nibble of byte 7, one higher on each frame):")
    skips = []
    for (t_a, _, c_a), (t_b, _, c_b) in zip(seq, seq[1:]):
        missing = (c_b - c_a - 1) & 0xF
        if missing:
            skips.append((t_b, missing, ms(t_a, t_b)))
    if lost:
        out("  careful: the recorder itself lost frames (see above), so not every gap is the gateway's")
    out("  places where the counter jumps: %d, frames missing there (at least): %d" % (len(skips), sum(m for _, m, _ in skips)))
    for t, missing, gap in skips[:40]:
        out("    at %9.0f ms: %d missing, %.0f ms since the frame before" % (ms(ref_ns, t), missing, gap))
    if len(skips) > 40:
        out("    ... %d more" % (len(skips) - 40))
    span_fb = (seq[-1][0] - seq[0][0]) / 1e9
    if span_fb > 0:
        out("  0x301 rate: %.2f per second over %.1f s (100 expected)" % ((len(seq) - 1) / span_fb, span_fb))
    gaps = [ms(a[0], b[0]) for a, b in zip(seq, seq[1:])]
    if gaps:
        out("  time between recorded 0x301 frames, ms: median %.1f, longest %.1f (USB batches, see the note in this script)" % (
            statistics.median(gaps), max(gaps)))
    summarize_command(rows, ref_ns, out)
    return {"rows": len(rows), "feedback": len(fb), "good": len(seq), "changes": changes,
            "skips": len(skips), "lost": lost, "statuses": dict(totals)}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("csv", nargs="?", help="capture written by log_can.py")
    p.add_argument("--t0-ns", type=int, default=None, help="monotonic clock value to count times from (rpctl start)")
    p.add_argument("--self-test", action="store_true", help="check the checksum routine against known frames and stop")
    args = p.parse_args()
    if args.self_test:
        return self_test()
    if not args.csv:
        p.error("give a CSV file, or --self-test")
    summarize(args.csv, args.t0_ns)
    return 0


if __name__ == "__main__":
    sys.exit(main())
