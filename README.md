# Argonomy

Our entry for the Hebbian x Gemini Robotics and Physical AI Hackathon 2026 (Singapore, 29 November 2026).

Argonomy gives a robot agent built on Hebbian RUA three things: memory between runs, steering while it moves, and follow-up requests. You talk to it, and it gets better at the job.

Status: scaffold. The loop, the memory and the panel run on a fake robot. The arm, the camera and Gemini are not connected yet.

## Run it
Needs Python 3.10 or newer. No packages to install for the fake robot.

```sh
python3 tests/test_argonomy.py     # 9 checks, no keys, no arm
python3 run.py                     # then open http://127.0.0.1:8800
```
In the panel: press Run, read the lessons, press Run again. Type "go left" during a run, or "now put it back" after one.

```sh
python3 run.py --brain real        # one real part, the rest fake
python3 run.py --real              # arm, camera and Gemini
```

## Layout
| File | What it holds |
|------|---------------|
| `argonomy/robot.py` | The arm. `FakeRobot` works now. `RuaRobot` is the real arm through RUA. |
| `argonomy/eyes.py` | The camera and the score after a run |
| `argonomy/brain.py` | Every model call. `FakeBrain` works now. `GeminiBrain` is Gemini 4. |
| `argonomy/loop.py` | Recall, act and listen, judge, learn. Memory on disk. |
| `argonomy/server.py`, `web/panel.html` | The panel: job box, mic, clock, score, lessons |
| `tests/test_argonomy.py` | The checks |

Each file starts with the few functions the rest of the code calls. Keep those shapes and the parts fit together.

## Stack
| Piece | Use |
|-------|-----|
| SO-101 arm | The robot |
| [Hebbian RUA](https://github.com/Hebbian-Robotics/rua) | Robot tools the model calls, with checks before each move |
| Gemini 4 | Planning, lessons, changes of plan |

Setup for RUA is in [docs/SETUP.md](docs/SETUP.md).

## What is real, what is simulated
| Part | Status |
|------|--------|
| Loop, memory, steering, follow-up | Real code, tested on a fake table |
| Panel | Real, shows only events from the loop |
| Arm through RUA | Not written yet |
| Camera and score | Not written yet |
| Gemini | Not written yet. Rules stand in for it. |

## License
MIT. See [LICENSE](LICENSE).
