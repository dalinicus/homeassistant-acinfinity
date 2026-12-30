from copy import deepcopy

import pytest
from pytest_mock import MockFixture

from custom_components.ac_infinity.const import (
    DOMAIN,
    AdvancedSettingsKey,
    AtType,
    DeviceControlKey,
    DevicePropertyKey,
)
from custom_components.ac_infinity.fan import PRESET_MODES, ACInfinityDeviceFanEntity, async_setup_entry
from custom_components.ac_infinity.select import MODE_OPTIONS
from tests import ACTestObjects, execute_and_get_device_entity, setup_entity_mocks
from tests.data_models import AI_DEVICE_ID, AI_MAC_ADDR, DEVICE_ID, MAC_ADDR

STANDARD = (DEVICE_ID, MAC_ADDR, DeviceControlKey.ON_SPEED)
AI = (AI_DEVICE_ID, AI_MAC_ADDR, DeviceControlKey.ON_SELF_SPEED)
AT_TYPE = DeviceControlKey.AT_TYPE


@pytest.fixture
def setup(mocker: MockFixture):
    test_objects = setup_entity_mocks(mocker)
    data = test_objects.service.data

    # start with every port configured as a fan, on both types of controller
    for port in range(1, 5):
        source, target = (str(DEVICE_ID), port), (str(AI_DEVICE_ID), port)
        for cache in (data.device_controls, data.device_settings, data.device_properties):
            cache[source] = deepcopy(cache[source])
            cache[target] = deepcopy(cache[source])
        data.device_settings[source][AdvancedSettingsKey.DEVICE_LOAD_TYPE] = 6
        data.device_settings[target][AdvancedSettingsKey.DEVICE_LOAD_TYPE] = 135

    return test_objects


async def get_fan(test_objects: ACTestObjects, controller=STANDARD, port=1, speak=None, **controls):
    device_id, mac_addr, _ = controller
    data = test_objects.service.data
    data.device_controls[(str(device_id), port)].update(controls)
    if speak is not None:
        data.device_properties[(str(device_id), port)][DevicePropertyKey.SPEAK] = speak

    entity = await execute_and_get_device_entity(test_objects, async_setup_entry, port, "fan", mac_addr)
    assert isinstance(entity, ACInfinityDeviceFanEntity)
    return entity


@pytest.mark.asyncio
class TestFans:
    async def test_async_setup_all_fans_created(self, setup):
        await async_setup_entry(setup.hass, setup.config_entry, setup.entities.add_entities_callback)
        assert len(setup.entities.added_entities) == 8

    @pytest.mark.parametrize("controller", [STANDARD, AI])
    @pytest.mark.parametrize("port", [1, 2, 3, 4])
    async def test_async_setup_fan_created_for_each_port(self, setup, controller, port):
        entity = await get_fan(setup, controller, port)

        assert entity.unique_id == f"{DOMAIN}_{controller[1]}_port_{port}_fan"
        assert entity.name is None
        assert entity.speed_count == 10
        assert entity.device_info is not None

    @pytest.mark.parametrize(
        "load_type,created",
        [(None, True), (0, True), (6, True), (7, True), (134, True), (135, True)]
        + [(t, False) for t in (1, 2, 3, 4, 5, 8, 128, 129, 130, 131, 132, 133, 136, 137, 138)],
    )
    async def test_fan_only_created_for_suitable_load_types(self, setup, load_type, created):
        for settings in setup.service.data.device_settings.values():
            settings[AdvancedSettingsKey.DEVICE_LOAD_TYPE] = load_type

        await async_setup_entry(setup.hass, setup.config_entry, setup.entities.add_entities_callback)
        assert len(setup.entities.added_entities) == (8 if created else 0)

    async def test_preset_modes_match_active_mode_options(self, setup):
        entity = await get_fan(setup)
        assert entity.preset_modes == PRESET_MODES == list(MODE_OPTIONS.values())

    @pytest.mark.parametrize("controller", [STANDARD, AI])
    @pytest.mark.parametrize("speed,percentage", [(0, 0), (1, 10), (3, 30), (10, 100)])
    async def test_on_mode_uses_speed_setting(self, setup, controller, speed, percentage):
        entity = await get_fan(setup, controller, speak=9, **{AT_TYPE: AtType.ON, controller[2]: speed})

        assert entity.is_on == (speed > 0)
        assert entity.percentage == percentage
        assert entity.preset_mode == "On"

    @pytest.mark.parametrize("controller", [STANDARD, AI])
    @pytest.mark.parametrize("at_type", [t for t in MODE_OPTIONS if t not in (AtType.OFF, AtType.ON)])
    @pytest.mark.parametrize("speak,percentage", [(None, 0), (0, 0), (4, 40)])
    async def test_automatic_modes_use_actual_speed(self, setup, controller, at_type, speak, percentage):
        entity = await get_fan(setup, controller, **{AT_TYPE: at_type, controller[2]: 8})
        setup.service.data.device_properties[(str(controller[0]), 1)][DevicePropertyKey.SPEAK] = speak

        assert entity.is_on == (percentage > 0)
        assert entity.percentage == percentage
        assert entity.preset_mode == MODE_OPTIONS[at_type]

    async def test_unknown_mode_uses_actual_speed(self, setup):
        entity = await get_fan(setup, AI, speak=4, **{AT_TYPE: 16})

        assert entity.percentage == 40
        assert entity.preset_mode is None

    @pytest.mark.parametrize("at_type", [None, AtType.OFF])
    async def test_off_mode(self, setup, at_type):
        entity = await get_fan(setup, AI, speak=9, **{AT_TYPE: at_type})

        assert entity.is_on is False
        assert entity.percentage == 0
        assert entity.preset_mode == "Off"

    async def test_off_mode_with_minimum_speed_is_running(self, setup):
        entity = await get_fan(setup, **{AT_TYPE: AtType.OFF, DeviceControlKey.OFF_SPEED: 2})

        assert entity.is_on is True
        assert entity.percentage == 20

    @pytest.mark.parametrize("controller", [STANDARD, AI])
    @pytest.mark.parametrize("at_type", [AtType.OFF, AtType.ON, AtType.AUTO])
    @pytest.mark.parametrize("percentage,speed", [(1, 1), (10, 1), (33, 4), (70, 7), (100, 10)])
    async def test_set_percentage(self, setup, controller, at_type, percentage, speed):
        entity = await get_fan(setup, controller, **{AT_TYPE: at_type})
        await entity.async_set_percentage(percentage)

        setup.port_control_sets_mock.assert_called_once_with(
            entity.device_port, {AT_TYPE: AtType.ON, controller[2]: speed}
        )

    async def test_set_percentage_zero_turns_off(self, setup):
        entity = await get_fan(setup, **{AT_TYPE: AtType.ON})
        await entity.async_set_percentage(0)

        setup.port_control_sets_mock.assert_called_once_with(entity.device_port, {AT_TYPE: AtType.OFF})

    @pytest.mark.parametrize("controller", [STANDARD, AI])
    @pytest.mark.parametrize("at_type,preset_mode", MODE_OPTIONS.items())
    async def test_set_preset_mode(self, setup, controller, at_type, preset_mode):
        entity = await get_fan(setup, controller, **{AT_TYPE: AtType.AUTO})
        await entity.async_set_preset_mode(preset_mode)

        setup.port_control_sets_mock.assert_called_once_with(entity.device_port, {AT_TYPE: at_type})

    async def test_turn_on_with_arguments(self, setup):
        entity = await get_fan(setup, AI, **{AT_TYPE: AtType.OFF})

        await entity.async_turn_on(percentage=50)
        setup.port_control_sets_mock.assert_called_with(
            entity.device_port, {AT_TYPE: AtType.ON, DeviceControlKey.ON_SELF_SPEED: 5}
        )
        await entity.async_turn_on(preset_mode="Auto")
        setup.port_control_sets_mock.assert_called_with(entity.device_port, {AT_TYPE: AtType.AUTO})

    @pytest.mark.parametrize("stored,expected", [(0, 1), (6, 6)])
    async def test_turn_on_defaults_to_on_mode(self, setup, stored, expected):
        entity = await get_fan(setup, AI, **{AT_TYPE: AtType.OFF, DeviceControlKey.ON_SELF_SPEED: stored})
        await entity.async_turn_on()

        setup.port_control_sets_mock.assert_called_once_with(
            entity.device_port, {AT_TYPE: AtType.ON, DeviceControlKey.ON_SELF_SPEED: expected}
        )

    @pytest.mark.parametrize(
        "before,resumed",
        [
            (AtType.AUTO, AtType.AUTO),
            (AtType.VPD, AtType.VPD),
            (AtType.ON, AtType.ON),
            (AtType.TIMER_TO_ON, AtType.ON),
            (AtType.TIMER_TO_OFF, AtType.ON),
        ],
    )
    @pytest.mark.parametrize("turned_off_elsewhere", [True, False])
    async def test_turn_on_resumes_previous_mode(self, setup, before, resumed, turned_off_elsewhere):
        entity = await get_fan(setup, AI, **{AT_TYPE: before})
        if turned_off_elsewhere:
            entity._handle_coordinator_update()
        else:
            await entity.async_turn_off()

        setup.service.data.device_controls[(str(AI_DEVICE_ID), 1)][AT_TYPE] = AtType.OFF
        entity._handle_coordinator_update()
        await entity.async_turn_on()

        assert setup.port_control_sets_mock.call_args.args[1][AT_TYPE] == resumed

    async def test_turn_on_leaves_running_automatic_mode_alone(self, setup):
        entity = await get_fan(setup, AI, speak=4, **{AT_TYPE: AtType.AUTO})
        await entity.async_turn_on()

        setup.port_control_sets_mock.assert_not_called()

    async def test_turn_on_overrides_idle_automatic_mode(self, setup):
        entity = await get_fan(setup, AI, speak=0, **{AT_TYPE: AtType.AUTO, DeviceControlKey.ON_SELF_SPEED: 3})
        await entity.async_turn_on()

        setup.port_control_sets_mock.assert_called_once_with(
            entity.device_port, {AT_TYPE: AtType.ON, DeviceControlKey.ON_SELF_SPEED: 3}
        )
