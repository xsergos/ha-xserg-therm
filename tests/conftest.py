import importlib.util
import logging
import sys
from pathlib import Path

import pytest

_CORE_DIR = Path(__file__).parents[1] / "custom_components" / "xserg_therm" / "core"

_DEPRECATION_MARKERS = (
    "deprecat",
    "will stop working",
    "detected that custom integration",
)


def _load_core() -> None:
    spec = importlib.util.spec_from_file_location(
        "xserg_therm_core",
        _CORE_DIR / "__init__.py",
        submodule_search_locations=[str(_CORE_DIR)],
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)


_load_core()


@pytest.fixture(autouse=True)
def no_deprecation_logs(caplog: pytest.LogCaptureFixture):
    yield
    records = [
        *caplog.get_records("setup"),
        *caplog.get_records("call"),
        *caplog.records,
    ]
    offending = [
        f"{r.name}: {r.getMessage()}"
        for r in records
        if r.levelno >= logging.WARNING
        and any(m in r.getMessage().lower() for m in _DEPRECATION_MARKERS)
    ]
    if offending:
        pytest.fail("Deprecation reported in log:\n" + "\n".join(offending))


_HA_PLUGIN_ACTIVE = "pytest_homeassistant.plugins" in sys.modules

collect_ignore = (
    []
    if _HA_PLUGIN_ACTIVE
    else [
        path.name
        for path in Path(__file__).parent.glob("test_*.py")
        if path.name != "test_core.py"
    ]
)


if _HA_PLUGIN_ACTIVE:

    @pytest.fixture(autouse=True)
    def auto_control_on(request: pytest.FixtureRequest) -> None:
        if "fresh_install" in request.keywords:
            return
        storage = request.getfixturevalue("hass_storage")
        key = "xserg_therm.xserg_entry"
        storage.setdefault(
            key,
            {
                "version": 1,
                "minor_version": 1,
                "key": key,
                "data": {"settings": {"auto": True}},
            },
        )
