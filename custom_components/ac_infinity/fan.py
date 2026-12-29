import logging
import math
from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.util.percentage import percentage_to_ranged_value, ranged_value_to_percentage

from custom_components.ac_infinity.const import (
    DOMAIN,
    AdvancedSettingsKey,
    AtType,
    DeviceControlKey,
    DevicePropertyKey,
)
from custom_components.ac_infinity.core import (
    ACInfinityDevice,
    ACInfinityDeviceCoordinator,
    ACInfinityDeviceEntity,
    ACInfinityDeviceListCoordinator,
    ACInfinityEntities,
    ACInfinityEntity,
    ACInfinityEntryData,
    enabled_fn_control,
)
from custom_components.ac_infinity.select import DEVICE_LOAD_TYPE_OPTIONS, MODE_OPTIONS, MODE_OPTIONS_REVERSE

_LOGGER = logging.getLogger(__name__)

SPEED_RANGE = (1, 10)

FAN_LOAD_TYPES = {
    6,  # Fan
    134,  # Circulation Fan
    135,  # Ventilation Fan
}

# Ports explicitly configured as something other than a fan. Ports with no device type (0), or with a
# type we don't recognize, are still offered as fans because the type is often left unset in the app.
NON_FAN_LOAD_TYPES = set(DEVICE_LOAD_TYPE_OPTIONS) - FAN_LOAD_TYPES - {0}

# On and Off are included so there is a visible way to leave an automatic mode from the preset list
PRESET_MODES = list(MODE_OPTIONS.values())

# One-shot countdowns shouldn't be restarted by simply turning the fan back on
NON_RESUMABLE_AT_TYPES = {AtType.OFF, AtType.TIMER_TO_ON, AtType.TIMER_TO_OFF}


def _on_speed_key(device: ACInfinityDevice) -> str:
    """AI controllers store the On mode speed under a different key than the other controllers"""
    return DeviceControlKey.ON_SELF_SPEED if device.controller.is_ai_controller else DeviceControlKey.ON_SPEED


def _suitable_fn_fan(entity: ACInfinityEntity, device: ACInfinityDevice) -> bool:
    controller_id = device.controller.controller_id
    load_type = entity.service.get_device_setting(
        controller_id, device.device_port, AdvancedSettingsKey.DEVICE_LOAD_TYPE, 0
    )
    return (
        load_type not in NON_FAN_LOAD_TYPES
        and entity.service.get_device_control_exists(controller_id, device.device_port, DeviceControlKey.AT_TYPE)
        and entity.service.get_device_control_exists(controller_id, device.device_port, _on_speed_key(device))
    )


class ACInfinityDeviceFanEntity(ACInfinityDeviceEntity, FanEntity):
    """Combines the active mode, on power, and current power of a port into a single fan"""

    # This is the main feature of the device, so it takes on the name of the device itself
    _attr_name = None
    _attr_preset_modes = PRESET_MODES
    _attr_speed_count = SPEED_RANGE[1]
    _attr_supported_features = (
        FanEntityFeature.SET_SPEED
        | FanEntityFeature.PRESET_MODE
        | FanEntityFeature.TURN_ON
        | FanEntityFeature.TURN_OFF
    )

    def __init__(
        self,
        list_coordinator: ACInfinityDeviceListCoordinator,
        device_coordinator: ACInfinityDeviceCoordinator,
        device: ACInfinityDevice,
    ) -> None:
        super().__init__(
            device, enabled_fn_control, _suitable_fn_fan, None, "fan", Platform.FAN, list_coordinator, device_coordinator
        )
        self._resume_at_type = AtType.ON

    def _get_control(self, key: str, default_value: int) -> int:
        return self.service.get_device_control(
            self.device_port.controller.controller_id, self.device_port.device_port, key, default_value
        )

    def _get_property(self, key: str, default_value: int) -> int:
        return self.service.get_device_property(
            self.device_port.controller.controller_id, self.device_port.device_port, key, default_value
        )

    @property
    def _at_type(self) -> int:
        return self._get_control(DeviceControlKey.AT_TYPE, AtType.OFF)

    @property
    def _speed(self) -> int:
        """Speed of the fan, from 0 to 10.

        On and Off run at a fixed speed, so the setting is used. This avoids showing a stale speed between a
        change and the next poll. In every other mode, only the controller knows how fast the fan is running.
        """
        match self._at_type:
            case AtType.OFF:
                # Standard controllers have a configurable minimum speed that applies while in Off mode
                if self.device_port.controller.is_ai_controller:
                    return 0
                return self._get_control(DeviceControlKey.OFF_SPEED, 0)
            case AtType.ON:
                return self._get_control(_on_speed_key(self.device_port), 0)
            case _:
                return self._get_property(DevicePropertyKey.SPEAK, 0)

    @property
    def is_on(self) -> bool:
        """Returns true if the fan is running, which is not the same as being in a mode other than Off"""
        return self._speed > 0

    @property
    def percentage(self) -> int:
        speed = self._speed
        return ranged_value_to_percentage(SPEED_RANGE, speed) if speed > 0 else 0

    @property
    def preset_mode(self) -> str | None:
        return MODE_OPTIONS.get(self._at_type)

    def _remember_at_type(self) -> None:
        if self._at_type in MODE_OPTIONS and self._at_type not in NON_RESUMABLE_AT_TYPES:
            self._resume_at_type = self._at_type

    @callback
    def _handle_coordinator_update(self) -> None:
        self._remember_at_type()
        super()._handle_coordinator_update()

    async def _async_update_controls(self, key_values: dict[str, int]) -> None:
        _LOGGER.info('User requesting value update of entity "%s" to "%s"', self.unique_id, key_values)
        await self.service.update_device_controls(self.device_port, key_values)
        self.notify_device_update()

    async def async_turn_on(
        self, percentage: int | None = None, preset_mode: str | None = None, **kwargs: Any
    ) -> None:
        """Turns the fan on, resuming the mode it was in before it was turned off if none is requested"""
        if preset_mode is not None:
            await self.async_set_preset_mode(preset_mode)
        elif percentage is not None:
            await self.async_set_percentage(percentage)
        elif self._at_type == AtType.OFF and self._resume_at_type != AtType.ON:
            await self._async_update_controls({DeviceControlKey.AT_TYPE: self._resume_at_type})
        elif self._at_type in (AtType.OFF, AtType.ON) or not self.is_on:
            speed_key = _on_speed_key(self.device_port)
            speed = max(self._get_control(speed_key, 0), SPEED_RANGE[0])
            await self._async_update_controls({DeviceControlKey.AT_TYPE: AtType.ON, speed_key: speed})

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._remember_at_type()
        await self._async_update_controls({DeviceControlKey.AT_TYPE: AtType.OFF})

    async def async_set_percentage(self, percentage: int) -> None:
        """Sets a fixed speed, which takes the fan out of any automatic mode"""
        if percentage == 0:
            await self.async_turn_off()
            return

        speed = math.ceil(percentage_to_ranged_value(SPEED_RANGE, percentage))
        await self._async_update_controls(
            {DeviceControlKey.AT_TYPE: AtType.ON, _on_speed_key(self.device_port): speed}
        )

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        self._remember_at_type()
        await self._async_update_controls({DeviceControlKey.AT_TYPE: MODE_OPTIONS_REVERSE[preset_mode]})


async def async_setup_entry(
    hass: HomeAssistant, config: ConfigEntry, add_entities_callback
) -> None:
    """Set up the AC Infinity Platform."""

    entry_data: ACInfinityEntryData = hass.data[DOMAIN][config.entry_id]

    entities = ACInfinityEntities(config)
    for controller in entry_data.service.get_all_controller_properties():
        device_coordinator = entry_data.device_coordinators[controller.controller_id]
        for device in controller.devices:
            entities.append_if_suitable(
                ACInfinityDeviceFanEntity(entry_data.list_coordinator, device_coordinator, device)
            )

    add_entities_callback(entities)
