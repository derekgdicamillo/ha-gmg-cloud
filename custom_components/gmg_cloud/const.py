"""Constants for the GMG Cloud integration."""

from datetime import timedelta

DOMAIN = "gmg_cloud"

# AWS Cognito Configuration (extracted from GMG Prime APK)
COGNITO_USER_POOL_ID = "us-east-1_i4HRNwzTt"
COGNITO_CLIENT_ID = "2me003sbd4ouslkekf2uco2cna"
COGNITO_REGION = "us-east-1"

# GMG API
API_BASE_URL = "https://prime-api.gmgserver.net/v1"

# Documented for future real-time work; unused (not verified against a live grill).
TCP_SERVER = "remote.gmgserver.net"
TCP_PORT = 8061

# Polling intervals (seconds)
SCAN_INTERVAL = 30  # default / fallback
SCAN_INTERVAL_ACTIVE = 12  # while cooking
SCAN_INTERVAL_IDLE = 60  # when grill is off
SCAN_INTERVAL_BURST = 5  # briefly after a command
SCAN_BURST_DURATION = 30

# Optimistic-write grace windows (seconds). The GMG cloud lags the grill: a
# power-on was seen to show grillState 0 for ~70 s before it flipped to 1, so
# HA must not trust a "0" straight after sending the command.
POWER_ON_HOLD_SECONDS = 180
POWER_OFF_HOLD_SECONDS = 90
TEMP_HOLD_SECONDS = 60

# Cloud command payloads that are not parameterised. All strings come from the
# GMG Prime app (GrillMessage._getMessageString, GrillProtocol enum).
# powerOff is the shutdown/cool-down request; "UN!" is the app's getFirmware.
CMD_POWER_OFF = b"UK004!"

# grillState / fireState labels (from the app and live payloads)
GRILL_STATES = {
    0: "off",
    1: "grilling",
    2: "fan_mode",
    3: "smoking",
}
FIRE_STATES = {
    0: "default",
    1: "off",
    2: "startup",
    3: "running",
    4: "cool_down",
    5: "fail",
    198: "cold_smoke",
    255: "cooldown",
}

# Climate "phase" attribute values
PHASE_OFF = "off"
PHASE_STARTING = "starting"
PHASE_HEATING = "heating"
PHASE_SMOKING = "smoking"
PHASE_SHUTTING_DOWN = "shutting_down"
PHASE_COOLING_DOWN = "cooling_down"
PHASE_FAULT = "fault"

# HTTP
API_TIMEOUT = 30

# Config keys
CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_PREFERRED_MODE = "preferred_mode"
CONF_CAPTURE_MODE = "capture_mode"

# Capture / discovery
CAPTURE_DIRNAME = "gmg_cloud_captures"
CAPTURE_MAX_BYTES = 5_000_000
CAPTURE_DIAG_TAIL_LINES = 100
GRILL_LIST_REFRESH_SECONDS = 300
TCP_PROBE_TIMEOUT = 3.0

# Known cloud JSON keys (anything else is treated as discovered/unmapped)
KNOWN_STATE_KEYS = frozenset(
    {
        "grillTemp",
        "setGrillTemp",
        "foodTemp",
        "foodTemp2",
        "setFoodTemp",
        "setFoodTemp2",
        "grillState",
        "grillMode",
        "fireState",
        "fireStateProgress",
        "warningCode",
        "firmwareVersion",
        "softwarePath",
        "lastUpdated",
        "curProfileId",
        "curProfileStepId",
        "numProfileSteps",
        "curProfilePaused",
        "profileRemainingTime",
        "profileEndMode",
        # Seen on newer grills / unconnected grills (2.2.2)
        "status",
        "message",
        "appCommands",
        "pk",
        "sk",
        # Seen on a live Peak/Prime in Server Mode (2.3.0)
        "alertFlags",
        "apiVersion",
        "encKey",
        "encPayload",
        "firmwareOptionFlags",
        "grillId",
        "grillIp",
        "grillType",
        "highFoodProbe1Adjust",
        "highFoodProbe2Adjust",
        "highGrillAdjust",
        "lowFoodProbe1Adjust",
        "lowFoodProbe2Adjust",
        "lowGrillAdjust",
        "objectId",
        "profileEnd",
        "profileId",
        "profileSteps",
    }
)
KNOWN_GRILL_INFO_KEYS = frozenset(
    {
        "grillId",
        "grillName",
        "connectionType",
        "bleName",
        # Seen in the grill list (2.2.2); none are used for entities
        "objectId",
        "localId",
        "lastUpdated",
        "encKey",
        "pk",
        "sk",
    }
)

# Cloud fields that must never appear in entities, attributes, diagnostics or logs
SECRET_CLOUD_KEYS = frozenset(
    {"encKey", "encPayload", "pk", "sk", "objectId", "grillIp"}
)

# Food probe readings at/above this (e.g. 613) or <= 0 mean "no probe plugged in"
PROBE_UNPLUGGED_MIN_F = 600

# Probe/grill calibration offsets shown as firmware-sensor attributes
CALIBRATION_KEYS = (
    "lowGrillAdjust",
    "highGrillAdjust",
    "lowFoodProbe1Adjust",
    "highFoodProbe1Adjust",
    "lowFoodProbe2Adjust",
    "highFoodProbe2Adjust",
)

# Status sensor value while the cloud says the grill has never connected
STATUS_WAITING_FOR_GRILL = "waiting_for_grill"
PENDING_STATUS = "pending"

# Command gate: reasons a command is refused instead of being queued in the cloud
BLOCK_REASON_PENDING = "pending"
BLOCK_REASON_OFFLINE = "offline"
# Warning codes are cloud enum values (0–5 from Prime warningItemBuilder).
# Some JB cloud firmwares also emit the local UDP low-pellets bit (0x80 / 128)
# instead of enum 2 — treat that as an alias, not a bitmask (no combined flags
# have been observed on cloud).
KNOWN_ENUM_VALUES = {
    "grillState": frozenset({0, 1, 2, 3}),
    "fireState": frozenset({0, 1, 2, 3, 4, 5, 198, 255}),
    "warningCode": frozenset({0, 1, 2, 3, 4, 5, 128}),
    # grillMode full table unknown; 3 is used for pizza heuristic
    "grillMode": frozenset({0, 1, 2, 3}),
}

# Grill modes
GRILL_MODE_OFF = "off"
GRILL_MODE_GRILL = "grill"
GRILL_MODE_SMOKE = "smoke"
GRILL_MODE_PIZZA = "pizza"

GRILL_MODES = (GRILL_MODE_GRILL, GRILL_MODE_SMOKE, GRILL_MODE_PIZZA)

# Temperature limits (Fahrenheit)
MIN_TEMP_F = 150
MAX_TEMP_F = 550
MIN_PROBE_TEMP_F = 100
MAX_PROBE_TEMP_F = 250
MIN_TEMP_C = 65
MAX_TEMP_C = 288

# Probe ETA
ETA_WINDOW = timedelta(minutes=15)
ETA_MIN_SAMPLES = 3
ETA_SMOOTH_ALPHA = 0.35  # EMA weight for new ETA estimates
ETA_RATE_FLOOR = 0.05  # °F/minute; below this treat as stalled

# Warning codes from GMG Prime app decompilation (warningItemBuilder)
WARNING_NONE = 0
WARNING_FAN_MODE = 1
WARNING_LOW_PELLETS = 2
WARNING_IGNITOR_DISCONNECT = 3
WARNING_AUGER_DISCONNECT = 4
WARNING_FAN_DISCONNECT = 5
# Local UDP low-pellets bit (0x80). Observed on cloud for JB (apiVersion 5 /
# firmware 1.2) with alertFlags "Low on pellets…"; same meaning as enum 2.
WARNING_LOW_PELLETS_BIT = 128

WARNING_CODES = {
    WARNING_NONE: "none",
    WARNING_FAN_MODE: "fan_mode",
    WARNING_LOW_PELLETS: "low_pellets",
    WARNING_IGNITOR_DISCONNECT: "ignitor_disconnect",
    WARNING_AUGER_DISCONNECT: "auger_disconnect",
    WARNING_FAN_DISCONNECT: "fan_disconnect",
    WARNING_LOW_PELLETS_BIT: "low_pellets",
}

# Codes that assert each warning binary sensor (canonical + firmware aliases)
WARNING_LOW_PELLETS_CODES = frozenset(
    {WARNING_LOW_PELLETS, WARNING_LOW_PELLETS_BIT}
)

# Home Assistant bus events
EVENT_PROBE_TARGET_REACHED = f"{DOMAIN}_probe_target_reached"
EVENT_LOW_PELLETS = f"{DOMAIN}_low_pellets"

# Manufacturer
MANUFACTURER = "Green Mountain Grills"

# Sentinel used by GMG for "no profile remaining / infinite"
PROFILE_REMAINING_NONE = 4294967295
