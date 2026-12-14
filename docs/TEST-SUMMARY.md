# What we tested

All of this is from one test bench, December 11 to 14, 2026. It is a record of what we measured, not a qualification of the system.

## The bench

- ODrive S1 (hardware 5.2.0, reporting firmware 0.6.12) with an M8325s 100KV motor, base clamped, **nothing on the shaft**. 24 V bench supply limited to 5 A, 2 ohm brake resistor. ODrive velocity limit 10 turns/s.
- GatewayV2 with the firmware in this repository (`v1.0.0-DEV-960fed36-DEBUG`), powered from the Chimera's switched 12 V output.
- Chimera on a Linux PC, wired as in the README. No USB cable in the ODrive.
- Command bus: every frame recorded through the Chimera.
- ODrive bus: an oscilloscope decoding frames from snapshots. It sees about 2 % of the time, so it shows what was on the bus, not every frame, and it cannot time an event to better than about a tenth of a second.
- Torque requests: at most 10 % (0.1 Nm). Engagements: at most about a minute.

## Results with this firmware

| Date | Test | Result |
|---|---|---|
| Dec 12 | Command with enable clear every 10 ms, 20 s and 600 s | Status 0 throughout the command; 60006 feedback frames in the long run, none missing; no status 8, no status 3. |
| Dec 12 | ODrive supply switched off in mid-run, bridge idle | Status 8 for 0.11 s, then status 3, latched; still 3 after the ODrive was back. |
| Dec 13 | First engagement: enable for 2 s and for 6 s, zero torque | Status 4 for 0.13 s, then 0 to the end of enable; 0 after it. ODrive heartbeat showed closed loop with no error. The shaft did not turn; the motor hissed briefly. |
| Dec 13 | First torque: +5 % then -5 %, 0.2 s each | Status 0 throughout. Torque field +0.044 Nm and -0.051 Nm. The rotor gave way by 0.15 degrees and came back. |
| Dec 13 | +10 % then -10 %, 0.1 s each | Status 0 throughout. Torque field +0.082 Nm and -0.095 Nm. The rotor moved 13.7 degrees, then 24.4 degrees back. |
| Dec 14 | Direction, motor idle, case turned by hand | A positive request and a clockwise turn (seen from the end opposite the S1 board) both move the ODrive's position count up. |
| Dec 14 | Enable taken away while engaged (zero torque, and 0.1 s into +5 %) | Status stays 0. Every torque frame seen afterwards is zero; ODrive idle at its next heartbeat seen. |
| Dec 14 | Command stopped for 2 s while engaged (zero torque, and 0.1 s into +5 %) | Status 0 for nine more frames, with the last torque still going to the ODrive; then status 5, zero torque and IDLE. Command back: status 7 once, then 0. Nothing latched. |
| Dec 14 | Command returns still carrying enable | Status 7 once, 4 for 0.19 s, then 0: the bridge engaged again by itself. |
| Dec 14 | Gateway power cut while engaged (twice, zero torque) | Gateway gone within 10 ms, no IDLE request sent. ODrive afterwards: idle, watchdog error, "disarmed". With the gateway back the error stayed and the bridge reported status 8 for as long as we watched (20 s). An ODrive restart cleared it. |
| Dec 14 | ODrive supply cut while engaged | Status 8 for 0.1 s, then status 3, latched; still 3 with the ODrive back and healthy. |
| Dec 14 | ODrive CAN wires pulled from the gateway while engaged | Status 3 at once, latched; still 3 with the wires back. ODrive still in closed loop 0.14 s after the gateway's last frame, stopped by its watchdog at 0.25 s. Its watchdog error stayed. |
| Dec 14 | Command-bus wires pulled at the Chimera while engaged | Status 3 after a first interruption of 0.4 s, latched; still 3 with the bus back. With the bus gone: zero-torque frames reached the ODrive (360 seen in 39 s), IDLE requests did not (none seen). |
| Dec 14 | Gamepad through `rpctl serve`, 120 s, limit 10 %, enable held for 32 s and 54 s | Status 0 throughout, 4 for 0.14 s at each press. 12473 feedback frames, none missing. Torque field +0.095 to +0.102 Nm and -0.094 to -0.099 Nm for 0.1 Nm asked. Rotor up to 9.96 turns/s. In 5 of 16 full pushes that could be judged, the rotor did not start. No ODrive error in 126 heartbeats seen. |

In none of these runs did status 3 or 10 appear by itself. Status 3 came only where we made a fault.

## Findings worth knowing

1. The bridge does what it reports: the status sequences in every fault test were the ones the firmware's logic predicts.
2. Three situations leave something latched that does not clear by itself: status 3 in the gateway (needs a gateway reset), and the ODrive's watchdog error after it was stopped out of closed loop (needs an ODrive restart or a clearing of its errors).
3. A short interruption of the command bus is enough to latch the gateway.
4. With the command bus gone, the ODrive is told zero torque but is not told to go idle.
5. After a command dropout the bridge re-engages by itself if the command still carries enable.
6. The torque field of the feedback is not a live reading once the bridge is not engaged.
7. This bare motor needs between 0.05 Nm and somewhat more than 0.1 Nm before it moves, and once moving it runs to the ODrive's velocity limit.

## Earlier builds

Two earlier builds of this bridge did not work on our bench: one latched status 3 from its first frame at every start, the next latched it at first contact with the ODrive, and a third showed a second of status 8 now and then while idle with a 10 ms command. The firmware here has those three points corrected. If your GatewayV2 carries an older build of this bridge and shows those symptoms, flash this one and check the version text.

## Not tested

- Any torque request above 10 % (0.1 Nm), and any request held at the velocity limit for long.
- A load on the shaft, a gearbox, a steering column, a vehicle.
- Engagements longer than about a minute; runs longer than ten minutes.
- Other motors, other ODrive hardware or firmware versions, more than one ODrive.
- The gateway on Chimera bus 0, sharing the bus with the Chimera's own messages, with this firmware.
- An engaged ODrive with the command bus gone for more than 0.4 s.
- A gateway power cut while torque is being asked (only at zero torque).
- Electrical noise, long cables, temperature, supply dips.
- Any operating system other than Ubuntu 24.04 for the PC tools.
- The ZIP in `firmware/` as a file: the compiled files inside are the tested ones, but this ZIP was assembled for this repository after the tests.
