import logging
import math
from dataclasses import dataclass

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    Platform,
    UnitOfConductivity,
    UnitOfPressure,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfRatio,
)
from homeassistant.core import HomeAssistant

from custom_components.ac_infinity.const import (
    ConfigurationKey,
    AtType,
    DOMAIN,
    AdvancedSettingsKey,
    DeviceControlKey,
    MdiIcon,
    RoomToRoomFanMode,
)
from custom_components.ac_infinity.core import (
    ACInfinityController,
    ACInfinityControllerEntity,
    ACInfinityControllerReadWriteMixin,
    ACInfinityDeviceCoordinator,
    ACInfinityDeviceListCoordinator,
    ACInfinityEntities,
    ACInfinityEntity,
    ACInfinityEntryData,
    ACInfinityDevice,
    ACInfinityDeviceEntity,
    ACInfinityDeviceReadWriteMixin, enabled_fn_setting, enabled_fn_control,
)

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class ACInfinityNumberEntityDescription(NumberEntityDescription):
    """Describes ACInfinity Number Entities"""

    key: str
    icon: str | None = None
    translation_key: str | None = None
    device_class: NumberDeviceClass | None = None
    mode: NumberMode | None = None
    native_max_value: float | None = None
    native_min_value: float | None = None
    native_step: float | None = None
    native_unit_of_measurement: str | None = None


@dataclass(frozen=True)
class ACInfinityControllerNumberEntityDescription(
    ACInfinityNumberEntityDescription, ACInfinityControllerReadWriteMixin[float]
):
    """Describes ACInfinity Number Controller Entities."""


@dataclass(frozen=True)
class ACInfinityDeviceNumberEntityDescription(
    ACInfinityNumberEntityDescription, ACInfinityDeviceReadWriteMixin[float]
):
    """Describes ACInfinity Number Port Entities."""


def __suitable_fn_controller_setting_temp_impl(
    entity: ACInfinityEntity, controller: ACInfinityController, desired_temp_unit: int
):
    temp_unit = entity.service.get_controller_setting(
        controller.controller_id, AdvancedSettingsKey.TEMP_UNIT, 0
    )

    if temp_unit == desired_temp_unit:
        return entity.service.get_controller_setting_exists(
            controller.controller_id, entity.data_key
        )
    return False


def __suitable_fn_controller_setting_temp_f(
    entity: ACInfinityEntity, controller: ACInfinityController
):
    return (
        not controller.is_ai_controller
        and not controller.is_room_to_room_fan
        and __suitable_fn_controller_setting_temp_impl(entity, controller, 0)
    )


def __suitable_fn_controller_setting_temp_c(
    entity: ACInfinityEntity, controller: ACInfinityController
):
    return (
        not controller.is_ai_controller
        and not controller.is_room_to_room_fan
        and __suitable_fn_controller_setting_temp_impl(entity, controller, 1)
    )


def __suitable_fn_controller_setting_default(
    entity: ACInfinityEntity, controller: ACInfinityController
):
    return (
        not controller.is_ai_controller
        and not controller.is_room_to_room_fan
        and entity.service.get_controller_setting_exists(
            controller.controller_id, entity.data_key
        )
    )


def __suitable_fn_device_control_default(entity: ACInfinityEntity, device: ACInfinityDevice):
    """For basic/AI UIS controllers only; room-to-room fans use their own dedicated entities."""
    return (
        not device.controller.is_room_to_room_fan
        and entity.service.get_device_control_exists(
            device.controller.controller_id, device.device_port, entity.data_key
        )
    )

def __suitable_fn_device_control_basic_controller(entity: ACInfinityEntity, device: ACInfinityDevice):
    """For basic UIS controllers (tent controllers), not room-to-room fans or AI controllers"""
    return (
        not device.controller.is_ai_controller
        and not device.controller.is_room_to_room_fan
        and entity.service.get_device_control_exists(
            device.controller.controller_id, device.device_port, entity.data_key
        )
    )

def __suitable_fn_device_control_ai_controller(entity: ACInfinityEntity, device: ACInfinityDevice):
    return device.controller.is_ai_controller and entity.service.get_device_control_exists(
        device.controller.controller_id, device.device_port, entity.data_key
    )

def __suitable_fn_device_setting_default(entity: ACInfinityEntity, device: ACInfinityDevice):
    """For basic UIS controllers (tent controllers), not room-to-room fans or AI controllers"""
    return (
        not device.controller.is_ai_controller
        and not device.controller.is_room_to_room_fan
        and entity.service.get_device_setting_exists(
            device.controller.controller_id, device.device_port, entity.data_key
        )
    )


def __suitable_fn_device_setting_temp_impl(
    entity: ACInfinityEntity, device: ACInfinityDevice, desired_temp_unit: int
):
    temp_unit = entity.service.get_controller_setting(
        device.controller.controller_id, AdvancedSettingsKey.TEMP_UNIT, 0
    )

    if temp_unit == desired_temp_unit:
        return entity.service.get_device_setting_exists(
            device.controller.controller_id, device.device_port, entity.data_key
        )
    return False


def __suitable_fn_device_setting_temp_f(entity: ACInfinityEntity, device: ACInfinityDevice):
    return (
        not device.controller.is_ai_controller
        and not device.controller.is_room_to_room_fan
        and __suitable_fn_device_setting_temp_impl(entity, device, 0)
    )


def __suitable_fn_device_setting_temp_c(entity: ACInfinityEntity, device: ACInfinityDevice):
    return (
        not device.controller.is_ai_controller
        and not device.controller.is_room_to_room_fan
        and __suitable_fn_device_setting_temp_impl(entity, device, 1)
    )


def __suitable_fn_room_to_room_fan_control(entity: ACInfinityEntity, device: ACInfinityDevice):
    """Room-to-room fans expose their controls at device port 0 (controller level)"""
    return (
        device.controller.is_room_to_room_fan
        and device.device_port == 0
        and entity.service.get_device_control_exists(
            device.controller.controller_id, device.device_port, entity.data_key
        )
    )


def __get_value_fn_controller_setting_default(
    entity: ACInfinityEntity, controller: ACInfinityController
):
    return entity.service.get_controller_setting(
        controller.controller_id, entity.data_key, 0
    )


def __get_value_fn_device_control_default(entity: ACInfinityEntity, device: ACInfinityDevice):
    return entity.service.get_device_control(
        device.controller.controller_id, device.device_port, entity.data_key, 0
    )


def __get_value_fn_room_to_room_timer_minutes(entity: ACInfinityEntity, device: ACInfinityDevice):
    """Room-to-room fan timer duration is stored in seconds; convert to minutes for display."""
    seconds = entity.service.get_device_control(
        device.controller.controller_id, device.device_port, entity.data_key, 0
    )
    return math.floor((seconds or 0) / 60)


def __get_value_fn_device_setting_default(entity: ACInfinityEntity, device: ACInfinityDevice):
    return entity.service.get_device_setting(
        device.controller.controller_id, device.device_port, entity.data_key, 0
    )


def __get_value_fn_cal_temp(entity: ACInfinityEntity, controller: ACInfinityController):
    temp_unit = entity.service.get_controller_setting(
        controller.controller_id, AdvancedSettingsKey.TEMP_UNIT, 0
    )
    return entity.service.get_controller_setting(
        controller.controller_id,
        (
            AdvancedSettingsKey.CALIBRATE_TEMP
            if temp_unit > 0
            else AdvancedSettingsKey.CALIBRATE_TEMP_F
        ),
        0,
    )


def __get_value_fn_vpd_leaf_temp_offset(
    entity: ACInfinityEntity, controller: ACInfinityController
):
    temp_unit = entity.service.get_controller_setting(
        controller.controller_id, AdvancedSettingsKey.TEMP_UNIT, 0
    )
    return entity.service.get_controller_setting(
        controller.controller_id,
        (
            AdvancedSettingsKey.VPD_LEAF_TEMP_OFFSET
            if temp_unit > 0
            else AdvancedSettingsKey.VPD_LEAF_TEMP_OFFSET_F
        ),
        0,
    )


def __get_value_fn_timer_duration(entity: ACInfinityEntity, device: ACInfinityDevice):
    # value configured as minutes but stored as seconds
    return (
        entity.service.get_device_control(
            device.controller.controller_id, device.device_port, entity.data_key, 0
        )
        / 60
    )


def __get_value_fn_vpd_control(entity: ACInfinityEntity, device: ACInfinityDevice):
    # value configured as percent (10.2%) but stored as tenths of a percent (102)
    return (
        entity.service.get_device_control(
            device.controller.controller_id, device.device_port, entity.data_key, 0
        )
        / 10
    )


def __get_value_fn_vpd_setting(entity: ACInfinityEntity, device: ACInfinityDevice):
    # value configured as percent (10.2%) but stored as tenths of a percent (102)
    return (
        entity.service.get_device_setting(
            device.controller.controller_id, device.device_port, entity.data_key, 0
        )
        / 10
    )


def __get_value_fn_dynamic_transition_temp(
    entity: ACInfinityEntity, device: ACInfinityDevice
):
    temp_unit = entity.service.get_controller_setting(
        device.controller.controller_id, AdvancedSettingsKey.TEMP_UNIT, 0
    )

    return entity.service.get_device_setting(
        device.controller.controller_id,
        device.device_port,
        (
            AdvancedSettingsKey.DYNAMIC_TRANSITION_TEMP
            if temp_unit > 0
            else AdvancedSettingsKey.DYNAMIC_TRANSITION_TEMP_F
        ),
        0,
    )


def __get_value_fn_dynamic_buffer_temp(entity: ACInfinityEntity, device: ACInfinityDevice):
    temp_unit = entity.service.get_controller_setting(
        device.controller.controller_id, AdvancedSettingsKey.TEMP_UNIT, 0
    )

    return entity.service.get_device_setting(
        device.controller.controller_id,
        device.device_port,
        (
            AdvancedSettingsKey.DYNAMIC_BUFFER_TEMP
            if temp_unit > 0
            else AdvancedSettingsKey.DYNAMIC_BUFFER_TEMP_F
        ),
        0,
    )


def __set_value_fn_device_setting_default(
    entity: ACInfinityEntity, device: ACInfinityDevice, value: float
):
    return entity.service.update_device_setting(device, entity.data_key, int(value or 0))


def __set_value_fn_device_control_default(
    entity: ACInfinityEntity, device: ACInfinityDevice, value: float
):
    return entity.service.update_device_control(device, entity.data_key, int(value or 0))


def __set_value_fn_room_to_room_target_temp(
    entity: ACInfinityEntity, device: ACInfinityDevice, value: float
):
    """Target temperature is held natively in °F; the API also expects the matching whole °C."""
    fahrenheit = int(round(value or 0))
    celsius = int(round((fahrenheit - 32) * 5 / 9))
    return entity.service.update_device_controls(
        device,
        {
            DeviceControlKey.AUTO_TEMP_HIGH_TRIGGER_F: fahrenheit,
            DeviceControlKey.AUTO_TEMP_HIGH_TRIGGER: celsius,
        },
    )


def __set_value_fn_room_to_room_timer_minutes(
    entity: ACInfinityEntity, device: ACInfinityDevice, value: float
):
    """Room-to-room fan timer duration is stored in seconds; convert from minutes."""
    return entity.service.update_device_control(device, entity.data_key, int(value or 0) * 60)


def __set_value_fn_controller_setting_default(
    entity: ACInfinityEntity, controller: ACInfinityController, value: float
):
    return entity.service.update_controller_setting(
        controller, entity.data_key, int(value or 0)
    )


def __set_value_fn_cal_temp(
    entity: ACInfinityEntity, controller: ACInfinityController, value: float
):
    temp_unit = entity.service.get_controller_setting(
        controller.controller_id, AdvancedSettingsKey.TEMP_UNIT
    )

    # in the event that the user swaps from F to C in the ac infinity app without reloading homeassistant,
    # we need to put bounds on the value since the entity min/max values will still be ±20 instead of ±10
    if temp_unit > 0 and value > 10:
        value = 10
    elif temp_unit > 0 and value < -10:
        value = -10

    return entity.service.update_controller_settings(
        controller,
        (
            {
                AdvancedSettingsKey.CALIBRATE_TEMP: int(value or 0),
                AdvancedSettingsKey.CALIBRATE_TEMP_F: 0,
            }
            if temp_unit > 0
            else {
                AdvancedSettingsKey.CALIBRATE_TEMP: 0,
                AdvancedSettingsKey.CALIBRATE_TEMP_F: int(value or 0),
            }
        ),
    )


def __set_value_fn_vpd_leaf_temp_offset(
    entity: ACInfinityEntity, controller: ACInfinityController, value: float
):
    temp_unit = entity.service.get_controller_setting(
        controller.controller_id, AdvancedSettingsKey.TEMP_UNIT
    )

    # in the event that the user swaps from F to C in the ac infinity app without reloading homeassistant,
    # we need to put bounds on the value since the entity min/max values will still be ±20 instead of ±10
    if temp_unit > 0 and value > 10:
        value = 10
    elif temp_unit > 0 and value < -10:
        value = -10

    return entity.service.update_controller_setting(
        controller,
        (
            AdvancedSettingsKey.VPD_LEAF_TEMP_OFFSET
            if temp_unit > 0
            else AdvancedSettingsKey.VPD_LEAF_TEMP_OFFSET_F
        ),
        int(value or 0),
    )


def __set_value_fn_timer_duration(
    entity: ACInfinityEntity, device: ACInfinityDevice, value: float
):
    # value configured as minutes but stored as seconds
    return entity.service.update_device_control(device, entity.data_key, int((value or 0) * 60))


def __set_value_fn_vpd_control(
    entity: ACInfinityEntity, device: ACInfinityDevice, value: float
):
    # value configured as percent (10.2%) but stored as tenths of a percent (102)
    return entity.service.update_device_control(device, entity.data_key, int((value or 0) * 10))


def __get_value_fn_ph_control(entity: ACInfinityEntity, device: ACInfinityDevice):
    # value configured as pH (6.5) but stored as tenths (65)
    return (
        entity.service.get_device_control(
            device.controller.controller_id, device.device_port, entity.data_key, 0
        )
        / 10
    )


def __set_value_fn_ph_control(
    entity: ACInfinityEntity, device: ACInfinityDevice, value: float
):
    # value configured as pH (6.5) but stored as tenths (65)
    return entity.service.update_device_control(device, entity.data_key, int((value or 0) * 10))


def __set_value_fn_vpd_setting(
    entity: ACInfinityEntity, device: ACInfinityDevice, value: float
):
    # value configured as percent (10.2%) but stored as tenths of a percent (102)
    return entity.service.update_device_setting(device, entity.data_key, int((value or 0) * 10))


# Auto mode temperature triggers are stored twice by the API, once per unit.  The entity's native unit follows
# the controller's unit so whole-degree setpoints round-trip exactly (78°F must not snap through whole °C).
FAHRENHEIT_KEYS = {
    DeviceControlKey.AUTO_TEMP_LOW_TRIGGER: DeviceControlKey.AUTO_TEMP_LOW_TRIGGER_F,
    DeviceControlKey.AUTO_TEMP_HIGH_TRIGGER: DeviceControlKey.AUTO_TEMP_HIGH_TRIGGER_F,
    DeviceControlKey.TARGET_TEMP: DeviceControlKey.TARGET_TEMP_F,
}


def controller_uses_fahrenheit(entity: ACInfinityEntity, device: ACInfinityDevice) -> bool:
    # same polarity as the calibration / dynamic response entities: devCompany > 0 means Celsius.
    # When the unit isn't reported at all, keep the historical Celsius behaviour rather than guessing.
    controller_id = device.controller.controller_id
    if not entity.service.get_controller_setting_exists(controller_id, AdvancedSettingsKey.TEMP_UNIT):
        return False
    return entity.service.get_controller_setting(controller_id, AdvancedSettingsKey.TEMP_UNIT, 0) == 0


def __get_value_fn_auto_temp(entity: ACInfinityEntity, device: ACInfinityDevice):
    key = FAHRENHEIT_KEYS[entity.data_key] if controller_uses_fahrenheit(entity, device) else entity.data_key
    return entity.service.get_device_control(device.controller.controller_id, device.device_port, key, 0)


def __set_value_fn_auto_temp(
    entity: ACInfinityEntity, device: ACInfinityDevice, value: float
):
    # value is received from HA in the entity's native unit; both units must be written
    if controller_uses_fahrenheit(entity, device):
        fahrenheit = int(round(value or 0))
        celsius = int(round((fahrenheit - 32) / 1.8))
    else:
        celsius = int(round(value or 0))
        fahrenheit = int(round((celsius * 1.8) + 32))

    return entity.service.update_device_controls(
        device, {entity.data_key: celsius, FAHRENHEIT_KEYS[entity.data_key]: fahrenheit}
    )


def __set_value_fn_water_temp_high_c(
    entity: ACInfinityEntity, device: ACInfinityDevice, value: float
):
    return entity.service.update_device_controls(
        device,
        {
            DeviceControlKey.WATER_TEMP_HIGH_VALUE: int(value or 0),
            DeviceControlKey.WATER_TEMP_HIGH_VALUE_F: int(round((value * 1.8) + 32, 0)),
        },
    )


def __set_value_fn_water_temp_low_c(
    entity: ACInfinityEntity, device: ACInfinityDevice, value: float
):
    return entity.service.update_device_controls(
        device,
        {
            DeviceControlKey.WATER_TEMP_LOW_VALUE: int(value or 0),
            DeviceControlKey.WATER_TEMP_LOW_VALUE_F: int(round((value * 1.8) + 32, 0)),
        },
    )


def __set_value_fn_water_temp_high_f(
    entity: ACInfinityEntity, device: ACInfinityDevice, value: float
):
    return entity.service.update_device_controls(
        device,
        {
            DeviceControlKey.WATER_TEMP_HIGH_VALUE_F: int(value or 0),
            DeviceControlKey.WATER_TEMP_HIGH_VALUE: int(round(((value - 32) / 1.8), 0)),
        },
    )


def __set_value_fn_water_temp_low_f(
    entity: ACInfinityEntity, device: ACInfinityDevice, value: float
):
    return entity.service.update_device_controls(
        device,
        {
            DeviceControlKey.WATER_TEMP_LOW_VALUE_F: int(value or 0),
            DeviceControlKey.WATER_TEMP_LOW_VALUE: int(round(((value - 32) / 1.8), 0)),
        },
    )


def __set_value_fn_dynamic_transition_temp(
    entity: ACInfinityEntity, device: ACInfinityDevice, value: float
):
    temp_unit = entity.service.get_controller_setting(
        device.controller.controller_id, AdvancedSettingsKey.TEMP_UNIT
    )

    # in the event that the user swaps from F to C in the ac infinity app without reloading homeassistant,
    # we need to put bounds on the value since the entity max values will still be 20 instead of 10
    if temp_unit > 0 and value > 10:
        value = 10

    return entity.service.update_device_settings(
        device,
        (
            {
                AdvancedSettingsKey.DYNAMIC_TRANSITION_TEMP: int(value or 0),
                AdvancedSettingsKey.DYNAMIC_TRANSITION_TEMP_F: int(value or 0) * 2,
            }
            if temp_unit > 0
            else
            {
                AdvancedSettingsKey.DYNAMIC_TRANSITION_TEMP: math.floor(int(value or 0) / 2),
                AdvancedSettingsKey.DYNAMIC_TRANSITION_TEMP_F: int(value or 0),
            }
        ),
    )


def __set_value_fn_dynamic_buffer_temp(
    entity: ACInfinityEntity, device: ACInfinityDevice, value: float
):
    temp_unit = entity.service.get_controller_setting(
        device.controller.controller_id, AdvancedSettingsKey.TEMP_UNIT
    )

    # in the event that the user swaps from F to C in the ac infinity app without reloading homeassistant,
    # we need to put bounds on the value since the entity max values will still be 20 instead of 10
    if temp_unit > 0 and value > 10:
        value = 10

    return entity.service.update_device_settings(
        device,
        (
            {
                AdvancedSettingsKey.DYNAMIC_BUFFER_TEMP: int(value or 0),
                AdvancedSettingsKey.DYNAMIC_BUFFER_TEMP_F: int(value or 0) * 2,
            }
            if temp_unit > 0
            else {
                AdvancedSettingsKey.DYNAMIC_BUFFER_TEMP: math.floor(int(value or 0) / 2),
                AdvancedSettingsKey.DYNAMIC_BUFFER_TEMP_F: int(value or 0),
            }
        ),
    )


CONTROLLER_DESCRIPTIONS: list[ACInfinityControllerNumberEntityDescription] = [
    ACInfinityControllerNumberEntityDescription(
        # F - native value +-20
        key=AdvancedSettingsKey.CALIBRATE_TEMP,
        device_class=None,
        mode=NumberMode.AUTO,
        native_min_value=-20,
        native_max_value=20,
        native_step=1,
        icon=MdiIcon.THERMOMETER_PLUS,
        translation_key="temperature_calibration",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_setting,
        suitable_fn=__suitable_fn_controller_setting_temp_f,
        get_value_fn=__get_value_fn_cal_temp,
        set_value_fn=__set_value_fn_cal_temp,
    ),
    ACInfinityControllerNumberEntityDescription(
        # F - native value +-10
        key=AdvancedSettingsKey.CALIBRATE_TEMP,
        device_class=None,
        mode=NumberMode.AUTO,
        native_min_value=-10,
        native_max_value=10,
        native_step=1,
        icon=MdiIcon.THERMOMETER_PLUS,
        translation_key="temperature_calibration",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_setting,
        suitable_fn=__suitable_fn_controller_setting_temp_c,
        get_value_fn=__get_value_fn_cal_temp,
        set_value_fn=__set_value_fn_cal_temp,
    ),
    ACInfinityControllerNumberEntityDescription(
        key=AdvancedSettingsKey.CALIBRATE_HUMIDITY,
        device_class=None,
        mode=NumberMode.AUTO,
        native_min_value=-10,
        native_max_value=10,
        native_step=1,
        icon=MdiIcon.CLOUD_PERCENT_OUTLINE,
        translation_key="humidity_calibration",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_setting,
        suitable_fn=__suitable_fn_controller_setting_default,
        get_value_fn=__get_value_fn_controller_setting_default,
        set_value_fn=__set_value_fn_controller_setting_default,
    ),
    ACInfinityControllerNumberEntityDescription(
        # F - native value +-20
        key=AdvancedSettingsKey.VPD_LEAF_TEMP_OFFSET,
        device_class=None,
        mode=NumberMode.AUTO,
        native_min_value=-20,
        native_max_value=20,
        native_step=1,
        icon=MdiIcon.LEAF,
        translation_key="vpd_leaf_temperature_offset",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_setting,
        suitable_fn=__suitable_fn_controller_setting_temp_f,
        get_value_fn=__get_value_fn_vpd_leaf_temp_offset,
        set_value_fn=__set_value_fn_vpd_leaf_temp_offset,
    ),
    ACInfinityControllerNumberEntityDescription(
        # C - native value +-10
        key=AdvancedSettingsKey.VPD_LEAF_TEMP_OFFSET,
        device_class=None,
        mode=NumberMode.AUTO,
        native_min_value=-10,
        native_max_value=10,
        native_step=1,
        icon=MdiIcon.LEAF,
        translation_key="vpd_leaf_temperature_offset",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_setting,
        suitable_fn=__suitable_fn_controller_setting_temp_c,
        get_value_fn=__get_value_fn_vpd_leaf_temp_offset,
        set_value_fn=__set_value_fn_vpd_leaf_temp_offset,
    ),
]

DEVICE_DESCRIPTIONS: list[ACInfinityDeviceNumberEntityDescription] = [
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.ON_SPEED,
        device_class=NumberDeviceClass.POWER_FACTOR,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=10,
        native_step=1,
        icon=MdiIcon.KNOB,
        translation_key="on_power",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_basic_controller,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_device_control_default,
        at_type_fn=lambda at_type: True
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.OFF_SPEED,
        device_class=NumberDeviceClass.POWER_FACTOR,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=10,
        native_step=1,
        icon=MdiIcon.KNOB,
        translation_key="off_power",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_basic_controller,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_device_control_default,
        at_type_fn=lambda at_type: True
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.ON_SELF_SPEED,
        device_class=NumberDeviceClass.POWER_FACTOR,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=10,
        native_step=1,
        icon=MdiIcon.KNOB,
        translation_key="on_power",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_ai_controller,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_device_control_default,
        at_type_fn=lambda at_type: at_type != AtType.OFF
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.TIMER_DURATION_TO_ON,
        device_class=NumberDeviceClass.DURATION,
        mode=NumberMode.BOX,
        native_min_value=0,
        native_max_value=1440,
        native_step=1,
        icon=None,  # default
        translation_key="timer_mode_minutes_to_on",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_default,
        get_value_fn=__get_value_fn_timer_duration,
        set_value_fn=__set_value_fn_timer_duration,
        at_type_fn=lambda at_type: at_type == AtType.TIMER_TO_ON
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.TIMER_DURATION_TO_OFF,
        device_class=NumberDeviceClass.DURATION,
        mode=NumberMode.BOX,
        native_min_value=0,
        native_max_value=1440,
        native_step=1,
        icon=None,  # default
        translation_key="timer_mode_minutes_to_off",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_default,
        get_value_fn=__get_value_fn_timer_duration,
        set_value_fn=__set_value_fn_timer_duration,
        at_type_fn=lambda at_type: at_type == AtType.TIMER_TO_OFF
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.CYCLE_DURATION_ON,
        device_class=NumberDeviceClass.DURATION,
        mode=NumberMode.BOX,
        native_min_value=0,
        native_max_value=1440,
        native_step=1,
        icon=None,  # default
        translation_key="cycle_mode_minutes_on",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_default,
        get_value_fn=__get_value_fn_timer_duration,
        set_value_fn=__set_value_fn_timer_duration,
        at_type_fn=lambda at_type: at_type == AtType.CYCLE
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.CYCLE_DURATION_OFF,
        device_class=NumberDeviceClass.DURATION,
        mode=NumberMode.BOX,
        native_min_value=0,
        native_max_value=1440,
        native_step=1,
        icon=None,  # default
        translation_key="cycle_mode_minutes_off",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_default,
        get_value_fn=__get_value_fn_timer_duration,
        set_value_fn=__set_value_fn_timer_duration,
        at_type_fn=lambda at_type: at_type == AtType.CYCLE
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.VPD_LOW_TRIGGER,
        device_class=NumberDeviceClass.PRESSURE,
        mode=NumberMode.BOX,
        native_min_value=0,
        native_max_value=9.9,
        native_step=0.1,
        icon=MdiIcon.WATER_THERMOMETER_OUTLINE,
        translation_key="vpd_mode_low_trigger",
        native_unit_of_measurement=UnitOfPressure.KPA,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_default,
        get_value_fn=__get_value_fn_vpd_control,
        set_value_fn=__set_value_fn_vpd_control,
        at_type_fn=lambda at_type: at_type == AtType.VPD
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.VPD_HIGH_TRIGGER,
        device_class=NumberDeviceClass.PRESSURE,
        mode=NumberMode.BOX,
        native_min_value=0,
        native_max_value=9.9,
        native_step=0.1,
        icon=MdiIcon.WATER_THERMOMETER_OUTLINE,
        translation_key="vpd_mode_high_trigger",
        native_unit_of_measurement=UnitOfPressure.KPA,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_default,
        get_value_fn=__get_value_fn_vpd_control,
        set_value_fn=__set_value_fn_vpd_control,
        at_type_fn=lambda at_type: at_type == AtType.VPD
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.TARGET_VPD,
        device_class=NumberDeviceClass.PRESSURE,
        mode=NumberMode.BOX,
        native_min_value=0,
        native_max_value=9.9,
        native_step=0.1,
        icon=MdiIcon.WATER_THERMOMETER_OUTLINE,
        translation_key="target_vpd",
        native_unit_of_measurement=UnitOfPressure.KPA,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_default,
        get_value_fn=__get_value_fn_vpd_control,
        set_value_fn=__set_value_fn_vpd_control,
        at_type_fn=lambda at_type: at_type == AtType.VPD
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.AUTO_HUMIDITY_LOW_TRIGGER,
        device_class=NumberDeviceClass.HUMIDITY,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        icon=MdiIcon.WATER_PERCENT,
        translation_key="auto_mode_humidity_low_trigger",
        native_unit_of_measurement=PERCENTAGE,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_default,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_device_control_default,
        at_type_fn=lambda at_type: at_type == AtType.AUTO
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.AUTO_HUMIDITY_HIGH_TRIGGER,
        device_class=NumberDeviceClass.HUMIDITY,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        icon=MdiIcon.WATER_PERCENT,
        translation_key="auto_mode_humidity_high_trigger",
        native_unit_of_measurement=PERCENTAGE,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_default,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_device_control_default,
        at_type_fn=lambda at_type: at_type == AtType.AUTO
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.TARGET_HUMI,
        device_class=NumberDeviceClass.HUMIDITY,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        icon=MdiIcon.WATER_PERCENT,
        translation_key="target_humidity",
        native_unit_of_measurement=PERCENTAGE,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_default,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_device_control_default,
        at_type_fn=lambda at_type: at_type == AtType.AUTO
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.CO2_LOW_VALUE,
        device_class=None,
        mode=NumberMode.BOX,
        native_min_value=0,
        native_max_value=9999,
        native_step=1,
        icon=None,
        translation_key="co2_low_trigger",
        native_unit_of_measurement=UnitOfRatio.PARTS_PER_MILLION,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_ai_controller,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_device_control_default,
        at_type_fn=lambda at_type: at_type == AtType.CO2,
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.CO2_FAN_HIGH_VALUE,
        device_class=None,
        mode=NumberMode.BOX,
        native_min_value=0,
        native_max_value=9999,
        native_step=1,
        icon=None,
        translation_key="co2_fan_high_trigger",
        native_unit_of_measurement=UnitOfRatio.PARTS_PER_MILLION,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_ai_controller,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_device_control_default,
        at_type_fn=lambda at_type: at_type == AtType.CO2_FAN,
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.MOISTURE_LOW_VALUE,
        device_class=NumberDeviceClass.MOISTURE,
        mode=NumberMode.BOX,
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        icon=MdiIcon.WATER_PERCENT,
        translation_key="moisture_low_trigger",
        native_unit_of_measurement=PERCENTAGE,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_ai_controller,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_device_control_default,
        at_type_fn=lambda at_type: at_type == AtType.MOISTURE,
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.EC_TDS_LOW_VALUE_EC_MS,
        device_class=None,
        mode=NumberMode.BOX,
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        icon=MdiIcon.SINE_WAVE,
        translation_key="ec_tds_low_trigger",
        native_unit_of_measurement=UnitOfConductivity.MILLISIEMENS_PER_CM,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_ai_controller,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_device_control_default,
        at_type_fn=lambda at_type: at_type == AtType.EC,
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.PH_HIGH_VALUE,
        device_class=None,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=14,
        native_step=0.1,
        icon=MdiIcon.PH,
        translation_key="ph_high_trigger",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_ai_controller,
        get_value_fn=__get_value_fn_ph_control,
        set_value_fn=__set_value_fn_ph_control,
        at_type_fn=lambda at_type: at_type == AtType.PH,
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.PH_LOW_VALUE,
        device_class=None,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=14,
        native_step=0.1,
        icon=MdiIcon.PH,
        translation_key="ph_low_trigger",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_ai_controller,
        get_value_fn=__get_value_fn_ph_control,
        set_value_fn=__set_value_fn_ph_control,
        at_type_fn=lambda at_type: at_type == AtType.PH,
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.WATER_TEMP_HIGH_VALUE,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.BOX,
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        icon=None,
        translation_key="water_temp_high_trigger",
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_ai_controller,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_water_temp_high_c,
        at_type_fn=lambda at_type: at_type == AtType.WATER_TEMP,
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.WATER_TEMP_LOW_VALUE,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.BOX,
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        icon=None,
        translation_key="water_temp_low_trigger",
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_ai_controller,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_water_temp_low_c,
        at_type_fn=lambda at_type: at_type == AtType.WATER_TEMP,
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.WATER_TEMP_HIGH_VALUE_F,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.FAHRENHEIT,
        mode=NumberMode.BOX,
        native_min_value=32,
        native_max_value=212,
        native_step=1,
        icon=None,
        translation_key="water_temp_high_trigger",
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_ai_controller,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_water_temp_high_f,
        at_type_fn=lambda at_type: at_type == AtType.WATER_TEMP,
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.WATER_TEMP_LOW_VALUE_F,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.FAHRENHEIT,
        mode=NumberMode.BOX,
        native_min_value=32,
        native_max_value=212,
        native_step=1,
        icon=None,
        translation_key="water_temp_low_trigger",
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_ai_controller,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_water_temp_low_f,
        at_type_fn=lambda at_type: at_type == AtType.WATER_TEMP,
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.AUTO_TEMP_LOW_TRIGGER,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=90,
        native_step=1,
        icon=None,
        translation_key="auto_mode_temp_low_trigger",
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_default,
        get_value_fn=__get_value_fn_auto_temp,
        set_value_fn=__set_value_fn_auto_temp,
        at_type_fn=lambda at_type: at_type == AtType.AUTO
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.AUTO_TEMP_HIGH_TRIGGER,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=90,
        native_step=1,
        icon=None,
        translation_key="auto_mode_temp_high_trigger",
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_default,
        get_value_fn=__get_value_fn_auto_temp,
        set_value_fn=__set_value_fn_auto_temp,
        at_type_fn=lambda at_type: at_type == AtType.AUTO
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.TARGET_TEMP,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=90,
        native_step=1,
        icon=None,
        translation_key="target_temp",
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_device_control_default,
        get_value_fn=__get_value_fn_auto_temp,
        set_value_fn=__set_value_fn_auto_temp,
        at_type_fn=lambda at_type: at_type == AtType.AUTO
    ),
    ACInfinityDeviceNumberEntityDescription(
        # F - native value 0-20
        key=AdvancedSettingsKey.DYNAMIC_TRANSITION_TEMP,
        device_class=None,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=20,
        native_step=1,
        icon=MdiIcon.THERMOMETER_PLUS,
        translation_key="dynamic_transition_temp",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_setting,
        suitable_fn=__suitable_fn_device_setting_temp_f,
        get_value_fn=__get_value_fn_dynamic_transition_temp,
        set_value_fn=__set_value_fn_dynamic_transition_temp,
        at_type_fn=lambda at_type: True
    ),
    ACInfinityDeviceNumberEntityDescription(
        # C - native value 0-10
        key=AdvancedSettingsKey.DYNAMIC_TRANSITION_TEMP,
        device_class=None,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=10,
        native_step=1,
        icon=MdiIcon.THERMOMETER_PLUS,
        translation_key="dynamic_transition_temp",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_setting,
        suitable_fn=__suitable_fn_device_setting_temp_c,
        get_value_fn=__get_value_fn_dynamic_transition_temp,
        set_value_fn=__set_value_fn_dynamic_transition_temp,
        at_type_fn=lambda at_type: True
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=AdvancedSettingsKey.DYNAMIC_TRANSITION_HUMIDITY,
        device_class=None,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=10,
        native_step=1,
        icon=MdiIcon.CLOUD_PERCENT_OUTLINE,
        translation_key="dynamic_transition_humidity",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_setting,
        suitable_fn=__suitable_fn_device_setting_default,
        get_value_fn=__get_value_fn_device_setting_default,
        set_value_fn=__set_value_fn_device_setting_default,
        at_type_fn=lambda at_type: True
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=AdvancedSettingsKey.DYNAMIC_TRANSITION_VPD,
        device_class=None,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=1,
        native_step=0.1,
        icon=MdiIcon.LEAF,
        translation_key="dynamic_transition_vpd",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_setting,
        suitable_fn=__suitable_fn_device_setting_default,
        get_value_fn=__get_value_fn_vpd_setting,
        set_value_fn=__set_value_fn_vpd_setting,
        at_type_fn=lambda at_type: True
    ),
    ACInfinityDeviceNumberEntityDescription(
        # F - native value 0-20
        key=AdvancedSettingsKey.DYNAMIC_BUFFER_TEMP,
        device_class=None,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=20,
        native_step=1,
        icon=MdiIcon.THERMOMETER_PLUS,
        translation_key="dynamic_buffer_temp",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_setting,
        suitable_fn=__suitable_fn_device_setting_temp_f,
        get_value_fn=__get_value_fn_dynamic_buffer_temp,
        set_value_fn=__set_value_fn_dynamic_buffer_temp,
        at_type_fn=lambda at_type: True
    ),
    ACInfinityDeviceNumberEntityDescription(
        # C - native value 0-10
        key=AdvancedSettingsKey.DYNAMIC_BUFFER_TEMP,
        device_class=None,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=10,
        native_step=1,
        icon=MdiIcon.THERMOMETER_PLUS,
        translation_key="dynamic_buffer_temp",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_setting,
        suitable_fn=__suitable_fn_device_setting_temp_c,
        get_value_fn=__get_value_fn_dynamic_buffer_temp,
        set_value_fn=__set_value_fn_dynamic_buffer_temp,
        at_type_fn=lambda at_type: True
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=AdvancedSettingsKey.DYNAMIC_BUFFER_HUMIDITY,
        device_class=None,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=10,
        native_step=1,
        icon=MdiIcon.CLOUD_PERCENT_OUTLINE,
        translation_key="dynamic_buffer_humidity",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_setting,
        suitable_fn=__suitable_fn_device_setting_default,
        get_value_fn=__get_value_fn_device_setting_default,
        set_value_fn=__set_value_fn_device_setting_default,
        at_type_fn=lambda at_type: True
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=AdvancedSettingsKey.DYNAMIC_BUFFER_VPD,
        device_class=None,
        mode=NumberMode.AUTO,
        native_min_value=0,
        native_max_value=1,
        native_step=0.1,
        icon=MdiIcon.LEAF,
        translation_key="dynamic_buffer_vpd",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_setting,
        suitable_fn=__suitable_fn_device_setting_default,
        get_value_fn=__get_value_fn_vpd_setting,
        set_value_fn=__set_value_fn_vpd_setting,
        at_type_fn=lambda at_type: True
    ),
    ACInfinityDeviceNumberEntityDescription(
        key=AdvancedSettingsKey.SUNRISE_TIMER_DURATION,
        device_class=NumberDeviceClass.DURATION,
        mode=NumberMode.BOX,
        native_min_value=0,
        native_max_value=360,
        native_step=1,
        icon=None,  # default
        translation_key="sunrise_timer_minutes",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        enabled_fn=enabled_fn_setting,
        suitable_fn=__suitable_fn_device_setting_default,
        get_value_fn=__get_value_fn_device_setting_default,
        set_value_fn=__set_value_fn_device_setting_default,
        at_type_fn=lambda at_type: True
    ),
    # Room-to-room fan controls (AC-TWT6, devType 33).
    # Field mapping confirmed via packet capture of the official app against a live unit
    # (the existing UIS/AI atType and key semantics do not apply to this device type).
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.ON_SPEED,
        device_class=NumberDeviceClass.POWER_FACTOR,
        mode=NumberMode.SLIDER,
        native_min_value=1,
        native_max_value=10,
        native_step=1,
        icon=MdiIcon.KNOB,
        translation_key="room_to_room_fan_speed",
        native_unit_of_measurement=None,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_room_to_room_fan_control,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_device_control_default,
        at_type_fn=lambda at_type: True,  # max speed the controller may reach; applies in every mode
    ),
    # Single target-temperature entity, stored natively in °F; Home Assistant converts display and
    # input to the user's unit system. The setter writes both the °F and °C fields the API expects.
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.AUTO_TEMP_HIGH_TRIGGER_F,
        device_class=NumberDeviceClass.TEMPERATURE,
        mode=NumberMode.BOX,
        native_min_value=32,
        native_max_value=104,
        native_step=1,
        icon=None,
        translation_key="room_to_room_target_temp",
        native_unit_of_measurement=UnitOfTemperature.FAHRENHEIT,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_room_to_room_fan_control,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_room_to_room_target_temp,
        at_type_fn=lambda at_type: at_type == RoomToRoomFanMode.TEMP_TARGET,
    ),
    # AI mode's temperature differential. Confirmed via capture: this reuses the UIS
    # "targetHumi" field name, despite the value being a temperature differential in °F
    # rather than a humidity percentage, for this device type.
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.TARGET_HUMI,
        device_class=None,
        mode=NumberMode.BOX,
        native_min_value=1,
        native_max_value=10,
        native_step=1,
        icon=MdiIcon.THERMOMETER_PLUS,
        translation_key="room_to_room_ai_differential",
        native_unit_of_measurement=UnitOfTemperature.FAHRENHEIT,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_room_to_room_fan_control,
        get_value_fn=__get_value_fn_device_control_default,
        set_value_fn=__set_value_fn_device_control_default,
        at_type_fn=lambda at_type: at_type == RoomToRoomFanMode.AI_DIFFERENTIAL,
    ),
    # Timer mode duration. The API stores this in seconds (confirmed: 1800=30min,
    # 7200=2hr); this entity presents it in minutes for usability.
    ACInfinityDeviceNumberEntityDescription(
        key=DeviceControlKey.TIMER_DURATION_TO_OFF,
        device_class=NumberDeviceClass.DURATION,
        mode=NumberMode.BOX,
        native_min_value=1,
        native_max_value=480,
        native_step=1,
        icon=None,
        translation_key="room_to_room_timer_duration",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        enabled_fn=enabled_fn_control,
        suitable_fn=__suitable_fn_room_to_room_fan_control,
        get_value_fn=__get_value_fn_room_to_room_timer_minutes,
        set_value_fn=__set_value_fn_room_to_room_timer_minutes,
        at_type_fn=lambda at_type: at_type == RoomToRoomFanMode.TIMER,
    ),
]


def number_display_type(entity: ACInfinityEntity) -> NumberMode | None:
    """The display type chosen in the options flow for every number entity, or None to keep each entity's default."""
    entry = entity.coordinator.config_entry
    value = entry.data.get(ConfigurationKey.NUMBER_DISPLAY_TYPE) if entry is not None else None
    return NumberMode(value) if value in (NumberMode.BOX, NumberMode.SLIDER) else None


class ACInfinityControllerNumberEntity(ACInfinityControllerEntity, NumberEntity):
    entity_description: ACInfinityControllerNumberEntityDescription

    def __init__(
        self,
        list_coordinator: ACInfinityDeviceListCoordinator,
        device_coordinator: ACInfinityDeviceCoordinator,
        description: ACInfinityControllerNumberEntityDescription,
        controller: ACInfinityController,
    ) -> None:
        super().__init__(
            controller,
            description.enabled_fn,
            description.suitable_fn,
            description.key,
            Platform.NUMBER,
            list_coordinator,
            device_coordinator,
        )
        self.entity_description = description

    @property
    def mode(self) -> NumberMode:
        return number_display_type(self) or super().mode

    @property
    def native_value(self) -> float | None:
        return self.entity_description.get_value_fn(self, self.controller)

    async def async_set_native_value(self, value: float) -> None:
        _LOGGER.info(
            'User requesting value update of entity "%s" to "%s"', self.unique_id, value
        )
        await self.entity_description.set_value_fn(self, self.controller, value)
        self.notify_device_update()


class ACInfinityDeviceNumberEntity(ACInfinityDeviceEntity, NumberEntity):
    entity_description: ACInfinityDeviceNumberEntityDescription

    def __init__(
        self,
        list_coordinator: ACInfinityDeviceListCoordinator,
        device_coordinator: ACInfinityDeviceCoordinator,
        description: ACInfinityDeviceNumberEntityDescription,
        device: ACInfinityDevice,
    ) -> None:
        super().__init__(
            device, description.enabled_fn, description.suitable_fn, description.at_type_fn, description.key, Platform.NUMBER, list_coordinator, device_coordinator
        )
        self.entity_description = description

    @property
    def mode(self) -> NumberMode:
        return number_display_type(self) or super().mode

    @property
    def native_value(self) -> float | None:
        return self.entity_description.get_value_fn(self, self.device_port)

    @property
    def native_unit_of_measurement(self) -> str | None:
        if self.data_key in FAHRENHEIT_KEYS and controller_uses_fahrenheit(self, self.device_port):
            return UnitOfTemperature.FAHRENHEIT
        return super().native_unit_of_measurement

    @property
    def native_min_value(self) -> float:
        if self.data_key in FAHRENHEIT_KEYS and controller_uses_fahrenheit(self, self.device_port):
            return 32
        return super().native_min_value

    @property
    def native_max_value(self) -> float:
        if self.data_key in FAHRENHEIT_KEYS and controller_uses_fahrenheit(self, self.device_port):
            return 194
        return super().native_max_value

    async def async_set_native_value(self, value: float) -> None:
        _LOGGER.info(
            'User requesting value update of entity "%s" to "%s"', self.unique_id, value
        )
        await self.entity_description.set_value_fn(self, self.device_port, value)
        self.notify_device_update()


async def async_setup_entry(
    hass: HomeAssistant, config: ConfigEntry, add_entities_callback
) -> None:
    """Set up the AC Infinity Platform."""

    entry_data: ACInfinityEntryData = hass.data[DOMAIN][config.entry_id]
    controllers = entry_data.service.get_all_controller_properties()

    entities = ACInfinityEntities(config, entry_data)
    for controller in controllers:

        controller_device_coordinator = entry_data.device_coordinators[controller.controller_id]
        for controller_description in CONTROLLER_DESCRIPTIONS:
            controller_entity = ACInfinityControllerNumberEntity(
                entry_data.list_coordinator, controller_device_coordinator, controller_description, controller
            )

            entities.append_if_suitable(controller_entity)

        for device in controller.devices:
            device_coordinator = entry_data.device_coordinators[controller.controller_id]
            for device_description in DEVICE_DESCRIPTIONS:
                device_entity = ACInfinityDeviceNumberEntity(
                    entry_data.list_coordinator, device_coordinator, device_description, device
                )

                entities.append_if_suitable(device_entity)

    add_entities_callback(entities)
