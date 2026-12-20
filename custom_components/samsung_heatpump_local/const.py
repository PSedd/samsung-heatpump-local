"""Constants for Samsung Heat Pump Local."""

DOMAIN = "samsung_heatpump_local"
CONF_CERT = "certificate_pem"
CONF_KEY = "private_key_pem"
DEFAULT_PORT = 49155
POLL_SECONDS = 30
# Keep showing the last known state through short outages. Units drop their session now and then.
GRACE_SECONDS = 150
SETTLE_SECONDS = 5
