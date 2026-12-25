"""State, history and logbook reads."""

from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, entity_registry as er, llm
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.recorder.common import async_wait_recording_done

from .conftest import call_tool


async def test_get_states_filters_and_pages(
    hass: HomeAssistant, api_instance: llm.APIInstance
) -> None:
    for i in range(60):
        hass.states.async_set(f"sensor.s{i:02d}", "unavailable" if i % 2 else str(i))
    hass.states.async_set("light.porch", "on", {"brightness": 200})

    page = await call_tool(api_instance, "get_states", domain="sensor")
    assert page.error is False
    assert page.data["total"] == 60
    assert len(page.data["states"]) == 50
    assert page.data["next_offset"] == 50
    assert page.data["states"][0]["entity_id"] == "sensor.s00"

    rest = await call_tool(api_instance, "get_states", domain="sensor", offset=50)
    assert len(rest.data["states"]) == 10 and "next_offset" not in rest.data

    offline = await call_tool(api_instance, "get_states", domain="sensor", state="unavailable")
    assert offline.data["total"] == 30

    specific = await call_tool(
        api_instance,
        "get_states",
        entity_ids=["light.porch", "light.nope"],
        include_attributes=True,
    )
    assert specific.data["states"][0]["attributes"]["brightness"] == 200
    assert specific.data["missing"] == ["light.nope"]


async def test_get_states_by_area(hass: HomeAssistant, api_instance: llm.APIInstance) -> None:
    area = ar.async_get(hass).async_create("Den")
    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(hass)
    reg = er.async_get(hass)
    reg.async_get_or_create(
        "light", "test", "lamp1", suggested_object_id="den_lamp", config_entry=entry
    )
    reg.async_update_entity("light.den_lamp", area_id=area.id)
    hass.states.async_set("light.den_lamp", "off")
    hass.states.async_set("light.elsewhere", "off")

    result = await call_tool(api_instance, "get_states", area_id=area.id)
    assert [s["entity_id"] for s in result.data["states"]] == ["light.den_lamp"]

    unknown = await call_tool(api_instance, "get_states", area_id="nope")
    assert unknown.error is True


async def test_get_history_without_recorder_is_a_clean_error(
    api_instance: llm.APIInstance,
) -> None:
    result = await call_tool(api_instance, "get_history", entity_ids=["light.porch"])
    assert result.error is True
    assert "recorder" in result.data["error"]


async def test_get_history_returns_every_state_change(
    recorder_mock, hass: HomeAssistant, api_instance: llm.APIInstance
) -> None:
    hass.states.async_set("lock.front_door", "locked")
    hass.states.async_set("lock.front_door", "unlocked")
    hass.states.async_set("lock.front_door", "locked")
    await async_wait_recording_done(hass)

    start = (dt_util.utcnow() - timedelta(minutes=5)).isoformat()
    result = await call_tool(
        api_instance, "get_history", entity_ids="lock.front_door", start_time=start
    )
    assert result.error is False, result.data
    states = [row["state"] for row in result.data["rows"]]
    assert states == ["locked", "unlocked", "locked"]
    assert all(row["entity_id"] == "lock.front_door" for row in result.data["rows"])

    bad = await call_tool(
        api_instance, "get_history", entity_ids=["lock.front_door"], start_time="yesterday-ish"
    )
    assert bad.error is True

    too_many = await call_tool(
        api_instance, "get_history", entity_ids=[f"sensor.s{i}" for i in range(11)]
    )
    assert too_many.error is True and "Invalid arguments" in too_many.data["error"]


@pytest.fixture
async def logbook(recorder_mock, hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, "logbook", {})
    await hass.async_block_till_done()


async def test_get_logbook(
    logbook: None, hass: HomeAssistant, api_instance: llm.APIInstance
) -> None:
    hass.states.async_set("switch.porch_light", "off")
    hass.states.async_set("switch.porch_light", "on")
    hass.states.async_set("switch.garage_light", "off")
    hass.states.async_set("switch.garage_light", "on")  # first state of a new entity is not logged
    await async_wait_recording_done(hass)

    start = (dt_util.utcnow() - timedelta(minutes=5)).isoformat()
    result = await call_tool(
        api_instance, "get_logbook", start_time=start, entity_ids=["switch.porch_light"]
    )
    assert result.error is False, result.data
    entries = result.data["entries"]
    assert entries and all(e["entity_id"] == "switch.porch_light" for e in entries)
    assert entries[-1]["state"] == "on"
    assert entries[-1]["when"].endswith("+00:00")

    everything = await call_tool(api_instance, "get_logbook", start_time=start)
    assert {e["entity_id"] for e in everything.data["entries"]} >= {
        "switch.porch_light",
        "switch.garage_light",
    }
