# ODrive S1 settings

These are the settings stored in the ODrive S1 on our test bench, for the M8325s 100KV motor on a 24 V supply. They are what every test in `TEST-SUMMARY.md` was run with.

**For how to set up, configure and calibrate an ODrive, follow ODrive's own documentation.** This page tells you which values we used and which of them the GatewayV2 bridge depends on. It does not replace ODrive's instructions, and ODrive's pages are the authority on what each setting does and what is safe for your hardware:

| Topic | ODrive page |
|---|---|
| Start here: wiring, power, first configuration, calibration | https://docs.odriverobotics.com/v/latest/guides/getting-started.html |
| The web GUI for configuring and calibrating | https://gui.odriverobotics.com/ |
| S1 pinout, ratings, connector J11 (CAN) | https://docs.odriverobotics.com/v/latest/hardware/s1-datasheet.html |
| CAN wiring, termination, bit rate, node ID | https://docs.odriverobotics.com/v/latest/guides/can-guide.html |
| CAN messages, cyclic message rates, the watchdog | https://docs.odriverobotics.com/v/latest/manual/can-protocol.html |
| `odrivetool`, for setting values from a terminal | https://docs.odriverobotics.com/v/latest/guides/odrivetool-setup.html |
| Every setting, by name | https://docs.odriverobotics.com/v/latest/fibre_types/com_odriverobotics_ODrive.html |
| Firmware versions and what changed | https://docs.odriverobotics.com/v/latest/changelog.html |

## Where these values come from

- They were set over USB with ODrive's tools (the web GUI and the `odrive` Python package, version 0.6.11.post1) and saved to the S1 on 2026-11-30, followed by a full calibration.
- During the CAN tests we could read only a few of them back, through the gateway: hardware version 5.2.0, firmware 0.6.12, torque constant 0.0827, and the watchdog values the bridge sets. The velocity limit showed itself in the joystick run, where the motor stopped accelerating at 9.96 turns a second. The rest are as written and saved, not read back afterwards.
- They fit **our** bench: a 24 V supply limited to 5 A, a 2 ohm 50 W brake resistor, a bare motor with nothing on its shaft. The voltage, current and regeneration limits in particular belong to that supply and that resistor. Work out your own from ODrive's documentation.

## What the bridge requires

Without these the bridge will not engage. The right-hand column says what to expect if one is wrong; it follows from how the firmware works, and we did not provoke these cases on the bench.

| Setting | Required | If it is wrong (expected) |
|---|---|---|
| S1 hardware version | 5.2.0 | Status 10, latched |
| S1 firmware version | 0.6.8, 0.6.9, 0.6.10, 0.6.11, 0.6.11-1, 0.6.12 or 0.6.12-1 | Status 10, latched |
| `axis0.config.motor.torque_constant` | Between 0.0822 and 0.0838 (the M8325s 100KV: 0.0827) | Status 10, latched |
| `can.config.protocol` | `SIMPLE` (CANSimple) | Status 4, never 0 |
| `can.config.baud_rate` | 250000 | Status 4, never 0, or status 3 |
| `axis0.config.can.node_id` | 0 | Status 4, never 0 |
| `axis0.config.can.heartbeat_msg_rate_ms` | 100 | Status 9 or 4 |
| `axis0.config.enable_watchdog` (saved) | `False` | The S1 trips its watchdog whenever it runs without the gateway |
| Motor and encoder calibration | Done, saved, no errors | The S1 will not enter closed loop; the bridge keeps reporting status 4 or 8 |
| State at power-up | IDLE, no closed loop on startup | The bridge engages from IDLE only |

Firmware: ODrive's changelog says plain 0.6.12 can silently drop CAN messages and that 0.6.12-1 corrects it, so prefer 0.6.12-1 or 0.6.11-1. One lost answer to the bridge latches status 10. Our S1 reports 0.6.12 over CAN, which does not tell the two apart; we saw no such latch in our tests.

## What the bridge sets by itself

In the S1's working memory only. Nothing is saved, and it lasts until the S1 restarts.

| Setting | Value | When |
|---|---|---|
| `axis0.config.watchdog_timeout` | 0.2 s | At every gateway start, with the S1 idle |
| `axis0.config.enable_watchdog` | `True` | The same |
| `axis0.controller.config.control_mode` | `TORQUE_CONTROL` | At every engagement |
| `axis0.controller.config.input_mode` | `PASSTHROUGH` | At every engagement |

Because the watchdog stays on until the S1 restarts, restart the S1 before you use it without the gateway, for example from the GUI.

## The full list, as on our bench

Property names are ODrive's, as its tools show them.

### Power and DC bus

| Setting | Our value | Note |
|---|---|---|
| `config.dc_bus_overvoltage_trip_level` | 28 V | For a 24 V supply |
| `config.dc_bus_undervoltage_trip_level` | 18 V | |
| `config.dc_max_positive_current` | 5 A | The supply's limit |
| `config.dc_max_negative_current` | -0.5 A | At 0 the S1 tripped on the first milliamp of current fed back to the supply |
| `config.brake_resistor0.enable` | `True` | |
| `config.brake_resistor0.resistance` | 2 ohm | The resistor fitted |

### Motor

| Setting | Our value | Note |
|---|---|---|
| `axis0.config.motor.motor_type` | `PMSM_CURRENT_CONTROL` | |
| `axis0.config.motor.pole_pairs` | 20 | M8325s |
| `axis0.config.motor.torque_constant` | 0.0827 Nm/A | **Checked by the bridge** |
| `axis0.config.motor.current_soft_max` | 12 A | What a 2 ohm resistor can take at 24 V. 1 Nm needs about 12.1 A, so the last 1 % of a full request would be cut off |
| `axis0.config.motor.current_hard_max` | 25 A | Fault level, well above the soft limit |
| `axis0.config.motor.calibration_current` | 10 A | |
| `axis0.config.motor.resistance_calib_max_voltage` | 2 V | |
| `axis0.config.calibration_lockin.current` | 10 A | |

### Motor thermistor

| Setting | Our value |
|---|---|
| `axis0.motor.motor_thermistor.config.enabled` | `True` |
| `axis0.motor.motor_thermistor.config.r_ref` | 10000 |
| `axis0.motor.motor_thermistor.config.beta` | 3435 |
| `axis0.motor.motor_thermistor.config.temp_limit_lower` | 110 |
| `axis0.motor.motor_thermistor.config.temp_limit_upper` | 130 |

### Controller

| Setting | Our value | Note |
|---|---|---|
| `axis0.controller.config.control_mode` | `TORQUE_CONTROL` | The bridge sets it again at every engagement |
| `axis0.controller.config.input_mode` | `PASSTHROUGH` | The same. The torque request reaches the motor without a ramp |
| `axis0.controller.config.vel_limit` | 10 turns/s | **Your speed protection.** In torque mode a free rotor accelerates until this limit; ours reached 9.96 turns/s. Choose a lower value for first tests |
| `axis0.controller.config.vel_limit_tolerance` | 1.2 | |
| `axis0.config.torque_soft_min` | -infinity | No torque limit in the S1. The current limit above is what bounds it |
| `axis0.config.torque_soft_max` | +infinity | |

We did not change the setting that applies the velocity limit in torque mode; it was left as ODrive ships it, and the limit did act in our run.

### CAN

| Setting | Our value | Note |
|---|---|---|
| `can.config.protocol` | `SIMPLE` | **Required** |
| `can.config.baud_rate` | 250000 | **Required** |
| `axis0.config.can.node_id` | 0 | **Required** |
| `axis0.config.can.heartbeat_msg_rate_ms` | 100 | **Required** |
| `axis0.config.can.encoder_msg_rate_ms` | 10 | Not needed by the bridge. We left it on and it worked in every run; setting it to 0 gives a quieter bus |
| `axis0.config.can.iq_msg_rate_ms` | 0 | |
| `axis0.config.can.torques_msg_rate_ms` | 0 | The bridge asks for the torque estimate itself |
| `axis0.config.can.error_msg_rate_ms` | 0 | |
| `axis0.config.can.temperature_msg_rate_ms` | 1000 | Not needed by the bridge |
| `axis0.config.can.bus_voltage_msg_rate_ms` | 1000 | Not needed by the bridge |

Termination: a 120 ohm resistor at each end of the S1's bus, so 60 ohms between CAN-H and CAN-L with everything off.

### Encoder, watchdog, UART

| Setting | Our value | Note |
|---|---|---|
| `axis0.config.load_encoder` | `ONBOARD_ENCODER0` | The S1's own magnetic encoder |
| `axis0.config.commutation_encoder` | `ONBOARD_ENCODER0` | |
| `axis0.config.enable_watchdog` | `False` | **Must be off in the saved settings.** The bridge switches it on in working memory |
| `config.enable_uart_a` | `False` | |

## The same list as text

For comparison with what ODrive's tools show for your S1. This is a record of our bench, not a script to paste blindly: the power values are for our supply and resistor.

```
odrv.config.dc_bus_overvoltage_trip_level = 28
odrv.config.dc_bus_undervoltage_trip_level = 18
odrv.config.dc_max_positive_current = 5
odrv.config.dc_max_negative_current = -0.5
odrv.config.brake_resistor0.enable = True
odrv.config.brake_resistor0.resistance = 2
odrv.axis0.config.motor.motor_type = MotorType.PMSM_CURRENT_CONTROL
odrv.axis0.config.motor.pole_pairs = 20
odrv.axis0.config.motor.torque_constant = 0.0827
odrv.axis0.config.motor.current_soft_max = 12
odrv.axis0.config.motor.current_hard_max = 25
odrv.axis0.config.motor.calibration_current = 10
odrv.axis0.config.motor.resistance_calib_max_voltage = 2
odrv.axis0.config.calibration_lockin.current = 10
odrv.axis0.motor.motor_thermistor.config.enabled = True
odrv.axis0.motor.motor_thermistor.config.r_ref = 10000
odrv.axis0.motor.motor_thermistor.config.beta = 3435
odrv.axis0.motor.motor_thermistor.config.temp_limit_lower = 110
odrv.axis0.motor.motor_thermistor.config.temp_limit_upper = 130
odrv.axis0.controller.config.control_mode = ControlMode.TORQUE_CONTROL
odrv.axis0.controller.config.input_mode = InputMode.PASSTHROUGH
odrv.axis0.controller.config.vel_limit = 10
odrv.axis0.controller.config.vel_limit_tolerance = 1.2
odrv.axis0.config.torque_soft_min = -math.inf
odrv.axis0.config.torque_soft_max = math.inf
odrv.can.config.protocol = Protocol.SIMPLE
odrv.can.config.baud_rate = 250000
odrv.axis0.config.can.node_id = 0
odrv.axis0.config.can.heartbeat_msg_rate_ms = 100
odrv.axis0.config.can.encoder_msg_rate_ms = 10
odrv.axis0.config.can.iq_msg_rate_ms = 0
odrv.axis0.config.can.torques_msg_rate_ms = 0
odrv.axis0.config.can.error_msg_rate_ms = 0
odrv.axis0.config.can.temperature_msg_rate_ms = 1000
odrv.axis0.config.can.bus_voltage_msg_rate_ms = 1000
odrv.axis0.config.enable_watchdog = False
odrv.axis0.config.load_encoder = EncoderId.ONBOARD_ENCODER0
odrv.axis0.config.commutation_encoder = EncoderId.ONBOARD_ENCODER0
odrv.config.enable_uart_a = False
```

## Calibration

The S1 has to be calibrated before the bridge can engage it. Follow ODrive's getting-started guide. What we did, and what came out:

- The full calibration sequence, over USB, with the motor's base clamped and the shaft free. ODrive asks that the rotor can turn without any load during encoder calibration.
- Result on our motor: success, no errors, phase resistance 0.0291 ohm, phase inductance 14.6 microhenry. The configuration was saved again afterwards so that the calibration survives a power cycle.
- **Unplug the CAN cable to the gateway first**, or leave the gateway unpowered. A powered gateway asks the S1 for IDLE a hundred times a second and switches its watchdog on, which gets in the way of calibration and of anything you do from the GUI.
- ODrive requires a USB isolator whenever USB and DC power are used together. Read their getting-started page on this before you plug a USB cable into a powered S1.

## Before the first run with the gateway

1. No errors on the S1, calibration saved, S1 idle after power-up.
2. Watchdog off in the saved settings.
3. A velocity limit and a current limit you are comfortable with for a motor that may run free.
4. USB cable out of the S1, CAN cable to the gateway back in.
5. Restart the S1 (supply off, five seconds, on), then start the run.
