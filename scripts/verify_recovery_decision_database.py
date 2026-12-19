"""Verify recovery decision database integrity."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import asyncio
import json
import sys

from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    func,
    inspect,
    select,
    text,
)

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import configure_mappers

from app.db.base import Base

from app.db.models import (
    Payment,
    Prediction,
    RecoveryDecision,
)

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.services.recovery_decision_service import (
    recovery_decision_service,
)


DEFAULT_PAYMENT_ID = verification_payment_id()

TABLE_NAME = "recovery_decisions"

EXPECTED_COLUMNS = {
    "id",
    "payment_id",
    "prediction_id",
    "decision_source",
    "decision_status",
    "eligibility_status",
    "selected_action",
    "selection_method",
    "eligible_actions",
    "excluded_actions",
    "policy_version",
    "model_version",
    "predicted_cause",
    "diagnosis_status",
    "diagnosis_confidence",
    "payment_amount_paise",
    "outstanding_amount_paise",
    "currency",
    "context",
    "context_key",
    "sampled_probability",
    "posterior_mean",
    "action_scores",
    "minimum_delay_minutes",
    "explanation",
    "learning_allowed",
    "feedback_expected",
    "simulation_only",
    "recovery_blocked",
    "execution_authorized",
    "automatic_payment_retry_allowed",
    "manual_review_required",
    "deployment_status",
    "latency_ms",
    "created_at",
    "updated_at",
}

EXPECTED_INDEXES = {
    "ix_recovery_decisions_prediction_id",
    "ix_recovery_decisions_created_at",
    "ix_recovery_decisions_status_created_at",
    "ix_recovery_decisions_action_created_at",
}

EXPECTED_CHECKS = {
    "decision_source",
    "decision_status",
    "eligibility_status",
    "selected_action",
    "positive_payment_amount",
    "nonnegative_outstanding_amount",
    "currency_format",
    "diagnosis_confidence_range",
    "sampled_probability_range",
    "posterior_mean_range",
    "minimum_delay_nonnegative",
    "finite_latency",
    "eligible_actions_valid",
    "excluded_actions_valid",
    "action_scores_valid",
    "context_valid",
    "explanation_valid",
    "execution_safety",
    "decision_consistency",
}

SAFETY_FLAGS = {
    "simulation_only": True,
    "recovery_blocked": True,
    "execution_authorized": False,
    "automatic_payment_retry_allowed": False,
    "manual_review_required": True,
    "learning_allowed": False,
    "feedback_expected": False,
    "deployment_status": "NOT_APPROVED",
}


class VerificationReport:

    def __init__(self):

        self.passed = 0

        self.failed = 0

    def check(self, name, condition):

        if condition:

            self.passed += 1

            print(f"[PASSED] {name}")

        else:

            self.failed += 1

            print(f"[FAILED] {name}")

    def summary(self):

        total = self.passed + self.failed

        success = (
            total > 0
            and self.failed == 0
        )

        print("\n" + "=" * 70)

        print(
            "RECOVERY DECISION DATABASE "
            "VERIFICATION SUMMARY"
        )

        print("=" * 70)

        print("Total checks:", total)

        print("Passed:", self.passed)

        print("Failed:", self.failed)

        print("Final status:", (
            "PASSED"
            if success
            else "FAILED"
        ))

        return 0 if success else 1


def inspect_database(connection):

    inspector = inspect(connection)

    return {
        "tables": inspector.get_table_names(
            schema="public"
        ),

        "columns": inspector.get_columns(
            TABLE_NAME,
            schema="public",
        ),

        "primary_key": inspector.get_pk_constraint(
            TABLE_NAME,
            schema="public",
        ),

        "foreign_keys": inspector.get_foreign_keys(
            TABLE_NAME,
            schema="public",
        ),

        "unique_constraints": (
            inspector.get_unique_constraints(
                TABLE_NAME,
                schema="public",
            )
        ),

        "indexes": inspector.get_indexes(
            TABLE_NAME,
            schema="public",
        ),

        "checks": inspector.get_check_constraints(
            TABLE_NAME,
            schema="public",
        ),
    }


async def verify_structure(
    session,
    report,
):

    configure_mappers()

    report.check(
        "Recovery decision model registered",
        TABLE_NAME in Base.metadata.tables,
    )

    report.check(
        "Eight application models registered",
        len(Base.metadata.tables) == 8,
    )

    report.check(
        "Model contains expected columns",
        set(
            RecoveryDecision.__table__.columns.keys()
        ) == EXPECTED_COLUMNS,
    )

    connection = await session.connection()

    structure = await connection.run_sync(
        inspect_database
    )

    report.check(
        "Recovery decisions table exists",
        TABLE_NAME in structure["tables"],
    )

    columns = {
        column["name"]: column
        for column in structure["columns"]
    }

    report.check(
        "Database contains all 36 columns",
        set(columns) == EXPECTED_COLUMNS,
    )

    report.check(
        "Primary key is decision UUID",
        structure["primary_key"][
            "constrained_columns"
        ] == ["id"]
        and str(columns["id"]["type"]) == "UUID",
    )

    foreign_keys = {
        tuple(item["constrained_columns"]): item
        for item in structure["foreign_keys"]
    }

    payment_fk = foreign_keys.get(
        ("payment_id",),
        {},
    )

    prediction_fk = foreign_keys.get(
        ("prediction_id",),
        {},
    )

    report.check(
        "Payment foreign key valid",
        payment_fk.get("referred_table")
        == "payments"
        and payment_fk.get("referred_columns")
        == ["id"],
    )

    report.check(
        "Prediction foreign key valid",
        prediction_fk.get("referred_table")
        == "predictions"
        and prediction_fk.get("referred_columns")
        == ["id"],
    )

    report.check(
        "Payment deletion restricted",
        payment_fk.get("options", {}).get(
            "ondelete"
        ) == "RESTRICT",
    )

    report.check(
        "Prediction deletion restricted",
        prediction_fk.get("options", {}).get(
            "ondelete"
        ) == "RESTRICT",
    )

    report.check(
        "Payment foreign key required",
        columns["payment_id"]["nullable"] is False,
    )

    report.check(
        "Prediction foreign key optional",
        columns["prediction_id"]["nullable"] is True,
    )

    report.check(
        "One decision per payment enforced",
        any(
            item["column_names"] == ["payment_id"]
            for item in structure[
                "unique_constraints"
            ]
        ),
    )

    indexes = {
        item["name"]
        for item in structure["indexes"]
    }

    report.check(
        "All four decision indexes exist",
        EXPECTED_INDEXES.issubset(indexes),
    )

    checks = {
        item["name"]
        for item in structure["checks"]
    }

    expected_check_names = {
        f"ck_recovery_decisions_{name}"
        for name in EXPECTED_CHECKS
    }

    report.check(
        "All decision check constraints exist",
        expected_check_names.issubset(checks),
    )

    for name in (
        "eligible_actions",
        "excluded_actions",
        "context",
        "action_scores",
        "explanation",
    ):

        report.check(
            f"{name} uses JSONB",
            str(columns[name]["type"]) == "JSONB",
        )

    for name in (
        "created_at",
        "updated_at",
    ):

        report.check(
            f"{name} supports timezone",
            columns[name]["type"].timezone is True,
        )

    for name in (
        "payment_amount_paise",
        "outstanding_amount_paise",
    ):

        report.check(
            f"{name} uses BIGINT",
            str(columns[name]["type"]) == "BIGINT",
        )

    for name in SAFETY_FLAGS:

        report.check(
            f"{name} cannot be null",
            columns[name]["nullable"] is False,
        )

    rls_enabled = await session.scalar(
        text(
            """
            SELECT c.relrowsecurity
            FROM pg_class c
            JOIN pg_namespace n
                ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relname = :table_name
            """
        ),
        {"table_name": TABLE_NAME},
    )

    report.check(
        "Row level security enabled",
        rls_enabled is True,
    )

    for role in (
        "anon",
        "authenticated",
    ):

        has_access = await session.scalar(
            text(
                """
                SELECT
                    has_table_privilege(
                        :role,
                        'public.recovery_decisions',
                        'SELECT'
                    )
                    OR has_table_privilege(
                        :role,
                        'public.recovery_decisions',
                        'INSERT'
                    )
                    OR has_table_privilege(
                        :role,
                        'public.recovery_decisions',
                        'UPDATE'
                    )
                    OR has_table_privilege(
                        :role,
                        'public.recovery_decisions',
                        'DELETE'
                    )
                    OR has_table_privilege(
                        :role,
                        'public.recovery_decisions',
                        'TRUNCATE'
                    )
                    OR has_table_privilege(
                        :role,
                        'public.recovery_decisions',
                        'REFERENCES'
                    )
                    OR has_table_privilege(
                        :role,
                        'public.recovery_decisions',
                        'TRIGGER'
                    )
                """
            ),
            {"role": role},
        )

        report.check(
            f"{role} table access denied",
            has_access is False,
        )

    public_grants = await session.scalar(
        text(
            """
            SELECT COUNT(*)
            FROM pg_class c
            JOIN pg_namespace n
                ON n.oid = c.relnamespace
            CROSS JOIN LATERAL aclexplode(
                COALESCE(
                    c.relacl,
                    acldefault('r', c.relowner)
                )
            ) AS acl
            WHERE n.nspname = 'public'
              AND c.relname = :table_name
              AND acl.grantee = 0
            """
        ),
        {"table_name": TABLE_NAME},
    )

    report.check(
        "PUBLIC privileges revoked",
        public_grants == 0,
    )


async def expect_database_rejection(
    session,
    report,
    name,
    payload,
    expected_sqlstate,
):

    savepoint = await session.begin_nested()

    try:

        await session.execute(
            RecoveryDecision.__table__.insert().values(
                **payload
            )
        )

    except IntegrityError as error:

        sqlstate = getattr(
            error.orig,
            "sqlstate",
            None,
        )

        report.check(
            name,
            sqlstate == expected_sqlstate,
        )

        if sqlstate != expected_sqlstate:

            print(
                "Unexpected SQLSTATE:",
                sqlstate,
            )

    else:

        report.check(
            name,
            False,
        )

    finally:

        if savepoint.is_active:

            await savepoint.rollback()


async def verify_storage(
    session,
    report,
):

    payment = await session.scalar(
        select(Payment).where(
            Payment.razorpay_payment_id
            == DEFAULT_PAYMENT_ID
        )
    )

    if payment is None:

        raise RuntimeError(
            "Verification payment not found."
        )

    prediction = await session.scalar(
        select(Prediction).where(
            Prediction.payment_id
            == payment.id
        )
    )

    report.check(
        "Existing payment available",
        payment is not None,
    )

    report.check(
        "Existing prediction available",
        prediction is not None,
    )

    if prediction is None:

        raise RuntimeError(
            "Verification prediction not found."
        )

    report.check(
        "Prediction belongs to payment",
        prediction.payment_id == payment.id,
    )

    existing_decision = await session.scalar(
        select(RecoveryDecision.id).where(
            RecoveryDecision.payment_id
            == payment.id
        )
    )

    if existing_decision is not None:

        raise RuntimeError(
            "Verification payment already has a "
            "stored recovery decision. "
            "No existing record will be changed."
        )

    response = (
        await recovery_decision_service.decide_payment(
            session,
            payment_id=DEFAULT_PAYMENT_ID,
        )
    )

    report.check(
        "Existing service generates safe decision",
        response.selected_action == "STOP_RETRY"
        and response.decision_source == "DATABASE"
        and response.decision_status == "STOP_RETRY",
    )

    if response.selected_action != "STOP_RETRY":

        raise RuntimeError(
            "Expected terminal verification payment."
        )

    if response.prediction_id != str(prediction.id):

        raise RuntimeError(
            "Service prediction identity mismatch."
        )

    payload = response.model_dump(
        mode="json",
        exclude={
            "decision_id",
            "payment_id",
            "order_id",
            "prediction_id",
            "created_at",
        },
    )

    payload.update(
        {
            "id": response.decision_id,
            "payment_id": payment.id,
            "prediction_id": prediction.id,
            "created_at": response.created_at,
            "updated_at": datetime.now(
                timezone.utc
            ),
        }
    )

    report.check(
        "Service payload matches database columns",
        set(payload) == EXPECTED_COLUMNS,
    )

    await session.execute(
        RecoveryDecision.__table__.insert().values(
            **payload
        )
    )

    stored = await session.scalar(
        select(RecoveryDecision).where(
            RecoveryDecision.id == payload["id"]
        )
    )

    report.check(
        "Recovery decision insertion successful",
        stored is not None,
    )

    if stored is None:

        raise RuntimeError(
            "Inserted recovery decision not found."
        )

    report.check(
        "Stored payment relationship valid",
        stored.payment_id == payment.id,
    )

    report.check(
        "Stored prediction relationship valid",
        stored.prediction_id == prediction.id,
    )

    report.check(
        "Stored recovery action valid",
        stored.selected_action == "STOP_RETRY",
    )

    report.check(
        "Stored outstanding amount is zero",
        stored.outstanding_amount_paise == 0,
    )

    report.check(
        "Stored eligible actions valid",
        stored.eligible_actions == ["STOP_RETRY"],
    )

    report.check(
        "Stored action scores empty",
        stored.action_scores == [],
    )

    report.check(
        "Stored explanation matches service",
        stored.explanation == payload["explanation"],
    )

    report.check(
        "Stored context absent for terminal payment",
        stored.context is None
        and stored.context_key is None,
    )

    report.check(
        "Stored probabilities absent",
        stored.sampled_probability is None
        and stored.posterior_mean is None,
    )

    report.check(
        "Stored explanation JSON serializable",
        bool(
            json.dumps(
                stored.explanation,
                allow_nan=False,
            )
        ),
    )

    for name, expected in SAFETY_FLAGS.items():

        report.check(
            f"Stored {name} preserved",
            getattr(stored, name) == expected,
        )

    await expect_database_rejection(
        session,
        report,
        "Duplicate payment decision rejected",
        {
            **payload,
            "id": uuid4(),
        },
        "23505",
    )

    await session.execute(
        RecoveryDecision.__table__.delete().where(
            RecoveryDecision.id == payload["id"]
        )
    )

    invalid_cases = [
        (
            "Simulation source rejected",
            {"decision_source": "CONTROLLED_SIMULATION"},
        ),
        (
            "Unknown action rejected",
            {"selected_action": "UNKNOWN_ACTION"},
        ),
        (
            "Invalid decision status rejected",
            {"decision_status": "UNKNOWN_STATUS"},
        ),
        (
            "Invalid eligibility rejected",
            {"eligibility_status": "UNKNOWN_STATUS"},
        ),
        (
            "Zero payment amount rejected",
            {"payment_amount_paise": 0},
        ),
        (
            "Negative outstanding amount rejected",
            {"outstanding_amount_paise": -1},
        ),
        (
            "Invalid currency rejected",
            {"currency": "inr"},
        ),
        (
            "Excessive diagnosis confidence rejected",
            {"diagnosis_confidence": 1.1},
        ),
        (
            "Negative diagnosis confidence rejected",
            {"diagnosis_confidence": -0.1},
        ),
        (
            "Invalid sampled probability rejected",
            {"sampled_probability": 1.1},
        ),
        (
            "Invalid posterior mean rejected",
            {"posterior_mean": -0.1},
        ),
        (
            "Negative delay rejected",
            {"minimum_delay_minutes": -1},
        ),
        (
            "Negative latency rejected",
            {"latency_ms": -1.0},
        ),
        (
            "Infinite latency rejected",
            {"latency_ms": float("inf")},
        ),
        (
            "NaN latency rejected",
            {"latency_ms": float("nan")},
        ),
        (
            "Invalid eligible action structure rejected",
            {"eligible_actions": {}},
        ),
        (
            "Invalid excluded action structure rejected",
            {"excluded_actions": []},
        ),
        (
            "Invalid score structure rejected",
            {"action_scores": {}},
        ),
        (
            "Invalid explanation rejected",
            {"explanation": []},
        ),
        (
            "Inconsistent terminal action rejected",
            {
                "selected_action": "MANUAL_REVIEW",
                "eligible_actions": ["MANUAL_REVIEW"],
            },
        ),
        (
            "Terminal decision with context rejected",
            {"context": {"failure_cause": "AUTH_TIMEOUT"}},
        ),
        (
            "Incomplete recommendation rejected",
            {
                "decision_status": "RECOVERY_RECOMMENDED",
                "eligibility_status": "ELIGIBLE",
                "selected_action": "NOTIFY_CUSTOMER",
                "eligible_actions": ["NOTIFY_CUSTOMER"],
            },
        ),
    ]

    for name, changes in invalid_cases:

        invalid_payload = deepcopy(payload)

        invalid_payload.update(changes)

        invalid_payload["id"] = uuid4()

        await expect_database_rejection(
            session,
            report,
            name,
            invalid_payload,
            "23514",
        )

    for name, expected in SAFETY_FLAGS.items():

        invalid_value = (
            not expected
            if isinstance(expected, bool)
            else "APPROVED"
        )

        invalid_payload = {
            **payload,
            "id": uuid4(),
            name: invalid_value,
        }

        await expect_database_rejection(
            session,
            report,
            f"Unsafe {name} rejected",
            invalid_payload,
            "23514",
        )

    await expect_database_rejection(
        session,
        report,
        "Unknown payment foreign key rejected",
        {
            **payload,
            "id": uuid4(),
            "payment_id": uuid4(),
        },
        "23503",
    )

    await expect_database_rejection(
        session,
        report,
        "Unknown prediction foreign key rejected",
        {
            **payload,
            "id": uuid4(),
            "prediction_id": uuid4(),
        },
        "23503",
    )

    print("\nVERIFIED RECOVERY DECISION")

    print(
        response.model_dump_json(
            indent=4
        )
    )


async def run_verification(report):

    before_count = None

    try:

        async with AsyncSessionLocal() as session:

            try:

                before_count = await session.scalar(
                    select(func.count()).select_from(
                        RecoveryDecision
                    )
                )

                print(
                    "Initial recovery decision count:",
                    before_count,
                )

                await verify_structure(
                    session,
                    report,
                )

                await verify_storage(
                    session,
                    report,
                )

            finally:

                await session.rollback()

                report.check(
                    "Verification transaction rolled back",
                    not session.in_transaction(),
                )

        async with AsyncSessionLocal() as session:

            after_count = await session.scalar(
                select(func.count()).select_from(
                    RecoveryDecision
                )
            )

            print(
                "Final recovery decision count:",
                after_count,
            )

            report.check(
                "No verification records persisted",
                before_count == after_count,
            )

            await session.rollback()

    finally:

        await close_database_connection()


def main():

    report = VerificationReport()

    try:

        asyncio.run(
            run_verification(report)
        )

    except Exception as error:

        print(
            f"\nVerification error: "
            f"{type(error).__name__}: {error}"
        )

        report.check(
            "Verification execution",
            False,
        )

    return report.summary()


if __name__ == "__main__":

    sys.exit(main())