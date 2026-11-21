"""Color checks for the site: WCAG contrast of every color token against the
background, and that the three model colors stay apart for the common kinds of
color blindness (simulated with the Machado et al. 2009 matrices, severity 1)."""

import re
from itertools import combinations
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "web/src/styles.css").read_text(encoding="utf-8")
THEME = (ROOT / "web/src/lib/theme.ts").read_text(encoding="utf-8")
BG = "#fafaf9"


def token(name: str) -> str:
    return re.search(rf"--{name}:\s*(#[0-9a-fA-F]{{6}})", CSS).group(1)


def model_colors() -> dict[str, str]:
    block = THEME[THEME.index("MODEL_COLOR") :].split("};")[0]
    return dict(re.findall(r'(\w+): "(#[0-9A-Fa-f]{6})"', block))


def lin(c: str) -> np.ndarray:
    v = np.array([int(c[i : i + 2], 16) for i in (1, 3, 5)]) / 255
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def contrast(a: str, b: str) -> float:
    la, lb = (float(lin(c) @ [0.2126, 0.7152, 0.0722]) for c in (a, b))
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize(
    ("name", "minimum"), [("text", 4.5), ("muted", 4.5), ("accent", 4.5), ("amber", 4.5)]
)
def test_text_tokens_meet_wcag_aa(name, minimum):
    assert contrast(token(name), BG) >= minimum


def test_model_colors_meet_non_text_contrast():
    for name, c in model_colors().items():
        assert contrast(c, BG) >= 3.0, name


# Machado, Oliveira and Fernandes (2009), severity 1.0, applied to linear RGB.
CVD = {
    "protanopia": [
        [0.152286, 1.052583, -0.204868],
        [0.114503, 0.786281, 0.099216],
        [-0.003882, -0.048116, 1.051998],
    ],
    "deuteranopia": [
        [0.367322, 0.860646, -0.227968],
        [0.280085, 0.672501, 0.047413],
        [-0.011820, 0.042940, 0.968881],
    ],
    "tritanopia": [
        [1.255528, -0.076749, -0.178779],
        [-0.078411, 0.930809, 0.147602],
        [0.004733, 0.691367, 0.303900],
    ],
}


def lab(rgb_lin: np.ndarray) -> np.ndarray:
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = m @ np.clip(rgb_lin, 0, 1) / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.array([116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])])


def test_raw_model_colors_stay_apart_for_color_blind_viewers():
    colors = {k: v for k, v in model_colors().items() if k in ("aifs", "ifs", "meps")}
    for kind, m in CVD.items():
        for (a, ca), (b, cb) in combinations(colors.items(), 2):
            d = np.linalg.norm(lab(np.array(m) @ lin(ca)) - lab(np.array(m) @ lin(cb)))
            assert d > 10, f"{a} and {b} too close for {kind}: delta E {d:.1f}"
