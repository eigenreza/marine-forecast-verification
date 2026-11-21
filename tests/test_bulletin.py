from mfv import bulletin as bl

DAY = {
    "day": "2026-11-19",
    "headline": {
        "forecasts": {
            "aifs": {"n": 4000, "rmse": 1.42, "within2": 0.82},
            "ifs": {"n": 4000, "rmse": 1.71, "within2": 0.74},
            "meps": {"n": 4000, "rmse": 1.55, "within2": 0.78},
        },
        "ranking": ["aifs", "meps", "ifs"],
        "n_obs": 4000,
        "few_obs": False,
    },
    "worst_regions": {"aifs_1": [{"region": "north_sea", "rmse": 1.9, "n": 900}]},
    "cells": {"sat_speed": [3.0, 17.4, None]},
}

GOOD = (
    "On {day}, the satellites checked {n_obs} measurements of wind over the sea, and "
    "{n_forecasts} forecasts made that morning were compared with them place by place. {best_name} came out "
    "best, with a typical error of {best_rmse}, and it stayed "
    "{best_within}. {next_name} followed with a typical error of "
    "{next_rmse}, while {last_name} trailed with {last_rmse}. The biggest misses for the "
    "leading forecast were in {worst_region}, where its typical error reached "
    "{worst_region_rmse}. The strongest wind seen by the satellites was {max_wind}, a reminder "
    "that conditions at sea can change quickly and that forecasts are judged against real "
    "measurements every day. The results describe this day only and say nothing yet about the "
    "longer record, which the scorecard follows over weeks and months for anyone who wants the "
    "wider view of how these forecasts usually perform at sea."
)


def test_facts_hold_every_number_and_name():
    f = bl.build_facts(DAY)
    assert f.values["best_name"] == "the AI forecast"
    assert f.values["best_rmse"] == "1.4 m/s"
    assert f.values["best_within"] == "within 2 m/s of the satellite value in 82 of 100 places"
    assert f.values["worst_region"] == "the North Sea"


def test_number_word_is_rejected_then_good_text_accepted():
    f = bl.build_facts(DAY)
    assert bl.check(GOOD, f) == []
    probs = bl.check(
        GOOD.replace("one day only", "two days only").replace("this day only", "two days only"), f
    )
    assert "number word 'two'" in probs
    out = bl.fill(GOOD, f)
    assert "The AI forecast came out best" in out and "{" not in out


def test_missing_repeated_names_digits_and_ranking_are_rejected():
    f = bl.build_facts(DAY)
    good = GOOD
    assert any("used 0 times" in p for p in bl.check(good.replace("{max_wind}", "strong"), f))
    assert any("used 2 times" in p for p in bl.check(good + " {n_obs}", f))
    assert "digit outside placeholders" in bl.check(good.replace("leading", "No. 1"), f)
    assert any(
        "name 'skagerrak'" in p
        for p in bl.check(good.replace("at sea can", "in the Skagerrak can"), f)
    )
    bad = good.replace("{next_name} followed", "{next_name} was closest")
    assert "ranking word in a sentence without the best forecast" in bl.check(bad, f)


def test_template_bulletin_without_service(monkeypatch):
    monkeypatch.setattr(bl.secrets, "get", lambda name: None)
    rec = bl.generate(DAY)
    assert rec["source"] == "template"
    assert rec["text"].startswith("On Thu 19 Nov 2026, 4,000 satellite measurements")


def test_dashes_rejected_and_curly_quotes_straightened():
    f = bl.build_facts(DAY)
    assert "dash character" in bl.check(
        GOOD.replace(", and {n_forecasts}", " " + chr(0x2014) + " and {n_forecasts}", 1), f
    )
    assert chr(0x2019) not in bl.fill(
        GOOD.replace("this day only", "this day" + chr(0x2019) + "s results only"), f
    )
