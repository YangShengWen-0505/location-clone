"""Generate macrodroid-example.category (importable into MacroDroid).

The JSON shapes are copied from a category exported by MacroDroid itself
(see mock-gps-follow-live-nav). Only trigger/action classes that appear in that
export are used, so the file imports cleanly; the two location-specific pieces
phone A needs (a Regular Interval trigger and a Force Location Update action)
are added by hand on the phone, as the README explains.

    python tools/build_macrodroid.py          # write the file
    python tools/build_macrodroid.py --check  # fail if the file is out of date
"""

import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "macrodroid-example.category"
CATEGORY = "Location Clone(example)"
SERVER_URL = "http://100.x.x.x:5080"
API_KEY_PLACEHOLDER = "replace_with_API_ACCESS_KEY"

# (dialog label, API action). The label is what the user taps.
CONTROL_CHOICES = [
    ("開始", "start"),
    ("跟隨 A", "follow"),
    ("繞路", "detour"),
    ("原地停留", "hold"),
    ("回到 A", "rejoin"),
    ("瞬移到 A", "snap"),
    ("停止", "stop"),
]
SPEED_CHOICES = ["走路", "慢跑", "騎腳踏車", "騎機車", "開車"]
AFTER_CHOICES = ["回到A", "停在終點"]

_rng = random.Random(20261228)  # deterministic output so --check works


def guid() -> int:
    return -_rng.randrange(10**18, 9 * 10**18)


def base(class_type: str, **extra) -> dict:
    return {
        **extra,
        "disableLogging": False,
        "m_SIGUID": guid(),
        "m_classType": class_type,
        "m_comment": "",
        "m_constraintList": [],
        "m_isDisabled": False,
        "m_isOrCondition": False,
    }


def empty_dict() -> dict:
    return {"entries": [], "isArray": False, "variableType": 4, "type": "Dictionary"}


def variable(name: str, var_type: int, value: str = "", *, io: bool = False) -> dict:
    """var_type: 1 integer, 2 string, 4 dictionary."""
    return {
        "description": "",
        "dictionary": empty_dict(),
        "isActionBlockWorkingVar": not io,
        "isLocalVar": True,
        "isSecure": False,
        "m_booleanValue": False,
        "m_decimalValue": 0.0,
        "m_intValue": 0,
        "m_name": name,
        "m_stringValue": value,
        "m_type": var_type,
        "supportsInput": io,
        "supportsOutput": True,
    }


def http_params_variable() -> dict:
    entries = []
    for key in ("lat", "lng"):
        entries.append({
            "key": key,
            "parents": [key],
            "variable": {"decimalValue": 0.0, "variableType": 3, "type": "DecimalValue"},
            "variableType": 11,
            "parentKeys": [key],
            "type": "DictionaryEntry",
        })
    var = variable("http_params", 4)
    var["dictionary"] = {"entries": entries, "isArray": False, "variableType": 4, "type": "Dictionary"}
    return var


def set_variable(name: str, value: str = "", *, prompt_title: str = "", prompt_message: str = "") -> dict:
    action = base(
        "SetVariableAction",
        booleanDictionaryKeys={"keys": []},
        dictionaryKeys=[],
        dictionaryOrArrayType=-1,
        existingManualKeyType=0,
        m_booleanInvert=False,
        m_darkMode=-1,
        m_doubleRandomMax=0.0,
        m_doubleRandomMin=0.0,
        m_falseLabel="假 (False)",
        m_intExpression=False,
        m_intRandom=False,
        m_intRandomMax=0,
        m_intRandomMin=0,
        m_intValueDecrement=False,
        m_intValueIncrement=False,
        m_newBooleanValue=False,
        m_newDoubleValue=0.0,
        m_newIntValue=0,
        m_newStringValue=value,
        m_trueLabel="真 (True)",
        m_userPrompt=bool(prompt_title),
        m_userPromptEmptyAtStart=False,
        m_userPromptPassword=False,
        m_userPromptPasswordToggle=False,
        m_userPromptShowCancel=True,
        m_userPromptStopAfterCancel=True,
        m_variable=variable(name, 2),
    )
    if prompt_title:
        action["m_userPromptTitle"] = prompt_title
        action["m_userPromptMessage"] = prompt_message
    return action


def selection_dialog(message: str, options: list[str], save_to: str) -> dict:
    return base(
        "SelectionDialogAction",
        bgColor=-13619152,
        buttonStyle=1,
        continueMacroOnBackPress=False,
        customEntries=[
            {"color": -1118482, "guid": guid(), "isBold": False, "isItalic": False,
             "key": "", "text": text, "value": ""}
            for text in options
        ],
        defaultButtonIndex=0,
        defaultKey="",
        defaultTimeOutSecs=30,
        hasDefault=False,
        message=message,
        option=0,
        preventBackButtonClose=False,
        saveValueVariable={"variableName": save_to, "keys": {"keys": []}},
        showDictionaryKeys=False,
        textColor=-1118482,
    )


def if_equals(var_name: str, value: str) -> dict:
    other = variable("c1", 2)
    other.update({"isActionBlockWorkingVar": False, "supportsInput": True})
    subject = variable(var_name, 2)
    subject.update({"isActionBlockWorkingVar": False, "supportsInput": True})
    for item in (other, subject):
        item.pop("description", None)
    constraint = base(
        "MacroDroidVariableConstraint",
        checkCase=False,
        dictionaryKeys={"keys": []},
        dictionaryType=2,
        enableRegex=False,
        m_booleanValue=False,
        m_doubleValue=0.0,
        m_intCompareVariable=False,
        m_intGreaterThan=False,
        m_intLessThan=False,
        m_intNotEqual=False,
        m_intValue=0,
        m_otherValueToCompare=other,
        m_stringComparisonType=0,
        m_stringEqual=True,
        m_stringValue=value,
        m_variable=subject,
    )
    action = base("IfConditionAction", childrenCollapsed=False, dontLogIfConditionIsFalse=False)
    action["m_constraintList"] = [constraint]
    return action


def end_if() -> dict:
    return base("EndIfAction")


def http_post(url: str, body: str = "", *, timeout: int = 30, block: bool = True) -> dict:
    return base(
        "HttpRequestAction",
        requestConfig={
            "allFilesAccessPath": "",
            "allowAnyCertificate": False,
            "basicAuthEnabled": False,
            "basicAuthPassword": "",
            "basicAuthUsername": "",
            "blockNextAction": block,
            "clientCertEnabled": False,
            "clientCertKeyStoreDisplayName": "",
            "clientCertKeyStoreUri": "",
            "clientCertPassword": "",
            "contentBodyDynamicFileName": "",
            "contentBodyFileDisplayName": "",
            "contentBodyFileUri": "",
            "contentBodyFolderDisplayName": "",
            "contentBodyFolderUri": "",
            "contentBodySource": 0,
            "contentBodyText": body,
            "contentType": "text/plain" if body else "",
            "followRedirects": True,
            "headerParams": [{"paramName": "API-ACCESS-KEY", "paramValue": API_KEY_PLACEHOLDER}],
            "localFileUri": "",
            "maxTotalDurationSeconds": 3600,
            "prettifyJson": False,
            "proxyEnabled": False,
            "proxyHost": "",
            "proxyPort": 8080,
            "proxyType": 0,
            "queryParams": [],
            "requestTimeOutSeconds": timeout,
            "requestType": 1,
            "returnCodeVariableName": "HTTP_CODE",
            "saveResponseAllFilesAccessPath": "",
            "saveResponseFileName": "",
            "saveResponseFolderPathDisplayName": "",
            "saveResponseFolderPathUri": "",
            "saveResponseType": 0,
            "saveResponseUseAllFilesAccess": False,
            "saveReturnCodeToVariable": True,
            "saveReturnHeadersToVariable": False,
            "urlToOpen": url,
            "useAllFilesAccess": False,
            "useLocalFileUri": False,
            "useStaticContentBodyFile": True,
        },
    )


def macro(name: str, description: str, triggers: list, actions: list, local_vars: list) -> dict:
    return {
        "aiGenerated": 0,
        "breakpoints": [],
        "disabledTimestamp": 0,
        "exportedActionBlocks": [],
        "forceEvenIfNotEnabledTimestamp": 0,
        "isActionBlock": False,
        "isExtra": False,
        "isFavourite": False,
        "lastEditedTimestamp": 0,
        "localVariables": local_vars,
        "localVarsAlphabetical": True,
        "m_GUID": guid(),
        "m_actionList": actions,
        "m_category": CATEGORY,
        "m_completed": True,
        "m_constraintList": [],
        "m_description": description,
        "m_descriptionOpen": False,
        "m_enabled": False,
        "m_excludeLog": False,
        "m_headingColor": 0,
        "m_isOrCondition": False,
        "m_name": name,
        "m_triggerList": triggers,
    }


def report_source_macro() -> dict:
    body = "loc=[last_loc_latlong]\naccuracy=[last_loc_accuracy]"
    return macro(
        "Report A Location(example)",
        "PHONE A. Sends this phone's last known location to the PC every time it runs. "
        "Before enabling: replace the placeholder Empty trigger with a Regular Interval trigger "
        "(for example every 5 seconds), insert a Force Location Update action above the HTTP request, "
        "set g_server_url to the PC Tailscale URL and set the API-ACCESS-KEY header.",
        [base("EmptyTrigger")],
        [http_post("{lv=g_server_url}/api/source", body, timeout=10, block=False)],
        [variable("HTTP_CODE", 1), variable("g_server_url", 2, SERVER_URL)],
    )


def move_gps_macro() -> dict:
    trigger = base(
        "HttpServerTrigger",
        headerParams=[],
        identifier="gps",
        ipAddressWhiteList=[],
        queryParamsDictionaryKeys={"keys": []},
        queryParamsDictionaryName="http_params",
        responseCode="OK",
        responseText="OK",
        saveBodyToFile=False,
        saveBodyToFileDirectory="",
        saveBodyToFileFilename="",
        sendResponse=True,
        variableWhiteList=[],
        variableWhiteListEnabled=False,
    )
    teleport = base(
        "SendIntentAction",
        EXTRA_TYPE_AUTO=0,
        EXTRA_TYPE_BOOLEAN=2,
        EXTRA_TYPE_DOUBLE=6,
        EXTRA_TYPE_FLOAT=5,
        EXTRA_TYPE_INT=3,
        EXTRA_TYPE_LONG=4,
        EXTRA_TYPE_STRING=1,
        EXTRA_TYPE_STRING_ARRAY=7,
        m_action="theappninjas.gpsjoystick.TELEPORT",
        m_className="",
        m_data="",
        m_extra1Name="lat",
        m_extra1Type=5,
        m_extra1Value="{lv=lat}",
        m_extra2Name="lng",
        m_extra2Type=5,
        m_extra2Value="{lv=lng}",
        m_extra3Name="", m_extra3Type=0, m_extra3Value="",
        m_extra4Name="", m_extra4Type=0, m_extra4Value="",
        m_extra5Name="", m_extra5Type=0, m_extra5Value="",
        m_extra6Name="", m_extra6Type=0, m_extra6Value="",
        m_flags=0,
        m_mimeType="",
        m_packageName="com.theappninjas.fakegpsjoystick",
        m_target="Service",
        useCustomCategory=False,
    )
    return macro(
        "Move GPS(example)",
        "PHONE B. Receives /gps?lat=...&lng=... from the PC on the MacroDroid HTTP server (port 8080) and "
        "teleports GPS JoyStick there. Set CLONE_PHONE_TAILSCALE_IP on the PC to this phone's Tailscale IP.",
        [trigger],
        [set_variable("lat", "{lv=http_params[lat]}"), set_variable("lng", "{lv=http_params[lng]}"), teleport],
        [variable("lat", 2), variable("lng", 2), http_params_variable()],
    )


def controller_macro() -> dict:
    actions = [selection_dialog("Location Clone", [label for label, _ in CONTROL_CHOICES], "Choice")]
    for label, action in CONTROL_CHOICES:
        actions.append(if_equals("Choice", label))
        if action == "detour":
            actions += [
                set_variable(
                    "Dest", prompt_title="繞路目的地",
                    prompt_message="地名或 lat,lng；多個航點用 | 分隔",
                ),
                selection_dialog("繞路速度", SPEED_CHOICES, "Speed"),
                selection_dialog("繞完之後", AFTER_CHOICES, "After"),
                http_post(
                    "{lv=g_server_url}/api/control/detour",
                    "waypoints_text={lv=Dest}\nspeed={lv=Speed}\nafter={lv=After}",
                ),
            ]
        else:
            actions.append(http_post(f"{{lv=g_server_url}}/api/control/{action}"))
        actions.append(end_if())
    return macro(
        "Clone Controller(example)",
        "EITHER PHONE. Run it from a shortcut or widget to control phone B: start, follow, detour, hold, "
        "rejoin, snap or stop. Set g_server_url to the PC Tailscale URL and set the API-ACCESS-KEY header "
        "on every HTTP request.",
        [base("EmptyTrigger")],
        actions,
        [
            variable("HTTP_CODE", 1),
            variable("g_server_url", 2, SERVER_URL),
            variable("Choice", 2),
            variable("Dest", 2),
            variable("Speed", 2),
            variable("After", 2),
        ],
    )


def build() -> dict:
    return {
        "categoryColor": -11382190,
        "categoryExportVersion": 1,
        "categoryName": CATEGORY,
        "globalVariables": [],
        "macros": [report_source_macro(), move_gps_macro(), controller_macro()],
    }


def render() -> str:
    return json.dumps(build(), ensure_ascii=False, indent=2) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="verify the committed file is current")
    args = parser.parse_args()
    content = render()
    if args.check:
        current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.exists() else ""
        if current != content:
            print(f"{OUTPUT.name} is out of date; run python tools/build_macrodroid.py", file=sys.stderr)
            return 1
        print(f"{OUTPUT.name} is up to date")
        return 0
    OUTPUT.write_text(content, encoding="utf-8", newline="\n")
    print(f"Wrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
