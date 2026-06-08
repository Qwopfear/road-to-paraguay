from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import structlog

from app.application.dto.funding_dto import FundingOpportunityDTO
from app.application.interfaces.funding_provider import FundingProvider
from app.application.services.alert_engine import AlertEngine
from app.domain.entities.alert import Alert
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.repositories.historical_repository import HistoricalFundingRepository
from app.domain.repositories.opportunity_repository import OpportunityRepository
from app.domain.services.opportunity_service import OpportunityService

logger = structlog.get_logger(__name__)


class ScanFundingUseCase:
    """Orchestrates a complete funding scan cycle.

    1. Fetch current opportunities from the provider
    2. Persist raw rates to the historical repository (feeds future reliability scoring)
    3. Upsert into the opportunity repository (tracking consecutive counts)
    4. Run all alert strategies on active opportunities
    5. Detect and alert on disappeared opportunities
    6. Return all generated alerts
    """

    def __init__(
        self,
        provider: FundingProvider,
        repository: OpportunityRepository,
        opportunity_service: OpportunityService,
        alert_engine: AlertEngine,
        historical_repository: HistoricalFundingRepository | None = None,
    ) -> None:
        self._provider = provider
        self._repository = repository
        self._service = opportunity_service
        self._engine = alert_engine
        self._historical = historical_repository

    async def execute(self) -> list[Alert]:
        now = datetime.utcnow()
        log = logger.bind(scan_at=now.isoformat())

        dtos = await self._provider.fetch_opportunities()
        log.info("funding_data_fetched", count=len(dtos))

        if self._historical is not None and dtos:
            now_utc = now.replace(tzinfo=timezone.utc)
            snapshot: list[tuple[str, str, datetime, Decimal]] = []
            for dto in dtos:
                snapshot.append((dto.symbol, dto.long_exchange, now_utc, dto.long_rate))
                snapshot.append((dto.symbol, dto.short_exchange, now_utc, dto.short_rate))
            await self._historical.save_snapshot(snapshot)

        active_opportunities = [self._dto_to_entity(dto, now) for dto in dtos]

        upserted: list[FundingOpportunity] = []
        for opp in active_opportunities:
            upserted_opp = await self._service.upsert(opp)
            upserted.append(upserted_opp)

        current_ids = {o.opportunity_id for o in upserted}

        active_alerts = await self._engine.evaluate_many(upserted, self._repository)

        disappeared = await self._service.remove_stale(current_ids)
        disappear_alerts = await self._engine.evaluate_many(disappeared, self._repository)

        all_alerts = active_alerts + disappear_alerts

        log.info(
            "funding_scan_completed",
            opportunities_found=len(upserted),
            disappeared=len(disappeared),
            alerts_generated=len(all_alerts),
        )

        return all_alerts

    @staticmethod
    def _dto_to_entity(dto: FundingOpportunityDTO, now: datetime) -> FundingOpportunity:
        return FundingOpportunity(
            symbol=dto.symbol,
            long_exchange=dto.long_exchange,
            short_exchange=dto.short_exchange,
            long_rate=dto.long_rate,
            short_rate=dto.short_rate,
            spread_bps=dto.spread_bps,
            apy=dto.apy,
            oi_rank=dto.oi_rank,
            open_interest=dto.open_interest,
            volume_24h=dto.volume_24h,
            detected_at=now,
            last_seen_at=now,
        )
