# Argonomy: what it adds to RUA, and why

Written 29 November 2026 during the hackathon. Nothing in this file is a measured result yet. Every number we mention is something to measure, and the section "What to measure" says how.

## The gaps we address
RUA's example viewer and agent state their own limits. We quote them and build on RUA's existing pieces.

| Gap | Where RUA says it | What we built | RUA piece we build on |
|-----|-------------------|---------------|-----------------------|
| Memory between runs | Viewer README: "memory between runs" is "outside the example's scope". "Each new run starts with a fresh model conversation." Open issue #89 asks for it. | The `finish` tool can report lessons. They are kept in `lessons.json` beside the run history and sent to the model in later runs. Each can be switched off. The operator can add advice. | The run store, `TaskMemory`, the system prompt |
| Steering an active run | Viewer README: "steering an active run with additional instructions" is out of scope. The viewer can only stop a run. | `POST /api/runs/:id/messages`. The arm is stopped, the command the model was about to run is refused, and the message is shown at the top of a fresh observation. | The lease's `stopArm`, the loop's handling of a stale observation |
| Multi-turn prompting | Viewer README: "Multi-turn user prompting" is out of scope. | `followUpOf` on `POST /api/runs`. The new run is told the earlier task and how it ended. | The run history |
| No voice | No voice, speech or microphone code in the RUA repo (searched 29 Nov) | Hold to talk in the browser. The text takes the same path as typing. "Stop" takes RUA's own stop path. | The viewer's Stop |

How issue #89's open questions are answered here:
| Question in the issue | Our answer |
|-----------------------|------------|
| Does the agent write the lessons, or are they stored as written? | Both. The agent reports its own in `finish`. Operator advice is kept word for word. |
| How is memory chosen for a new run? | All lessons that are switched on. Simple on purpose. |
| Inside the run or in a separate call after it? | Inside, as part of `finish`. No extra model call. |
| Can the operator see, edit or turn off lessons? | See and turn off, yes. Add, yes. Edit and delete, not yet. |
| How to measure whether it helps? | One switch runs a task with no lessons. Each run records turns, time, lessons used and messages. The panel shows runs side by side. |

We built a working answer to the issue. It is not merged, and someone else has said they want to work on it.

## It grows with the user, not with RUA
The improvement lives in a plain file the user owns, `lessons.json`. It does not depend on a new RUA release or a new model.

| What makes it improve | How | Status |
|-----------------------|-----|--------|
| Every finished run | The agent reports what it learned | Built |
| Every correction the user makes mid-run | `finish` asks the agent to turn each operator correction into advice that would have avoided it | Built as wording. Depends on the model. |
| Advice the user types | Kept word for word | Built |
| A track record per lesson | Each lesson counts the runs it was part of and how many completed. The panel shows it and flags a lesson that has not helped after three runs. | Built, tested |
| The user stays in charge | Nothing is switched off automatically. The user decides. | By design |

Why this is the user's and not RUA's:
- The file is readable, editable and portable. Copy it to another machine and the robot knows the same things.
- It works with any model the viewer supports, since lessons are plain text.
- It survives RUA upgrades, because it sits beside the run history, not inside the SDK.

Not built yet: a separate lesson file per user or per task, and a step that merges overlapping lessons into fewer.

## Faster and more accurate with no training
Everything here follows from memory, steering and follow-up. No model is trained or fine-tuned.

### Faster
| Mechanism | Why it should help | Status |
|-----------|--------------------|--------|
| Fewer wasted turns | A lesson stops the agent rediscovering a mistake. The run described in issue #89 took 38 turns. | Built. Unmeasured. |
| Lessons that carry the recipe | `finish` asks for what worked with its numbers: positions in mm, heights, directions, order. A later run can send one multi-step `action_sequence` instead of one step per turn. | Built as wording. Depends on what the model writes. |
| Lessons sent once | Lessons sit in the system prompt, not in every observation, so they are not paid for again on every turn and the provider can cache them. | Built |
| Less thinking once the job is known | The viewer already has reasoning effort and a fast mode. First run on high, later runs lower, because the lessons carry what the thinking found. | A setting. Unmeasured. |
| Fix instead of restart | A message rescues a run that is going wrong. Before, the only choice was stop and start again. | Built |

### More accurate
| Mechanism | Example | Status |
|-----------|---------|--------|
| Corrections kept as lessons | "Targets land 15 mm short in X. Aim further." A calibration fix in words, applied to every later run. | Built. Type it as advice. |
| What can and cannot be moved | "The full bottle does not move. Go round it." | Built |
| A person corrects it in the moment | The operator sees the miss before the model does and says so | Built |
| Stale commands are refused | A command the model chose before the operator spoke is not run | Built, tested |

### What can go wrong
- A lesson from one layout can mislead on another. That is why each has a switch, and why the panel has one switch for all of them.
- Lessons are only as good as what the model writes. Operator advice is the dependable path.
- Steering stops the arm at once, but the model still needs a turn to act on the message.

## What to measure
RUA already records model turns and tokens for every run. We add lessons used, lessons written and operator messages. The "Runs compared" table in the panel shows them.

| Number | How |
|--------|-----|
| Turns per run, lessons off against on | Same task, "Use lessons in the next run" off, then on |
| Seconds per run, first attempt against a later one | The table |
| Runs that reach the goal, off against on | Count over at least 5 each |
| Runs rescued by a message | Count |
| Runs where lessons made it worse | Count, and say so |

## Demo tasks
The capability is the product. The task is only how we show it.

### The watch heist
A judge puts their watch behind cups, a full bottle and tape lines. The robot must get it to a corner without touching anything.

| Step | Shows |
|------|-------|
| First attempt is slow and clips something | The honest start |
| A lesson appears, or the judge types one sentence of advice | Memory |
| Second attempt is better. The table shows fewer turns. | Memory, measured |
| Lessons switched off: worse again | The memory is doing the work |
| Mid-run, by voice: "guard on your right, go left" | Steering |
| "Now put it back" | Follow-up |
| The viewer is stopped and started again. The lessons are still there. | Memory on disk |

### Drawing
The robot draws with a pen taped to the gripper. A judge names what to draw.

Why it suits this system:
- It needs no mapping from camera pixels to the table. Moves are relative to where the pen is.
- The result is on paper for everyone to see, and each attempt can be laid beside the last.
- The lessons are natural: "press 2 mm lower, the line is faint", "the circle did not close".
- Steering is natural: "bigger", "stop, add a smile".
- Follow-up is natural: "now sign it".

Catches: drawing robots are common at these events, so it is a way to show learning, not a novelty. Pen height is the hard part, because the arm has no force sensing. The first lesson is usually about height.

### Test ladder, safest first
| # | Task | Tests |
|---|------|-------|
| 1 | "Describe what you can observe. Keep the arm and gripper still." | The model and camera work |
| 2 | Add the advice "Always begin your final answer with the word READY", run task 1 again, then switch it off and run once more | Lessons reach the model, and the switch works |
| 3 | "Count the objects, then finish. In your lessons, note one thing that would help next time." | The agent writes lessons |
| 4 | "Slowly raise the gripper 5 cm and lower it, three times." During it: "stop that and open the gripper instead" | Steering |
| 5 | After task 4: "now close it again" | Follow-up |
| 6 | "Draw a square about 4 cm wide." Then advise on pen height and repeat. | Learning you can see |
| 7 | The heist with the watch and one bottle | The demo |

Tasks 1 to 5 run on RUA's no-physics stand-in arm with only a model key.

## Not built yet
| Idea | Note |
|------|------|
| Edit and delete a lesson | Small |
| Lessons per task, not one shared list | Issue #89 raises it. One list is enough for a one-day demo. |
| A saved route replayed with the camera covered | Needs RUA's export and import of compiled programs |
| An automatic count of touches | A person counts for now |
| A second arm | Only for a gate lift in the heist |
