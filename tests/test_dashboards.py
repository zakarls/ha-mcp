"""Dashboard list/get/save against real LovelaceStorage objects (mock-backed Store)."""

import pytest
from homeassistant.components.lovelace import LOVELACE_DATA
from homeassistant.components.lovelace.dashboard import LovelaceStorage, LovelaceYAML
from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component

from .conftest import call_tool


@pytest.fixture
async def lovelace(hass: HomeAssistant, hass_storage: dict) -> None:
    assert await async_setup_component(hass, "lovelace", {})
    dashboards = hass.data[LOVELACE_DATA].dashboards
    dashboards["home-main"] = LovelaceStorage(
        hass, {"id": "home_main", "url_path": "home-main", "title": "Home", "mode": "storage"}
    )
    dashboards["yaml-dash"] = LovelaceYAML(
        hass, "yaml-dash", {"url_path": "yaml-dash", "title": "YAML", "filename": "x.yaml"}
    )
    await dashboards["home-main"].async_save({"views": [{"title": "First"}, {"title": "Second"}]})


async def test_list_dashboards(api_instance: llm.APIInstance, lovelace: None) -> None:
    result = await call_tool(api_instance, "list_dashboards")
    assert result.error is False
    by_path = {d["url_path"]: d for d in result.data["dashboards"]}
    assert by_path["lovelace"]["mode"] == "storage"
    assert by_path["home-main"]["editable"] is True
    assert by_path["home-main"]["title"] == "Home"
    assert by_path["yaml-dash"]["editable"] is False


async def test_get_dashboard_full_and_single_view(
    api_instance: llm.APIInstance, lovelace: None
) -> None:
    full = await call_tool(api_instance, "get_dashboard", url_path="home-main")
    assert full.error is False
    assert [v["title"] for v in full.data["config"]["views"]] == ["First", "Second"]

    one = await call_tool(api_instance, "get_dashboard", url_path="home-main", view=1)
    assert one.data["view"] == 1
    assert one.data["config"] == {"title": "Second"}

    out_of_range = await call_tool(api_instance, "get_dashboard", url_path="home-main", view=5)
    assert out_of_range.error is True


async def test_get_dashboard_unknown(api_instance: llm.APIInstance, lovelace: None) -> None:
    result = await call_tool(api_instance, "get_dashboard", url_path="nope")
    assert result.error is True
    assert "not found" in result.data["error"]


async def test_save_dashboard_roundtrip(
    hass: HomeAssistant, api_instance: llm.APIInstance, lovelace: None
) -> None:
    new = {"title": "Home", "views": [{"title": "Only"}]}
    dry = await call_tool(
        api_instance, "save_dashboard", url_path="home-main", config=new, dry_run=True
    )
    assert dry.error is False and dry.data["dry_run"] is True
    stored = await hass.data[LOVELACE_DATA].dashboards["home-main"].async_load(False)
    assert len(stored["views"]) == 2  # unchanged

    saved = await call_tool(api_instance, "save_dashboard", url_path="home-main", config=new)
    assert saved.error is False and saved.data["saved"] is True
    stored = await hass.data[LOVELACE_DATA].dashboards["home-main"].async_load(False)
    assert stored["views"] == [{"title": "Only"}]


async def test_save_dashboard_rejects_yaml_and_bad_shape(
    api_instance: llm.APIInstance, lovelace: None
) -> None:
    yaml_result = await call_tool(
        api_instance, "save_dashboard", url_path="yaml-dash", config={"views": []}
    )
    assert yaml_result.error is True
    assert "YAML" in yaml_result.data["error"]

    bad = await call_tool(api_instance, "save_dashboard", url_path="home-main", config={"x": 1})
    assert bad.error is True
    assert "views" in bad.data["error"]


async def test_default_dashboard_registered_twice_is_listed_once(
    hass: HomeAssistant, api_instance: llm.APIInstance, lovelace: None
) -> None:
    """HA 2025+ keeps the default Overview under both None and "lovelace"."""
    dashboards = hass.data[LOVELACE_DATA].dashboards
    dashboards["lovelace"] = dashboards[None]
    result = await call_tool(api_instance, "list_dashboards")
    paths = [d["url_path"] for d in result.data["dashboards"]]
    assert paths.count("lovelace") == 1
    assert paths[0] == "lovelace"
    got = await call_tool(api_instance, "get_dashboard", url_path="lovelace")
    assert got.error is False
    assert got.data["auto_generated"] is True and got.data["config"] is None
