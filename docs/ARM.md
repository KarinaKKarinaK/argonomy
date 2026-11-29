# Our SO-101 follower arm

Set up on 29 November 2026. This page records what was done so nobody has to work it out again.

| Fact | Value |
|------|-------|
| USB controller serial | `5C93149043` |
| Role | Follower |
| Gripper | Soft gripper with wrist camera (`soft-gripper-camera` in the RUA tools) |
| Motors | The 7.4 V version of the STS3215. Each reports a factory maximum input of 8.0 V. |
| Motor supply voltage read from the motors | 7.3 to 7.4 V at rest |
| Motor numbers, base to gripper | 1 shoulder pan, 2 shoulder lift, 3 elbow, 4 wrist flex, 5 wrist roll, 6 gripper |
| In Hebbian's shared arm registry | No. It is our own arm, so its settings live in this repo. |
| Calibrated with | `rua so101 setup` from hebbian-rua 0.1.11 |

## The calibration files
`arm-configs/arms/5C93149043/setup.toml` and `calibration.json`. Keep the two together. RUA finds them by the controller's serial number.

Start a station that uses them:
```sh
scripts/station_7v4.sh --local-only-no-remote-cameras
```
Drop `--local-only-no-remote-cameras` once LiveKit is signed in (`lk cloud auth`).

Why a script and not plain `rua serve`: RUA 0.1.11 expects 12 V motors and accepts 10 to 13 V. With our 7.4 V motors it stops at startup with "Supply voltage out of range". `arm-configs/profiles-7v4/` is a copy of RUA's profiles with one change: the window is 6.0 to 8.0 V. The script puts that copy beside RUA's robot model files, where the station expects them, and starts the station with it.

This changes a protective limit to match our hardware. Hebbian has not validated RUA on 7.4 V motors as far as we know. They are weaker than the 12 V ones, so expect load trips sooner and keep speeds low. The 6.0 V floor is a chosen value, not a measured sag under load.

First start on 29 Nov 2026: station responding, arm `disabled`, no fault, joint readings matching the calibration pose. Enabling the arm fails: see "Open fault" below.

Check the arm is recognised, without moving it:
```sh
uvx --from hebbian-rua==0.1.11 rua so101-discover --so101-config-directory "$(pwd)/arm-configs"
```

Recorded travel at calibration: shoulder pan 241 degrees, shoulder lift 210, elbow 195, wrist pitch 197, wrist roll 337, gripper 129.

Recalibrate if the arm is rebuilt, a motor is swapped, or the 3D model in the viewer no longer matches the real arm:
```sh
uvx --from hebbian-rua==0.1.11 rua so101 setup --setup-directory "$(pwd)/arm-configs" --model-variant soft-gripper-camera
```
Then copy nothing: the tool writes straight into `arm-configs/`. Commit the change.

## What went wrong on the day, and the fix
| Symptom | Cause | Fix |
|---------|-------|-----|
| The calibration tool said "motor 1: Operation timed out", then "Parsing error" | All six motors were still on the factory number 1, so they all answered at once and the replies collided | Give each motor its own number, one at a time |
| The laptop could not see the board at all | The USB cable to the control board was not connected. Only the wrist camera's cable was. | The arm has two USB cables: one for the camera, one for the control board |
| No motor answered at all | Motor power or the cable from the board to the base motor was out | Reconnect both |
| The station said "Supply voltage out of range: 7.4" and the arm showed "No feedback from the arm yet" | RUA's profile is for 12 V motors | `scripts/station_7v4.sh` |

How we knew it was shared numbers: with the whole arm connected, only number 1 answered and almost every reply was garbled. With only the base motor connected, every reply was clean.

## Open fault: the base motor runs away when switched on
Found 29 Nov 2026, about 14:10. Not fixed. The arm cannot be enabled in RUA until it is.

| What we saw | Detail |
|-------------|--------|
| RUA refuses to enable the arm | "Enable failed: Moved during enable". RUA allows 0.05 rad of movement in the first 0.25 s. |
| Which joint | Only shoulder pan (motor 1). The other five stay still. |
| With the goal set to its own position, motor 1 alone switched on | It drives toward lower positions, faster and faster: 1203, 1185, 1152, 1099, 1030 in 0.29 s, load rising from 164 to 472. |
| Goal set 150 above, 150 below, 400 above | The same movement every time, in the same direction. It ignores the goal. |
| On both sides of centre | The same |
| Its stored settings | Same as the other motors: position mode, limits 675 to 3419, lock 0. Its position offset is -1894, the largest of the six. |

Ruled out by test, 29 Nov about 14:30:
| Idea | Test | Result |
|------|------|--------|
| The stored position offset causes it | Offset set to -1894, 0, -1300 and 500 in turn, angle limits opened fully | Runs away every time. Settings were restored afterwards. |
| The test itself is wrong | Same half-second hold test on the gripper, wrist roll and wrist flex | All three hold perfectly, with zero load |
| Different firmware or settings | Every stored setting and the firmware version read from all six motors | Motor 1 matches the others |
| It depends on where the base is pointing | Tested on both sides of centre | Same |

So it is not a setting. Motor 1 drives one way whenever it is powered, whatever it is told, while its reported effort climbs as it tries to correct. That points to a fault inside that motor (its drive electronics or its position sensing), not to calibration or RUA.

The fix is to replace the base motor with another 7.4 V STS3215 of the same gear ratio, give it number 1 (`scripts/motors.py`), and calibrate again. A motor from our second follower arm would fit. Leader-arm motors may have a different gear ratio, so check before using one.

Until then, do not enable this arm. Every test above used a script that switches the motor off after a few degrees of travel.

## Numbering motors without taking the arm apart
`scripts/motors.py` does it using the arm's own short cables. It needs `pyserial`:
```sh
uvx --with pyserial python scripts/motors.py                 # read only: who answers, voltage, position
uvx --with pyserial python scripts/motors.py renumber 1 11   # change one motor's number
```
The method, for an arm where every motor is number 1:
1. Power off. Connect only the base motor to the board. Power on. `renumber 1 11` parks it on a spare number.
2. Power off. Reconnect the next motor up the arm and unplug the cable leaving it. Power on. `renumber 1 2`.
3. Repeat for 3, 4, 5 and 6, one joint further each time.
4. `renumber 11 1` puts the base motor back.
5. Run with no arguments and check numbers 1 to 6 all answer cleanly.

The script refuses to write if the old number does not answer cleanly, or if the new number is already in use. It never switches the motors on or moves them. Stop the RUA station and the calibration tool first, because only one program can use the port.

Hebbian's own tool can also number motors (`rua so101 servo id`, or "Program motor IDs" in the browser tool), but it expects one loose motor wired directly to the board.

## Before powered use
RUA's checks rely on this calibration. They do not know what is on the table. Support the arm before switching the motors off, check the space around it, and keep the power switch within reach.
