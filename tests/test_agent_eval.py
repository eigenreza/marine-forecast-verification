import json

from mfv.api import evaluation as ev


def test_recorded_evaluation_reproduces_the_published_result():
    s = ev.run()  # replays the recorded model messages, no live calls
    published = json.loads(ev.RESULT.read_text(encoding="utf-8"))
    assert s["questions"] == 30 and s["refusal_questions"] == 5
    assert s["correct"] == published["correct"]
    assert [r["correct"] for r in s["results"]] == [r["correct"] for r in published["results"]]


def test_scorer_accepts_equivalent_forms_and_rejects_wrong_ones():
    from mfv.api.agent import Answer

    best = {"kind": "best", "any_of": ["Regional"]}
    assert ev.correct(Answer("The Regional forecast was best, ahead of the AI forecast."), best)
    assert not ev.correct(Answer("The AI forecast beat the regional forecast."), best)
    num = {"kind": "rmse", "any_of": ["1.24", "1.2"]}
    assert ev.correct(Answer("Typical error 1.24" + chr(0x202F) + "m/s."), num)
    assert not ev.correct(Answer("Typical error 11.24 m/s."), num)
    assert ev.correct(
        Answer("It finished at 2026-11-20T13:38:00Z."), {"kind": "runs", "any_of": ["13:38"]}
    )
