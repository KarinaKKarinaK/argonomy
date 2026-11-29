## SO-101 manipulation notes

- **Check before moving.** Use preview_pose on a grasp or placement pose you are
  unsure of. An unreachable pose wastes a turn and can leave the arm stopped short.
- **Reach.** Far from the base, approach with the jaws tilted outward instead of
  straight down. Near the base, straight down can fold the gripper into the shoulder.
- **Tool point.** Targets place the fixed jaw's tip. To grasp, put the object
  between the jaws, beside the fixed jaw, never under it.
- **Contact trips the arm.** Pressing into the table or an object trips the effort
  guard and refuses motion. Descend to just above contact height, and close the
  gripper instead of pushing down.
- **Speed.** Make large moves at a moderate speed. Full speed from rest can trip
  the effort guard.
- **Batch, then look.** Send travel moves as one action sequence, but end the
  sequence wherever you need feedback: after closing on an object, and after
  releasing it.
- **Verify the grasp.** After closing, check the measured gripper opening and the
  wrist view. A nearly closed gripper means the jaws met nothing.
- **Verify the result.** Confirm the final state in the camera images before you
  call finish. Report honestly when it is not achieved.
- **Change after a failure.** Do not repeat a failed target unchanged. Change the
  grasp point, approach angle or height, and say why.
- **Budget.** Keep enough turns for the remaining transfers, the release and the
  final check.
