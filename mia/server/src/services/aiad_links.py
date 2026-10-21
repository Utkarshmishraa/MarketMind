"""Where MIA sends people for AI features (AIAD web). 127.0.0.1: Windows browsers may try IPv6 for localhost."""
import os

AIAD_WEB = os.getenv("AIAD_WEB_URL", "http://127.0.0.1:3100").rstrip("/")
