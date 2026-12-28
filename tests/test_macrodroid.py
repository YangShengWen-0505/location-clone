import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build_macrodroid  # noqa: E402

from location_clone.engine import AFTER_ALIASES, PRESET_ALIASES  # noqa: E402


def load():
    return json.loads((ROOT / "macrodroid-example.category").read_text(encoding="utf-8"))


def test_committed_category_is_current():
    assert (ROOT / "macrodroid-example.category").read_text(encoding="utf-8") == build_macrodroid.render()


def test_macros_are_disabled_and_use_known_classes():
    known = {
        "EmptyTrigger", "HttpServerTrigger", "HttpRequestAction", "SetVariableAction", "SendIntentAction",
        "SelectionDialogAction", "IfConditionAction", "EndIfAction", "MacroDroidVariableConstraint",
    }
    data = load()
    for macro in data["macros"]:
        assert macro["m_enabled"] is False
        text = json.dumps(macro)
        for class_type in re.findall(r'"m_classType": "(\w+)"', text):
            assert class_type in known


def test_if_blocks_are_balanced():
    for macro in load()["macros"]:
        depth = 0
        for action in macro["m_actionList"]:
            if action["m_classType"] == "IfConditionAction":
                depth += 1
            elif action["m_classType"] == "EndIfAction":
                depth -= 1
            assert depth >= 0
        assert depth == 0


def test_dialog_labels_match_server_aliases():
    assert set(build_macrodroid.SPEED_CHOICES) <= set(PRESET_ALIASES)
    assert set(build_macrodroid.AFTER_CHOICES) <= set(AFTER_ALIASES)


def test_every_request_carries_the_api_key_header():
    for macro in load()["macros"]:
        for action in macro["m_actionList"]:
            if action["m_classType"] == "HttpRequestAction":
                headers = action["requestConfig"]["headerParams"]
                assert headers == [{"paramName": "API-ACCESS-KEY", "paramValue": "replace_with_API_ACCESS_KEY"}]
                assert action["requestConfig"]["urlToOpen"].startswith("{lv=g_server_url}/api/")
