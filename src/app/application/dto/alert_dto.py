from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.domain.entities.alert import AlertSeverity, AlertType


class AlertDTO(BaseModel):
    """DTO for transferring alert data across boundaries (e.g., to API responses)."""

    model_config = {"frozen": True}

    id: str
    alert_type: AlertType
    severity: AlertSeverity
    opportunity_id: str
    symbol: str
    long_exchange: str
    short_exchange: str
    spread_bps: float
    apy: float
    message: str
    strategy_name: str
    triggered_at: datetime
    metadata: dict[str, str | int | float | bool]
