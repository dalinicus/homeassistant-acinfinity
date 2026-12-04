import asyncio
import logging
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockFixture

from custom_components.ac_infinity.client import (
    ACInfinityClient,
    ACInfinityClientCannotConnect,
    ACInfinityClientRequestFailed,
)
from custom_components.ac_infinity.const import (
    AdvancedSettingsKey,
    ControllerPropertyKey,
    DeviceControlKey,
    DevicePropertyKey,
)
from custom_components.ac_infinity.core import (
    ACInfinityController,
    ACInfinityData,
    ACInfinityService,
)

from .data_models import (
    AI_CONTROLLER_PROPERTIES,
    AI_DEVICE_ID,
    CONTROLLER_PROPERTIES,
    DEVICE_CONTROLS,
    DEVICE_ID,
    DEVICE_NAME,
)

REJECTED_WRITE_BODY = {"msg": "unit-test", "code": 100001, "data": None}
APPLIED_MESSAGE = "cloud rejected the write (100001) but the controller applied it"


@pytest.fixture
def mock_client(mocker: MockFixture):
    """Create a mock ACInfinityClient for testing"""
    return mocker.create_autospec(ACInfinityClient, spec_set=True)


def _service_for_write(mock_client) -> ACInfinityService:
    """a service with its own small caches, so no test depends on another test's data"""
    service = ACInfinityService(mock_client, ACInfinityData())
    service.data.controller_properties = {
        str(DEVICE_ID): {ControllerPropertyKey.DEVICE_NAME: DEVICE_NAME},
        str(AI_DEVICE_ID): {ControllerPropertyKey.DEVICE_NAME: "Grow Tent AI"},
    }
    service.data.device_properties = {
        (str(DEVICE_ID), 1): {DevicePropertyKey.PORT: 1, DevicePropertyKey.NAME: "Grow Lights"},
        (str(AI_DEVICE_ID), 1): {DevicePropertyKey.PORT: 1, DevicePropertyKey.NAME: "Grow Fan"},
    }
    return service


def _read_back(top_level: dict | None = None, dev_setting: dict | None = None) -> dict:
    """a getdevModeSettingList answer: the stored state, with the given values set"""
    state = deepcopy(DEVICE_CONTROLS)
    state.update(top_level or {})
    state[DeviceControlKey.DEV_SETTING].update(dev_setting or {})
    return state


# (client write method, the write, the read-back that shows it applied, the read-back that does not)
WRITE_PATHS = {
    "port controls": (
        "update_device_controls",
        lambda svc: svc.update_device_controls(
            ACInfinityController(CONTROLLER_PROPERTIES).devices[0], {DeviceControlKey.ON_SPEED: 7}
        ),
        _read_back(top_level={DeviceControlKey.ON_SPEED: 7}),
        _read_back(top_level={DeviceControlKey.ON_SPEED: 5}),
    ),
    "port settings": (
        "update_device_settings",
        lambda svc: svc.update_device_settings(
            ACInfinityController(CONTROLLER_PROPERTIES).devices[0], {AdvancedSettingsKey.CALIBRATE_HUMIDITY: 2}
        ),
        _read_back(dev_setting={AdvancedSettingsKey.CALIBRATE_HUMIDITY: 2}),
        _read_back(dev_setting={AdvancedSettingsKey.CALIBRATE_HUMIDITY: 0}),
    ),
    "ai controls": (
        "update_ai_device_control_and_settings",
        lambda svc: svc.update_device_controls(
            ACInfinityController(AI_CONTROLLER_PROPERTIES).devices[0], {DeviceControlKey.ON_SPEED: 7}
        ),
        _read_back(top_level={DeviceControlKey.ON_SPEED: 7}),
        _read_back(top_level={DeviceControlKey.ON_SPEED: 5}),
    ),
}


def _warnings(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]


@pytest.mark.asyncio
class TestRejectedWrite:
    """A write the cloud answers with code 100001 although the controller applied it"""

    @pytest.fixture
    def sleep(self, mocker: MockFixture):
        return mocker.patch("asyncio.sleep", new_callable=AsyncMock)

    async def test_request_failed_exposes_the_response_code(self):
        assert ACInfinityClientRequestFailed(REJECTED_WRITE_BODY).code == 100001
        assert ACInfinityClientRequestFailed("unit-test").code is None
        assert ACInfinityClientRequestFailed().code is None

    @pytest.mark.parametrize("path", WRITE_PATHS)
    async def test_rejected_write_the_controller_applied_is_not_retried(
        self, mock_client, sleep, caplog, path
    ):
        """one write, one read-back, no retries, one warning, and no error"""
        write_method, write, applied, _ = WRITE_PATHS[path]
        caplog.set_level(logging.DEBUG, logger="custom_components.ac_infinity.core")
        mock_client.is_logged_in.return_value = True
        getattr(mock_client, write_method).side_effect = ACInfinityClientRequestFailed(REJECTED_WRITE_BODY)
        service = _service_for_write(mock_client)
        lock_held_during_read: list[bool] = []

        async def read_back(controller_id, device_port):
            lock_held_during_read.append(service._update_lock.locked())
            return deepcopy(applied)

        mock_client.get_device_mode_settings.side_effect = read_back

        await write(service)

        assert getattr(mock_client, write_method).call_count == 1
        assert mock_client.get_device_mode_settings.call_count == 1
        assert mock_client.get_device_mode_settings.call_args.args[1] == 1
        assert sleep.call_count == 0
        assert lock_held_during_read == [True], "the read-back runs while the write still holds the update lock"
        assert not service._update_lock.locked()
        warnings = _warnings(caplog)
        assert len(warnings) == 1
        assert APPLIED_MESSAGE in warnings[0]
        assert "Grow Tent" in warnings[0] and "port 1" in warnings[0]
        assert not [r for r in caplog.records if r.levelno >= logging.ERROR]

    async def test_applied_write_is_cached_like_an_accepted_one(self, mock_client, sleep):
        write_method, write, applied, _ = WRITE_PATHS["port controls"]
        mock_client.is_logged_in.return_value = True
        getattr(mock_client, write_method).side_effect = ACInfinityClientRequestFailed(REJECTED_WRITE_BODY)
        mock_client.get_device_mode_settings.return_value = deepcopy(applied)
        service = _service_for_write(mock_client)

        await write(service)

        assert service.data.device_controls[(str(DEVICE_ID), 1)][DeviceControlKey.ON_SPEED] == 7

    async def test_warning_names_the_device_and_the_setting(self, mock_client, sleep, caplog):
        write_method, write, applied, _ = WRITE_PATHS["port controls"]
        mock_client.is_logged_in.return_value = True
        getattr(mock_client, write_method).side_effect = ACInfinityClientRequestFailed(REJECTED_WRITE_BODY)
        mock_client.get_device_mode_settings.return_value = deepcopy(applied)

        await write(_service_for_write(mock_client))

        assert _warnings(caplog) == [
            f"AC Infinity Grow Tent / Grow Lights (port 1), setting {DeviceControlKey.ON_SPEED}=7: {APPLIED_MESSAGE}"
        ]

    @pytest.mark.parametrize("path", WRITE_PATHS)
    async def test_rejected_write_the_controller_did_not_apply_retries_as_before(
        self, mock_client, sleep, caplog, path
    ):
        """the read-back runs once; the write is then tried 5 times in all, and the last failure is raised"""
        write_method, write, _, not_applied = WRITE_PATHS[path]
        caplog.set_level(logging.DEBUG, logger="custom_components.ac_infinity.core")
        mock_client.is_logged_in.return_value = True
        getattr(mock_client, write_method).side_effect = ACInfinityClientRequestFailed(REJECTED_WRITE_BODY)
        mock_client.get_device_mode_settings.return_value = deepcopy(not_applied)

        with pytest.raises(ACInfinityClientRequestFailed):
            await write(_service_for_write(mock_client))

        assert getattr(mock_client, write_method).call_count == 5
        assert mock_client.get_device_mode_settings.call_count == 1
        assert sleep.call_count == 4
        assert not [w for w in _warnings(caplog) if APPLIED_MESSAGE in w]
        assert len([w for w in _warnings(caplog) if "Retry attempt" in w]) == 4

    async def test_a_read_back_that_fails_falls_back_to_the_retries(self, mock_client, sleep):
        write_method, write, _, _ = WRITE_PATHS["port controls"]
        mock_client.is_logged_in.return_value = True
        getattr(mock_client, write_method).side_effect = ACInfinityClientRequestFailed(REJECTED_WRITE_BODY)
        mock_client.get_device_mode_settings.side_effect = ACInfinityClientCannotConnect("unit-test")

        with pytest.raises(ACInfinityClientRequestFailed):
            await write(_service_for_write(mock_client))

        assert getattr(mock_client, write_method).call_count == 5
        assert mock_client.get_device_mode_settings.call_count == 1

    async def test_a_read_back_without_the_setting_falls_back_to_the_retries(self, mock_client, sleep):
        write_method, write, _, _ = WRITE_PATHS["port controls"]
        mock_client.is_logged_in.return_value = True
        getattr(mock_client, write_method).side_effect = ACInfinityClientRequestFailed(REJECTED_WRITE_BODY)
        state = deepcopy(DEVICE_CONTROLS)
        state.pop(DeviceControlKey.ON_SPEED, None)
        state[DeviceControlKey.DEV_SETTING].pop(DeviceControlKey.ON_SPEED, None)
        mock_client.get_device_mode_settings.return_value = state

        with pytest.raises(ACInfinityClientRequestFailed):
            await write(_service_for_write(mock_client))

        assert getattr(mock_client, write_method).call_count == 5

    @pytest.mark.parametrize(
        "exception",
        [
            ACInfinityClientRequestFailed({"msg": "unit-test", "code": 500, "data": None}),
            ACInfinityClientRequestFailed("unit-test"),
            ACInfinityClientCannotConnect("unit-test"),
            asyncio.TimeoutError(),
        ],
    )
    async def test_any_other_failure_is_not_read_back(self, mock_client, sleep, exception):
        """only code 100001 triggers the read-back; every other retryable failure behaves as before"""
        write_method, write, applied, _ = WRITE_PATHS["port controls"]
        mock_client.is_logged_in.return_value = True
        getattr(mock_client, write_method).side_effect = exception
        mock_client.get_device_mode_settings.return_value = deepcopy(applied)

        with pytest.raises(type(exception)):
            await write(_service_for_write(mock_client))

        assert getattr(mock_client, write_method).call_count == 5
        assert mock_client.get_device_mode_settings.call_count == 0

    @pytest.mark.parametrize("path", WRITE_PATHS)
    async def test_accepted_write_is_unchanged(self, mock_client, sleep, caplog, path):
        """a write the cloud accepts is one call: no read-back, no retry, no warning"""
        write_method, write, _, _ = WRITE_PATHS[path]
        mock_client.is_logged_in.return_value = True
        getattr(mock_client, write_method).return_value = None

        await write(_service_for_write(mock_client))

        assert getattr(mock_client, write_method).call_count == 1
        assert mock_client.get_device_mode_settings.call_count == 0
        assert sleep.call_count == 0
        assert _warnings(caplog) == []
