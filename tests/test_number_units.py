import pytest
from homeassistant.components.number.const import DEVICE_CLASS_UNITS

from custom_components.ac_infinity.number import (
    CONTROLLER_DESCRIPTIONS,
    DEVICE_DESCRIPTIONS,
)


# Home Assistant warns once per entity when a number entity's native unit is not valid for its
# device class, and has announced that it will stop accepting it in 2027.5.
@pytest.mark.parametrize(
    "description",
    [*CONTROLLER_DESCRIPTIONS, *DEVICE_DESCRIPTIONS],
    ids=lambda d: str(d.key),
)
def test_unit_is_valid_for_device_class(description):
    if description.device_class is None:
        return
    allowed = DEVICE_CLASS_UNITS.get(description.device_class)
    assert allowed is not None, f"{description.key}: no unit table for {description.device_class}"
    assert description.native_unit_of_measurement in allowed, (
        f"{description.key}: unit {description.native_unit_of_measurement!r} "
        f"is not valid for {description.device_class}"
    )
