# ODrive S1 torque control through Chimera and GatewayV2

This repository lets you drive an ODrive S1 motor controller with torque commands sent over CAN, using a RetroPilot Chimera as the PC interface and a RetroPilot GatewayV2 as the bridge to the ODrive. It contains the compiled bridge firmware for the GatewayV2, scripts that run a gamepad as the command source, and what we measured when we tested the chain on a bench.

**Status: development firmware, bench-tested only.** Everything here was tested in December 2026 with one bare motor clamped to a bench, nothing on its shaft, and torque requests of at most 10 % (0.1 Nm). It has not been run in a vehicle, under load, or above 10 %. The bridge has no driver-torque sensor and no override detection. Read [Caveats](#caveats-from-our-testing) before you power anything.

## How it fits together

```
gamepad ──USB──> PC (rp_cli) ──USB──> Chimera ──CAN, 500 kbit/s──> GatewayV2 ──CAN, 250 kbit/s──> ODrive S1 ──> motor
                                         │                            (this firmware)
                                         └── switched 12 V ──────────> GatewayV2 power
```

- The PC sends the steering command, CAN message `0x300`: an enable bit and a torque request. 100 % is 1 Nm at the motor shaft.
- The GatewayV2 checks the ODrive, puts it into closed-loop torque control while `0x300` carries enable, and passes the torque request on. It sets a 0.2 s watchdog in the ODrive, so the ODrive stops by itself if the gateway goes away.
- The GatewayV2 reports back in `0x301`, 100 times a second: a status code and the ODrive's torque estimate.
- The gateway only has power while a program on the PC holds the Chimera's relay on. Starting a run powers the gateway; ending it cuts the gateway's power.

## What is in this repository

| Path | What it is |
|---|---|
| `firmware/` | The compiled GatewayV2 firmware as a ZIP for the web flasher, with checksums. No source code. |
| `scripts/joystick_run.py` | Runs the gamepad path with a time limit and a torque limit, records every CAN frame, and writes a summary. |
| `scripts/can1_summary.py` | Summarises a recorded capture: status codes, torque field, missing frames. |
| `scripts/gateway_version.py` | Reads the firmware version text from the GatewayV2 over USB, to confirm what is flashed. |
| `joystick_demo.sh` | One-line starter: the gamepad for 300 s with a 10 % torque limit. |
| `docs/ODRIVE-S1-SETTINGS.md` | Every ODrive S1 setting of our bench, which of them the bridge requires, and links to ODrive's documentation. |
| `docs/CAN-INTERFACE.md` | The two CAN messages, every status code, and what the gateway sends to the ODrive. |
| `docs/TEST-SUMMARY.md` | What we tested, with dates and numbers, and what we did not test. |
| `examples/` | The summary of our own joystick run, to compare yours with. |

Not included: RetroPilot's `rp_cli` (the PC tools `rpctl`, `gamepad.py` and `log_can.py` that the scripts start). You need it from RetroPilot. We used it at commit `a56af75`.

## Safety first

- **The motor turns, and fast.** With 10 % asked, our bare motor ran up to the ODrive's speed limit, 10 turns a second, in about a second. On the M8325s the outer case is the part that turns. Keep wires, fingers and loose parts away from it, and clamp the base.
- **Stopping removes the drive current. It does not brake.** When enable goes away the ODrive goes to IDLE and the motor coasts.
- **To stop: let go of LB.** Clicking another window or pressing Esc in the gamepad window does the same.
- Set a low velocity limit and a sensible current limit in the ODrive before the first run. They are your protection, not the bridge's: the bridge passes the torque request on without a ramp or a limit of its own.
- ODrive requires a USB isolator whenever its USB port and DC power are used together. In all our CAN tests no USB cable was plugged into the S1.

## What you need

Hardware, as we tested it:

- ODrive S1, hardware version 5.2.0, with the ODrive M8325s 100KV motor and the S1's onboard encoder. The bridge checks the motor's torque constant and **refuses any other motor** (see below).
- A DC supply for the S1 (ours: 24 V, limited to 5 A) and a brake resistor on the S1 (ours: 2 ohm, 50 W).
- RetroPilot GatewayV2 and RetroPilot Chimera (ours ran Chimera firmware `v1.0.0-DEV-940fd48f-DEBUG`).
- A 12 V supply for the Chimera, with a fuse behind its BATT+ input, and its IGN pin on 12 V. Without the fuse the switched 12VR output stays off; without IGN on 12 V the Chimera's CAN does not work.
- A 120 ohm resistor for the command bus.
- A PC with Linux (ours: Ubuntu 24.04), Google Chrome for flashing, and an Xbox-style USB gamepad.
- Recommended: a USB isolator in the Chimera's USB cable. The ODrive's CAN is not isolated from its power ground, so the PC is otherwise joined to the motor supply's ground through the Chimera.

Software:

- RetroPilot `rp_cli`, built (`build/rpctl`), with a Python environment for its examples that has `pygame-ce`, `pyzmq` and `pycapnp` (we ran 2.5.8, 27.3.0 and 2.2.4).
- Python 3 for the scripts here. They use only the standard library, plus the system's `libusb-1.0` for `gateway_version.py`.
- On Linux, a udev rule that gives your user access to the Chimera, for example `SUBSYSTEM=="usb", ATTR{idVendor}=="bbaa", ATTR{idProduct}=="ddcc", TAG+="uaccess"`.

## Wiring

This is the wiring everything here was tested with. The scripts default to it.

| From | To | Notes |
|---|---|---|
| Chimera 12VR | GatewayV2 12V | Switched by the Chimera's relay: the gateway's only power. |
| Chimera GND | GatewayV2 GND | |
| Chimera BUS 2, CAN-H and CAN-L | GatewayV2 CAN-H1 and CAN-L1 | The command bus, 500 kbit/s. Put the 120 ohm resistor across this pair; the gateway has no terminator of its own on CAN1. |
| Chimera BUS 0, CAN-H and CAN-L | Chimera BUS 1, CAN-H and CAN-L | Two loop wires. See the note below. |
| GatewayV2 CAN-H3 and CAN-L3 | ODrive S1 CAN-H and CAN-L (connector J11) | The ODrive's bus, 250 kbit/s, Classic CAN. A terminator at each end: 60 ohms between the two wires with everything off. **CAN2 on the gateway is not used.** |
| Chimera GND | Ground at the S1's DC- | One ground reference for both CAN buses. |

Why the loop wires: the Chimera sends four messages of its own on BUS 0. If nothing on BUS 0 acknowledges them, its send queue fills up and it stops accepting commands from the PC (`rpctl` then fails with `LIBUSB_ERROR_TIMEOUT`). Joined to BUS 1, the Chimera acknowledges itself. Putting the gateway on BUS 2 keeps those four messages off the gateway's bus.

If you wire the gateway to another Chimera bus, pass `--bus` to `joystick_run.py`. **`rpctl serve` sends on bus 0 unless it is told otherwise.** We have not tested this firmware with the gateway on bus 0, sharing it with the Chimera's own messages.

Set all three Chimera buses to 500 kbit/s (we used RetroPilot's configuration page, `coreconfig.retropilot.org`), with relay supervision off. That page and `rpctl` cannot hold the Chimera at the same time.

## Prepare the ODrive S1

**For detailed instructions on wiring, configuring and calibrating the ODrive, go to ODrive's own documentation: https://docs.odriverobotics.com/ (start with the getting-started guide) and the web GUI at https://gui.odriverobotics.com/.** This section only says what the bridge needs. The complete list of settings on our bench, setting by setting, with links to the relevant ODrive pages, is in [`docs/ODRIVE-S1-SETTINGS.md`](docs/ODRIVE-S1-SETTINGS.md).

Do the configuration in the ODrive web GUI, **with the CAN cable to the gateway unplugged**: while connected and powered, the gateway asks the S1 for IDLE a hundred times a second, which fights calibration and any use from the GUI.

| Setting | Value | Why |
|---|---|---|
| Hardware and firmware | S1 hardware 5.2.0; firmware 0.6.8 to 0.6.12-1 | The bridge reads the version and engages with no other. Prefer 0.6.12-1 or 0.6.11-1: ODrive's changelog says plain 0.6.12 can drop CAN messages. Ours reported 0.6.12. |
| Motor | M8325s 100KV preset, calibrated, no errors | The bridge reads the torque constant and accepts only 0.0822 to 0.0838 Nm/A. Another motor gives status 10, latched. |
| CAN | Enabled, node ID 0, 250000 bit/s | Fixed in the firmware. |
| Cyclic messages | Heartbeat every 100 ms | The bridge needs the heartbeat. Ours also still sent encoder estimates every 10 ms and two more messages every second; that worked in every run. |
| Watchdog | Disabled in the saved configuration | The bridge switches a 0.2 s watchdog on in RAM at every start. Saved as enabled, it would trip whenever the S1 runs without the gateway. |
| Startup | Idle at power-up, closed-loop on startup off | The bridge engages from IDLE only. |
| Velocity limit | Low for first tests, torque-mode velocity limit on | Ours was 10 turns/s and the motor reached it. |
| Current limit | As needed | 1 Nm needs about 12 A with this motor. We never asked for more than 0.1 Nm. |

The bridge does not calibrate, save configuration, or clear ODrive errors. It sets torque control with passthrough input each time it engages.

Calibrate the S1 as ODrive's getting-started guide describes, with the rotor free to turn, and save the configuration afterwards. An uncalibrated S1 will not enter closed loop.

## Flash the GatewayV2

Flash the ZIP in `firmware/` to the **GatewayV2**, not to the ODrive.

1. Put the GatewayV2 into hardware DFU mode with its BOOT and RESET buttons.
2. Open `https://flash.retropilot.org` in Chrome and connect the DFU device.
3. Choose the ZIP under "Or upload your own", then select `odrive_steer`.
4. Press Flash Firmware and wait for **both** writes, application and bootstub.
5. Reset or power-cycle the gateway with BOOT released.

To confirm, plug a USB cable into the gateway (it starts on USB power alone) and run:

```
python3 scripts/gateway_version.py
```

It should print `v1.0.0-DEV-960fed36-DEBUG`. Then **unplug the gateway's USB cable again**: a running GatewayV2 has the same USB identity as the Chimera (`bbaa:ddcc`), `rpctl` takes the first such device it finds, and the gateway firmware accepts a USB request that restarts it into its bootloader. `joystick_run.py` refuses to start while a second such device is plugged in.

On USB power alone the gateway reports status 3, because its ODrive-side bus cannot work without 12 V. Judge the firmware only when it is powered from 12 V.

The compiled files in the ZIP are byte for byte the ones we tested. The ZIP itself was put together for this repository; check it against `firmware/SHA256SUMS.txt`.

## Run it

Tell the scripts where `rp_cli` is if it is not in `~/rp_cli`:

```
export RP_CLI=/path/to/rp_cli
export RP_PYTHON=/path/to/venv/bin/python     # the Python with pygame-ce, pyzmq, pycapnp
```

**1. Check.** Reads the Chimera's version and health, starts nothing:

```
python3 scripts/joystick_run.py --check
```

**2. Rehearse.** Everything runs, but `rpctl` opens no USB device and the relay stays off. Use it to learn the window and the buttons:

```
python3 scripts/joystick_run.py --rehearse --seconds 30 --tag try1 --torque-limit-pct 10
```

**3. Restart the ODrive.** Switch its supply off, wait five seconds, switch it on. This clears any error left from the last time the gateway lost power. Start the run soon after.

**4. First live run, zero torque.** With the default limit of 0, LB engages the bridge and the stick asks for nothing:

```
python3 scripts/joystick_run.py --seconds 60 --tag run1
```

You should hear the Chimera's relay click, see the gamepad window open after about three seconds, and, while you hold LB, hear the motor hiss briefly. It should not turn.

**5. A run with torque.**

```
python3 scripts/joystick_run.py --seconds 120 --tag run2 --torque-limit-pct 10
```

or `./joystick_demo.sh`, which is the same for 300 s.

The controls:

| Control | What it does |
|---|---|
| LB, held | Enable. Only while the gamepad window is the selected window. |
| Left stick, left or right | Torque request, up to the limit at full stick. Left is positive. |
| Let go of LB | Zero torque and IDLE at once. |
| Esc in the window, or Ctrl-C in the terminal | Ends the run in the right order. |

The stick is smoothed: after a full push the request takes about a second to reach the limit, and about a second to run out after you let the stick go. Letting go of LB is immediate.

The window's top line reads `DISABLED - hold LB to enable`, `ENABLED`, or `DISABLED - focus this window and hold LB`. One chime means the window is open; three chimes mean five seconds are left, so let go of the stick and of LB.

The script always ends the same way: the gamepad program first, `rpctl serve` a second and a half later, then the recorder. That order matters. **Do not stop `rpctl serve` yourself while LB is held:** the relay opens, the gateway loses power in mid-engagement, and the ODrive is left to its watchdog.

The script does not open the gamepad window unless the gateway's last fifty feedback frames all say status 0. If the window does not open, read the run log: it prints the status codes it saw.

**Afterwards** the capture, a run log and a summary are in `logs/`. Compare the summary with `examples/joystick-run-summary-2026-12-14.txt`. Switch the ODrive's supply off when you are done.

## What a good run looks like

From our run of 2026-12-14, 120 s with a 10 % limit:

- Status 7 once and 4 for a moment at the start, then status 0. Status 4 for 0.14 s at each press of LB, then 0. No other status in 123 s.
- Every `0x301` present (none missing by its counter) and every `0x300` acknowledged, 20 ms apart.
- The torque field of `0x301` follows the request: +0.095 to +0.102 Nm for +0.1 Nm asked, -0.094 to -0.099 Nm for -0.1 Nm asked.
- The motor reached 9.96 turns a second, the ODrive's limit of 10, and the ODrive then reduced its torque by itself.

## Caveats from our testing

Each of these was measured on our bench with this firmware unless it says otherwise. Details and dates are in `docs/TEST-SUMMARY.md`.

**Motor behaviour**

- **At 0.1 Nm the bare motor does not always start.** In 5 of 16 full pushes of the stick the rotor stayed where it was for up to 1.4 s; at 0.05 Nm it did not move at all. It needs somewhere between 0.05 and more than 0.1 Nm to leave a resting position, depending on where it rests. We have not tested above 0.1 Nm.
- A positive request turns the motor's case clockwise, seen from the end opposite the S1 board. Which way that is in your machine depends on how you mount it.
- Once moving, a free rotor accelerates until the ODrive's velocity limit stops it.

**What the bridge does when something goes away**

- **Enable removed:** zero torque and IDLE to the ODrive at the gateway's next 10 ms tick. Status stays 0.
- **Command stops arriving:** the bridge keeps sending the last torque for about a tenth of a second, then reports status 5 and sends zero torque and IDLE.
- **Command comes back still carrying enable:** the bridge engages again by itself, 0.2 s later. It does not wait for enable to be cleared first.
- **Gateway loses power while engaged:** it sends nothing more, not even an IDLE request. The ODrive's watchdog stops the motor: still driving 0.14 s after the gateway's last message, stopped at 0.25 s. The ODrive then **keeps a watchdog error** until it is restarted or its errors are cleared, and the bridge reports status 8 until then.
- **ODrive loses its supply, or its CAN wires come off:** status 3, latched. It stays after the ODrive is back. Only a gateway reset or power cycle clears it.
- **Command bus interrupted:** status 3, latched, after an interruption of 0.4 s; by the firmware's design a single missed acknowledgement is enough. A loose contact on the Chimera-to-gateway wires stops everything until the gateway is reset.
- **While the command bus is gone, the gateway sends the ODrive zero torque but its IDLE requests do not get out.** In our test the ODrive was sent to IDLE when the bus came back after 0.4 s. An engaged ODrive with the command bus gone for long was not measured; expect it to stay in closed loop at zero torque until its watchdog or the returning bus ends that.

**Reading the feedback**

- **The torque field of `0x301` is not live once the bridge is not engaged.** It keeps the ODrive's last estimate: after an engagement that ended under torque it stayed at +0.04 Nm with the motor idle.
- With zero torque asked, the torque field wobbles by 10 to 20 counts (0.01 to 0.02 Nm) while engaged.
- Status 8 for about half a second as the ODrive powers up is normal: it reports that it is still starting.
- There are two different "8"s: status 8 in `0x301` means the ODrive reports a problem; state 8 in the ODrive's own heartbeat means it is driving the motor.

**Starting and stopping**

- Starting a run resets the gateway, because it powers it. That is also what clears a latched status 3.
- Ending a run cuts the gateway's power. If the ODrive is idle at that moment its watchdog still runs out; in our tests that error cleared by itself when the gateway returned, but restart the ODrive before each run to be sure.
- With the ODrive powered and the gateway off, the ODrive cannot send on its bus at all. Keep the time between powering the ODrive and starting a run short.

**Tools**

- `joystick_run.py` does not watch the feedback during a run and take enable away. Your hand on LB is the interlock.
- By its design `rpctl serve` stops itself if the PC falls more than 40 ms behind, which ends the run and cuts the gateway's power. It did not happen in our runs.
- The scripts are tested on Ubuntu 24.04 only.

**Scope**

- One bench, one S1, one motor, no load, at most 10 % torque, runs of at most ten minutes. Not tested: a vehicle, a loaded shaft, higher torque, other motors, long engagements, electrical noise.
- The firmware is a development build signed with the development key.

## Recovery

| What happened | What to do |
|---|---|
| Enable removed, or the command stopped and came back | Nothing. |
| Status 3 (latched) | Reset the gateway: end the run and start a new one, or press RESET with BOOT released. |
| Gateway lost power while engaged, or status 8 that stays | Restart the ODrive (supply off, five seconds, on) or clear its errors. |
| The ODrive's CAN wires were off | Both: reset the gateway and restart the ODrive. |
| The gamepad window does not open | Read the status in the run log. Usually: restart the ODrive, start again. |

## Troubleshooting

| You see | Likely cause |
|---|---|
| Status 5 throughout | The gateway hears no `0x300`: wrong Chimera bus (`--bus`), or command bus wiring. |
| Status 4 that never becomes 0 | The gateway does not hear the ODrive: ODrive off, wrong terminals (it must be CAN3), wrong bit rate or node ID. |
| Status 10 | The ODrive failed the bridge's checks: firmware or hardware version, another motor's torque constant, or an unanswered read. Latched in most cases; fix the cause and reset the gateway. |
| Status 8 that stays | The ODrive has an error, most often the watchdog error after a gateway power loss. Restart it. |
| Status 3 from the first frame with the gateway on USB power only | Expected. Power it from 12 V. |
| No `0x301` at all | Gateway has no power (fuse behind BATT+, IGN on 12 V, relay), or the bus speed is not 500 kbit/s. |
| `rpctl` fails with `LIBUSB_ERROR_TIMEOUT` | The Chimera's own messages are not acknowledged: fit the BUS 0 to BUS 1 loop wires. |
| Window says `focus this window` | Click the gamepad window once. |
| Motor does not start at full stick | See the first caveat. |

All status codes are in `docs/CAN-INTERFACE.md`.

## Using your own command source

Anything that sends `0x300` correctly can replace the gamepad. The rules, in short: 6 data bytes with a checksum and a 4-bit counter that goes up by one each frame, sent at least every 90 ms (we tested 10 ms and 20 ms), zero torque whenever enable is clear. The full layout is in `docs/CAN-INTERFACE.md`. Remember the behaviour above: the bridge passes torque on without a ramp, and re-engages by itself if your source keeps enable set through a dropout.
