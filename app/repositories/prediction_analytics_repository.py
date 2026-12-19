"""Read stored predictions for analytics."""

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.payment import Payment
from app.db.models.prediction import Prediction

from app.schemas.analytics import AnalyticsRequest


class PredictionAnalyticsRepository:

    def __init__(self, session: AsyncSession):

        self.session = session

    async def collect(
        self,
        request: AnalyticsRequest,
    ) -> list[dict]:

        if self.session.in_transaction():

            raise RuntimeError(
                "Analytics requires a fresh database session."
            )

        statement = (
            select(
                Prediction.id,
                Prediction.diagnosis_status,
                Prediction.predicted_cause,
                Prediction.confidence,
                Prediction.confidence_level,
                Prediction.model_version,
                Prediction.calibration_version,
                Prediction.latency_ms,
                Prediction.explanation,
            )
            .select_from(Prediction)
            .join(
                Payment,
                Payment.id == Prediction.payment_id,
            )
            .where(
                Payment.currency == request.currency,

                Prediction.created_at
                >= request.date_range.start,

                Prediction.created_at
                < request.date_range.end,
            )
            .order_by(Prediction.id)
        )

        async with self.session.begin():

            await self.session.execute(
                text(
                    "SET TRANSACTION ISOLATION LEVEL "
                    "REPEATABLE READ, READ ONLY"
                )
            )

            result = await self.session.execute(
                statement
            )

            return [
                dict(row)
                for row in result.mappings()
            ]