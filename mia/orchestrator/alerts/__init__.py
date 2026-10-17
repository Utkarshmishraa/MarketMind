"""T-911: the one alert service (orchestrator/alerts/service.py). Producers report facts; the service alone creates,
refreshes, suppresses, expires and acknowledges alerts. Readers use ``read`` / GET /api/orchestrator/alerts."""
from orchestrator.alerts.model import Fact, alert_id, alert_key  # noqa: F401
