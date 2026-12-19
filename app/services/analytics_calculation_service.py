"""Reusable and protected analytics calculations."""

from decimal import Decimal, ROUND_HALF_UP, localcontext
from typing import Iterable

from app.core.analytics_policy import analytics_policy


class AnalyticsCalculationService:

    @staticmethod
    def validate_count(value: int) -> int:

        if type(value) is not int or value < 0:
            raise ValueError(
                "Count must be a non-negative integer."
            )

        return value

    @staticmethod
    def validate_amount(value: int) -> int:

        if type(value) is not int or value < 0:
            raise ValueError(
                "Amount must be a non-negative integer."
            )

        return value

    @staticmethod
    def validate_numeric(
        value: int | float | Decimal,
    ) -> Decimal:

        if type(value) not in (int, float, Decimal):
            raise ValueError("Invalid numeric value.")

        number = Decimal(str(value))

        if not number.is_finite():
            raise ValueError("Numeric value must be finite.")

        if number < 0:
            raise ValueError("Numeric value cannot be negative.")

        return number

    @staticmethod
    def round_decimal(
        value: Decimal,
        precision: int,
    ) -> Decimal:

        if type(precision) is not int or not 0 <= precision <= 6:
            raise ValueError("Invalid numeric precision.")

        if not value.is_finite():
            raise ValueError("Numeric value must be finite.")

        quantizer = Decimal("1").scaleb(-precision)

        with localcontext() as context:

            context.prec = max(
                50,
                len(value.as_tuple().digits) + precision + 5,
                value.adjusted() + precision + 5,
            )

            return value.quantize(
                quantizer,
                rounding=ROUND_HALF_UP,
            )

    def percentage(
        self,
        numerator: int,
        denominator: int,
    ) -> Decimal | None:

        numerator = self.validate_count(numerator)

        denominator = self.validate_count(denominator)

        if numerator > denominator:
            raise ValueError(
                "Numerator cannot exceed denominator."
            )

        if denominator == 0:
            return None

        with localcontext() as context:

            context.prec = max(
                50,
                len(str(denominator)) + 10,
            )

            result = (
                Decimal(numerator)
                / Decimal(denominator)
                * Decimal(100)
            )

        return self.round_decimal(
            result,
            analytics_policy.percentage_precision,
        )

    def average(
        self,
        values: Iterable[int | float | Decimal],
        *,
        precision: int = 2,
    ) -> Decimal | None:

        if type(precision) is not int or not 0 <= precision <= 6:
            raise ValueError("Invalid numeric precision.")

        validated_values = [
            self.validate_numeric(value)
            for value in values
        ]

        if not validated_values:
            return None

        with localcontext() as context:

            context.prec = max(
                50,
                max(
                    len(value.as_tuple().digits)
                    + abs(value.adjusted())
                    for value in validated_values
                ) + len(str(len(validated_values))) + 10,
            )

            result = (
                sum(validated_values, Decimal(0))
                / Decimal(len(validated_values))
            )

        return self.round_decimal(
            result,
            precision,
        )

    def average_confidence(
        self,
        values: Iterable[int | float | Decimal],
    ) -> Decimal | None:

        validated_values = [
            self.validate_numeric(value)
            for value in values
        ]

        if any(
            value > Decimal(1)
            for value in validated_values
        ):
            raise ValueError(
                "Prediction confidence must be between zero and one."
            )

        return self.average(
            validated_values,
            precision=4,
        )

    def sum_amounts(
        self,
        amounts: Iterable[int],
    ) -> int:

        return sum(
            self.validate_amount(amount)
            for amount in amounts
        )

    def paise_to_rupees(
        self,
        amount_paise: int,
    ) -> Decimal:

        amount_paise = self.validate_amount(amount_paise)

        with localcontext() as context:

            context.prec = max(
                50,
                len(str(amount_paise)) + 5,
            )

            return (
                Decimal(amount_paise)
                / Decimal(100)
            ).quantize(Decimal("0.01"))

    def payment_summary(
        self,
        *,
        total_payments: int,
        successful_payments: int,
        failed_payments: int,
    ) -> dict:

        total = self.validate_count(total_payments)

        successful = self.validate_count(successful_payments)

        failed = self.validate_count(failed_payments)

        if successful + failed > total:
            raise ValueError(
                "Payment categories exceed total payments."
            )

        return {
            "total_payments": total,
            "successful_payments": successful,
            "failed_payments": failed,
            "other_payments": total - successful - failed,
            "payment_success_rate": self.percentage(
                successful,
                total,
            ),
            "payment_failure_rate": self.percentage(
                failed,
                total,
            ),
        }

    def recovery_summary(
        self,
        *,
        verified_successful_recoveries: int,
        verified_failed_recoveries: int,
    ) -> dict:

        successful = self.validate_count(
            verified_successful_recoveries
        )

        failed = self.validate_count(
            verified_failed_recoveries
        )

        total = successful + failed

        return {
            "verified_successful_recoveries": successful,
            "verified_failed_recoveries": failed,
            "verified_terminal_outcomes": total,
            "recovery_success_rate": self.percentage(
                successful,
                total,
            ),
        }

    @staticmethod
    def is_verified_recovery(
        *,
        outcome_source: str,
        outcome_status: str,
        outcome_verified: bool,
        attribution_verified: bool,
        execution_authorized: bool,
        execution_performed: bool,
        simulation_only: bool,
    ) -> bool:

        flags = (
            outcome_verified,
            attribution_verified,
            execution_authorized,
            execution_performed,
            simulation_only,
        )

        if any(type(flag) is not bool for flag in flags):
            raise ValueError("Invalid recovery verification flags.")

        return (
            outcome_source == "DATABASE"
            and outcome_status in {"SUCCESS", "FAILED"}
            and outcome_verified
            and attribution_verified
            and execution_authorized
            and execution_performed
            and not simulation_only
        )

    def verified_recovered_amount(
        self,
        *,
        recovered_amount_paise: int,
        outcome_source: str,
        outcome_status: str,
        outcome_verified: bool,
        attribution_verified: bool,
        execution_authorized: bool,
        execution_performed: bool,
        simulation_only: bool,
    ) -> int:

        amount = self.validate_amount(
            recovered_amount_paise
        )

        eligible = self.is_verified_recovery(
            outcome_source=outcome_source,
            outcome_status=outcome_status,
            outcome_verified=outcome_verified,
            attribution_verified=attribution_verified,
            execution_authorized=execution_authorized,
            execution_performed=execution_performed,
            simulation_only=simulation_only,
        )

        if not eligible or outcome_status != "SUCCESS":
            return 0

        return amount

    def distribution(
        self,
        counts: dict[str, int],
    ) -> dict:

        validated_counts = {}

        for key, value in counts.items():

            if not isinstance(key, str) or not key.strip():
                raise ValueError("Invalid distribution category.")

            validated_counts[key] = self.validate_count(value)

        total = sum(validated_counts.values())

        items = [
            {
                "category": category,
                "count": count,
                "percentage": self.percentage(
                    count,
                    total,
                ),
            }
            for category, count in sorted(
                validated_counts.items(),
                key=lambda item: (-item[1], item[0]),
            )
        ]

        return {
            "total": total,
            "items": items,
        }


analytics_calculation_service = AnalyticsCalculationService()