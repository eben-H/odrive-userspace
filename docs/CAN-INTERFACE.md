# CAN interface of the GatewayV2 bridge

Two messages on the command bus (GatewayV2 CAN1, 500 kbit/s, standard 11-bit IDs): the command `0x300` from your side, and the feedback `0x301` from the gateway.

## 0x300, the command

Accepted only with exactly 6 data bytes.

| Byte | Content |
|---|---|
| 0 | Checksum over bytes 1 to 5 |
| 1, 2 | Torque request, signed 16-bit, little-endian. 10000 is +100 %, which is +1 Nm at the motor shaft |
| 3, 4 | Must be zero |
| 5 | Bit 7: enable. Bits 6 to 4: must be zero. Bits 3 to 0: counter, one higher on each frame, wrapping from 15 to 0 |

Rules:

- The request must be within plus or minus 10000, and must be zero whenever enable is clear.
- A frame counts only as the next one of an unbroken sequence: its counter one higher than the frame before, and that frame less than 100 ms old. The first frame after a start, a gap or a bad frame only sets the counter baseline; the gateway reports status 7 once for it.
- No good `0x300` for 100 ms is status 5.
- Send it regularly. We tested every 10 ms and every 20 ms.

Checksum: CRC-8 with polynomial 0x1D, start value 0xFF, final result inverted.

```python
def crc8(data):
    crc = 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1D) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc ^ 0xFF
```

Examples, all six bytes in hex:

| Frame | Meaning |
|---|---|
| `37 00 00 00 00 03` | Enable clear, zero torque, counter 3 |
| `8d f4 01 00 00 80` | Enable set, +5 % (500), counter 0 |
| `86 e8 03 00 00 80` | Enable set, +10 % (1000), counter 0 |

## 0x301, the feedback

8 data bytes, sent by the gateway every 10 ms.

| Byte | Content |
|---|---|
| 0 | Checksum over bytes 1 to 7, same CRC |
| 1, 2 | Always 2048 |
| 3, 4 | Torque field: 2048 + 1000 x the ODrive's torque estimate in Nm, limited to 0 to 4095. So 2048 is zero and 10 counts are 0.01 Nm, or 1 % |
| 5, 6 | Always 0 |
| 7 | High four bits: status code. Low four bits: a counter, one higher on each frame |

The torque field is the ODrive's last answer, engaged or not. After an engagement it keeps the estimate the ODrive had when it left closed loop. Treat it as live only while the status is 0 and you are sending enable.

## Status codes

The gateway tests these conditions in this order and reports the first that applies. Only 0 and 4 let the bridge run. Every other code means zero torque and IDLE to the ODrive.

| Order | Code | Meaning | Latched |
|---|---|---|---|
| 1 | 3 | CAN fault: bus-off or a lost frame on either bus, or one of the gateway's own frames could not be sent | Yes |
| 2 | 5 | No good `0x300` in the last 100 ms | No |
| 3 | 1, 6, 7 | The last `0x300` was wrong: checksum (1), layout (6), counter out of sequence (7) | No |
| 4 | 8 | The ODrive's heartbeat shows an axis error, or a state other than IDLE and closed loop | No |
| 5 | 10 | The ODrive failed a check: version, a setting read back outside its limits, or a read left unanswered for 100 ms | Yes |
| 6 | 10 or 4 | The ODrive is not verified at the moment: 4 while the checks are still running, 10 once they had finished | No |
| 7 | 9 | The ODrive's heartbeat is older than 300 ms, or its torque answer older than 100 ms | No |
| 8 | 8 | Engaging has taken more than 500 ms | No |
| 9 | 10 | Engaged, but the control-mode check is older than 500 ms | No |
| 10 | 0 | Enable clear: ready | |
| 11 | 0 or 4 | Enable set: 0 when engaged, 4 while engaging | |

- A latched code stays until the gateway is reset or power-cycled. Nothing on CAN clears it.
- After a fault that is not latched, the bridge engages again by itself as soon as the cause is gone, if `0x300` still carries enable.
- A normal start looks like: 7 once, 4 for a moment, then 0. A normal press of enable: 4 for about 0.14 s, then 0.

Do not confuse these codes with the ODrive's own axis states. In the ODrive's heartbeat, state 1 is IDLE and state 8 is closed-loop control. In `0x301`, status 8 means the ODrive reports a problem.

## Timing margins

These come from running the firmware in a simulator, not from the bench.

| What | Works | Fails |
|---|---|---|
| Time between `0x300` frames | Up to 90 ms | 100 ms and more: status alternates between 5 and 7 |
| Gap between ODrive heartbeats | Up to about 290 ms | 300 ms and more: status 9, then the checks start again |
| ODrive's answer time to a read | Up to about 20 ms | 100 ms and more: status 10, latched |
| Time for the ODrive to enter closed loop | Up to about 300 ms with a 100 ms heartbeat | 450 ms and more: never engages |

## What the gateway does on the ODrive's bus

GatewayV2 CAN3, 250 kbit/s, Classic CAN, the ODrive at node ID 0, ODrive's CANSimple protocol. This is the firmware's behaviour as we worked it out and then saw it on our bench, with an oscilloscope on the bus that catches about 2 % of the time:

- At start and every second: a version request. The bridge engages only with S1 hardware 5.2.0 and firmware 0.6.8 to 0.6.12-1.
- At start, with the ODrive idle: it writes a watchdog timeout of 0.2 s and switches the watchdog on. These live in RAM and last until the ODrive restarts.
- Every 20 ms: it reads one setting back, in turn: watchdog timeout, watchdog enable, torque constant (accepted from 0.0822 to 0.0838 Nm/A), and while engaged also control mode and input mode.
- Every 10 ms: a torque setpoint, which is zero unless the bridge is engaged, and a request for the ODrive's torque estimate. While not engaged also a request for IDLE.
- On engaging: torque control with passthrough input, then one request for closed-loop control. Torque is passed on once the heartbeat shows closed loop with no error.

The ODrive's heartbeat tells afterwards how its last engagement ended (the "procedure result" byte): 0 after power-on, 1 while in closed loop, 2 after it was sent to IDLE, 3 after its watchdog stopped it.
