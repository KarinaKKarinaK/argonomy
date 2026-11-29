"""The real-robot backend's operator prompts, without a robot."""

import asyncio

from rua_eval.real import OperatorControl, OperatorTask, describe
from rua_eval.tasks import TASKS


def test_the_operator_places_the_scene_and_judges_it() -> None:
    prompts: list[str] = []
    answers = iter(["", "", "maybe", "y", "cube 5 mm off"])

    def ask(prompt: str) -> str:
        prompts.append(prompt)
        return next(answers)

    control = OperatorControl(ask)
    task = OperatorTask(TASKS["stack"])
    setup = task.setup(0)
    asyncio.run(control.arrange({}))
    asyncio.run(control.arrange(setup.scene))
    score = task.score(setup, asyncio.run(control.state()))
    assert "Clear the arm's path" in prompts[0] and "mm forward" in prompts[1]
    assert score.success and score.detail == "operator: done (cube 5 mm off)"


def test_describe_lists_objects_in_millimeters() -> None:
    text = describe(
        {
            "objects": {"red_cube": [0.2, -0.05, 0.0125]},
            "basket": {"center": [0.1, 0.2]},
        }
    )
    assert "red_cube: x = 200 mm forward, y = -50 mm left" in text and "basket" in text
