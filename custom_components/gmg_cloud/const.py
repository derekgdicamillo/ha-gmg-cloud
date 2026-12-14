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

# HTTP
API_TIMEOUT = 30

# Config keys
CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_PREFERRED_MODE = "preferred_mode"

# Grill modes
GRILL_MODE_OFF = "off"
GRILL_MODE_GRILL = "grill"
GRILL_MODE_SMOKE = "smoke"
GRILL_MODE_PIZZA = "pizza"

GRILL_MODES = (GRILL_MODE_GRILL, GRILL_MODE_SMOKE, GRILL_MODE_PIZZA)

# Temperature limits (Fahrenheit)
MIN_TEMP_F = 150
MAX_TEMP_F = 550
MIN_TEMP_C = 65
MAX_TEMP_C = 288

# Probe ETA regression window
ETA_WINDOW = timedelta(minutes=15)
ETA_MIN_SAMPLES = 3

# Manufacturer
MANUFACTURER = "Green Mountain Grills"
