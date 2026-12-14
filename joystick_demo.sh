#!/bin/sh
# Drive the motor with the gamepad: a 10 % torque limit and a time limit.
#
#   ./joystick_demo.sh          the gamepad window open for 300 s
#   ./joystick_demo.sh 120      for 120 s (10 to 300)
#
# WHAT IT DOES: the Chimera's relay closes and the gateway powers up; a gamepad window opens.
# While that window is the selected one and LB is held, the ODrive drives the motor and the left
# stick asks for up to 10 % (0.1 Nm). STOP: let go of LB. Esc in the gamepad window, or Ctrl-C
# here, ends the run in the right order. Read README.md first: the motor turns, and fast.
cd "$(dirname "$0")" || exit 1
exec python3 scripts/joystick_run.py --seconds "${1:-300}" --tag "demo$(date +%H%M%S)" --torque-limit-pct 10
