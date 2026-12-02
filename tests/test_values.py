import pytest

from crema.errors import UnitError
from crema.values import Quantity, canonical, fmt, fmt_number


def test_unit_conversion_is_canonical():
    assert canonical("kg", 1) == Quantity(1000, "mass")
    assert canonical("min", 1) == Quantity(60, "time")
    assert canonical("l", 1) == Quantity(1000, "volume")
    assert canonical("kPa", 100) == Quantity(1, "pressure")


def test_arithmetic_keeps_units():
    dose = Quantity(18, "mass")
    assert dose * 2 == Quantity(36, "mass")
    assert dose + Quantity(2, "mass") == Quantity(20, "mass")
    assert dose / 2 == Quantity(9, "mass")
    assert (dose / Quantity(18, "mass")) == Quantity(1)


def test_scalar_arithmetic_promotes():
    assert Quantity(2) * Quantity(3, "bar") == Quantity(6, "bar")
    assert 2 * Quantity(3, "bar") == Quantity(6, "bar")


def test_invalid_unit_arithmetic():
    with pytest.raises(UnitError):
        Quantity(18, "mass") + Quantity(9, "pressure")
    with pytest.raises(UnitError):
        Quantity(18, "mass") * Quantity(2, "time")
    with pytest.raises(UnitError):
        Quantity(18, "mass") < Quantity(9, "time")
    with pytest.raises(UnitError):
        Quantity(1) / Quantity(2, "mass")


def test_comparison_and_equality():
    assert Quantity(1, "mass") < Quantity(1000, "mass")
    assert canonical("ms", 1000) == canonical("s", 1)
    assert Quantity(1, "temp") != Quantity(2, "temp")


def test_display():
    assert fmt(Quantity(36, "mass")) == "36 g"
    assert fmt(Quantity(62.04, "temp")) == "62 °C"
    assert fmt(Quantity(1.5)) == "1.5"
    assert fmt(True) == "true"
    assert fmt_number(0.5) == "0.5"
    assert fmt_number(123.4) == "123"
