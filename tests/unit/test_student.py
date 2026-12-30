"""Student's t against published tables (NIST/SEMATECH e-Handbook, 1.3.6.7.2)."""

from __future__ import annotations

import pytest

from ispbench.analysis.student import both_tails, t_point


@pytest.mark.parametrize(
    ("freedom", "alpha", "value"),
    [
        (1, 0.05, 12.706), (2, 0.05, 4.303), (4, 0.05, 2.776), (8, 0.05, 2.306),
        (12, 0.01, 3.055), (30, 0.05, 2.042), (4, 0.002, 7.173), (8, 0.002, 4.501),
        (100, 0.002, 3.174), (20, 0.02, 2.528),
    ],
)  # fmt: skip
def test_the_table(freedom: float, alpha: float, value: float) -> None:
    assert t_point(freedom, alpha) == pytest.approx(value, abs=0.001)


@pytest.mark.parametrize("freedom", [4.3, 7.9, 26.5, 400.0])
@pytest.mark.parametrize("alpha", [0.2, 0.05, 0.05 / 25])
def test_one_undoes_the_other(freedom: float, alpha: float) -> None:
    assert both_tails(t_point(freedom, alpha), freedom) == pytest.approx(alpha, rel=1e-6)
    assert both_tails(0.0, freedom) == pytest.approx(1.0)
