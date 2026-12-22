"""Settings shared across the integration."""

DOMAIN = "sunsynk_local"
MODEL = "8 kW single-phase hybrid"
# Changes are refused on anything larger than this.
MAX_RATED_WATTS = 8000
DEFAULT_INTERVAL = 30
# Extra reads between full reads. Off by default: the dongle also serves the cloud.
DEFAULT_LIVE_INTERVAL = "0"
