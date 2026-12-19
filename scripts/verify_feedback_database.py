"""Verify recovery outcome and feedback database protection."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import asyncio
import sys

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    UniqueConstraint,
    func,
    inspect,
    select,
    text,
)

from sqlalchemy.exc import IntegrityError

from app.db.models import (
    RecoveryOutcome,
    RecoveryFeedback,
)

from app.db.models.recovery_execution import (
    RecoveryExecution,
)

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
    engine,
)


class Verification:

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

        success = total > 0 and self.failed == 0

        print("\n" + "=" * 70)

        print(
            "FEEDBACK DATABASE VERIFICATION SUMMARY"
        )

        print("=" * 70)

        print("Total checks:", total)
        print("Passed:", self.passed)
        print("Failed:", self.failed)
        print("Skipped: 0")

        print(
            "Final status:",
            "PASSED" if success else "FAILED",
        )

        return 0 if success else 1


MODELS = (
    RecoveryOutcome,
    RecoveryFeedback,
)


def verify_metadata(report):

    print("\nMODEL METADATA VERIFICATION")

    for model in MODELS:

        table = model.__table__

        report.check(
            f"{table.name}: primary key",
            list(table.primary_key.columns.keys())
            == ["id"],
        )

        report.check(
            f"{table.name}: UUID primary key",
            table.c.id.type.as_uuid is True,
        )

        report.check(
            f"{table.name}: timestamps available",
            {
                "created_at",
                "updated_at",
            }.issubset(table.columns.keys()),
        )

        report.check(
            f"{table.name}: safety constraint",
            any(
                isinstance(item, CheckConstraint)
                and item.name.endswith("_safety")
                for item in table.constraints
            ),
        )

        report.check(
            f"{table.name}: two explicit indexes",
            len(table.indexes) == 2,
        )

        expected_unique = (
            3 if model is RecoveryOutcome else 1
        )

        expected_foreign_keys = (
            3 if model is RecoveryOutcome else 1
        )

        report.check(
            f"{table.name}: unique constraints",
            sum(
                isinstance(item, UniqueConstraint)
                for item in table.constraints
            ) == expected_unique,
        )

        report.check(
            f"{table.name}: foreign keys",
            sum(
                isinstance(item, ForeignKeyConstraint)
                for item in table.constraints
            ) == expected_foreign_keys,
        )


def inspect_database(connection):

    inspector = inspect(connection)

    result = {}

    for model in MODELS:

        name = model.__tablename__

        exists = inspector.has_table(
            name,
            schema="public",
        )

        result[name] = {
            "exists": exists,
        }

        if not exists:

            continue

        result[name].update(
            {
                "columns": inspector.get_columns(
                    name,
                    schema="public",
                ),

                "primary_key":
                    inspector.get_pk_constraint(
                        name,
                        schema="public",
                    ),

                "foreign_keys":
                    inspector.get_foreign_keys(
                        name,
                        schema="public",
                    ),

                "unique_constraints":
                    inspector.get_unique_constraints(
                        name,
                        schema="public",
                    ),

                "check_constraints":
                    inspector.get_check_constraints(
                        name,
                        schema="public",
                    ),

                "indexes": inspector.get_indexes(
                    name,
                    schema="public",
                ),
            }
        )

    return result


async def verify_schema(report):

    print("\nPOSTGRESQL SCHEMA VERIFICATION")

    async with engine.connect() as connection:

        database = await connection.run_sync(
            inspect_database
        )

        for model in MODELS:

            table = model.__table__

            actual = database[table.name]

            report.check(
                f"{table.name}: table exists",
                actual["exists"],
            )

            if not actual["exists"]:

                raise RuntimeError(
                    f"Missing table: {table.name}"
                )

            report.check(
                f"{table.name}: exact column names",
                {
                    column["name"]
                    for column in actual["columns"]
                } == set(table.columns.keys()),
            )

            report.check(
                f"{table.name}: database primary key",
                actual["primary_key"][
                    "constrained_columns"
                ] == ["id"],
            )

            expected_checks = {
                item.name
                for item in table.constraints
                if isinstance(item, CheckConstraint)
            }

            actual_checks = {
                item["name"]
                for item in actual["check_constraints"]
            }

            report.check(
                f"{table.name}: all check constraints",
                actual_checks == expected_checks,
            )

            expected_unique = {
                item.name
                for item in table.constraints
                if isinstance(item, UniqueConstraint)
            }

            actual_unique = {
                item["name"]
                for item in actual["unique_constraints"]
            }

            report.check(
                f"{table.name}: all unique constraints",
                actual_unique == expected_unique,
            )

            expected_foreign_keys = {
                (
                    tuple(item.columns.keys()),
                    next(iter(item.elements))
                    .column.table.name,
                )
                for item in table.foreign_key_constraints
            }

            actual_foreign_keys = {
                (
                    tuple(item["constrained_columns"]),
                    item["referred_table"],
                )
                for item in actual["foreign_keys"]
            }

            report.check(
                f"{table.name}: foreign key targets",
                actual_foreign_keys
                == expected_foreign_keys,
            )

            report.check(
                f"{table.name}: restricted deletion",
                all(
                    item.get("options", {})
                    .get("ondelete", "")
                    .upper() == "RESTRICT"
                    for item in actual["foreign_keys"]
                ),
            )

            report.check(
                f"{table.name}: expected indexes",
                {
                    item.name
                    for item in table.indexes
                }.issubset(
                    {
                        item["name"]
                        for item in actual["indexes"]
                    }
                ),
            )

            for column in actual["columns"]:

                expected = table.c[column["name"]]

                report.check(
                    f"{table.name}.{column['name']}: "
                    "nullability",
                    column["nullable"]
                    == expected.nullable,
                )

            rls_enabled = (
                await connection.execute(
                    text(
                        """
                        SELECT c.relrowsecurity
                        FROM pg_class AS c
                        JOIN pg_namespace AS n
                          ON n.oid = c.relnamespace
                        WHERE n.nspname = 'public'
                          AND c.relname = :table_name
                        """
                    ),
                    {
                        "table_name": table.name,
                    },
                )
            ).scalar_one()

            report.check(
                f"{table.name}: RLS enabled",
                rls_enabled is True,
            )

            public_grants = (
                await connection.execute(
                    text(
                        """
                        SELECT count(*)
                        FROM information_schema.table_privileges
                        WHERE table_schema = 'public'
                          AND table_name = :table_name
                          AND grantee = 'PUBLIC'
                        """
                    ),
                    {
                        "table_name": table.name,
                    },
                )
            ).scalar_one()

            report.check(
                f"{table.name}: no PUBLIC grants",
                public_grants == 0,
            )

            for role in (
                "anon",
                "authenticated",
            ):

                for privilege in (
                    "SELECT",
                    "INSERT",
                    "UPDATE",
                    "DELETE",
                ):

                    allowed = (
                        await connection.execute(
                            text(
                                """
                                SELECT has_table_privilege(
                                    :role_name,
                                    :table_name,
                                    :privilege
                                )
                                """
                            ),
                            {
                                "role_name": role,

                                "table_name":
                                    f"public.{table.name}",

                                "privilege": privilege,
                            },
                        )
                    ).scalar_one()

                    report.check(
                        f"{table.name}: "
                        f"{role} cannot {privilege}",
                        allowed is False,
                    )


async def expect_rejection(
    report,
    session,
    name,
    model,
    payload,
    expected_sqlstate,
):

    savepoint = await session.begin_nested()

    try:

        session.add(model(**payload))

        await session.flush()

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
                f"Expected SQLSTATE {expected_sqlstate}; "
                f"received {sqlstate}"
            )

    else:

        report.check(name, False)

    finally:

        await savepoint.rollback()


async def count_records(session):

    counts = {}

    for model in MODELS:

        counts[model.__tablename__] = (
            await session.execute(
                select(func.count()).select_from(model)
            )
        ).scalar_one()

    return counts


async def verify_constraints(report):

    from app.schemas.recovery_outcome import (
        RecoveryOutcomeRequest,
    )

    from app.services.recovery_execution_query_service import (
        recovery_execution_query_service,
    )

    from app.services.recovery_outcome_tracking_service import (
        recovery_outcome_tracking_service,
    )

    from app.services.recovery_reward_service import (
        recovery_reward_service,
    )

    print("\nDATABASE CONSTRAINT VERIFICATION")

    payment_id = verification_payment_id()

    async with AsyncSessionLocal() as session:

        transaction = await session.begin()

        try:

            counts_before = await count_records(session)

            execution = (
                await recovery_execution_query_service
                .get_execution(
                    session,
                    payment_id=payment_id,
                )
            )

            tracking = (
                await recovery_outcome_tracking_service
                .track(
                    session,
                    request=RecoveryOutcomeRequest(
                        payment_id=payment_id,
                        decision_id=execution.decision_id,
                        execution_id=execution.execution_id,
                    ),
                )
            )

            outcome = tracking.outcome

            reward = recovery_reward_service.calculate(
                outcome=outcome,
            )

            execution_record = await session.get(
                RecoveryExecution,
                execution.execution_id,
            )

            if execution_record is None:

                raise RuntimeError(
                    "Execution fixture unavailable."
                )

            existing = (
                await session.execute(
                    select(RecoveryOutcome.id).where(
                        RecoveryOutcome.execution_id
                        == execution.execution_id
                    )
                )
            ).scalar_one_or_none()

            if existing is not None:

                raise RuntimeError(
                    "Fixture already has a persisted outcome. "
                    "Use a separate unused development fixture "
                    "for insertion constraint tests."
                )

            outcome_payload = outcome.model_dump(
                mode="json"
            )

            outcome_payload.pop("order_id")
            outcome_payload.pop("outcome_id")

            outcome_payload.update(
                {
                    "id": outcome.outcome_id,

                    "payment_id":
                        execution_record.payment_id,

                    "execution_id":
                        outcome.execution_id,

                    "decision_id":
                        outcome.decision_id,

                    "observed_at":
                        outcome.observed_at,

                    "observation":
                        tracking.observation.model_dump(
                            mode="json"
                        ),
                }
            )

            reward_payload = reward.model_dump(
                mode="json"
            )

            for field in (
                "reward_id",
                "execution_id",
                "decision_id",
                "payment_id",
                "selected_action",
                "effective_action",
                "outcome_source",
                "outcome_status",
            ):

                reward_payload.pop(field)

            reward_payload.update(
                {
                    "id": reward.reward_id,
                    "outcome_id": outcome.outcome_id,
                    "calculated_at": reward.calculated_at,
                    "schema_version": "1.0.0",
                }
            )

            invalid_outcomes = (
                ("outcome_source", "CONTROLLED_SIMULATION"),
                ("outcome_status", "SUCCESS"),
                ("outcome_status", "FAILED"),
                ("feedback_status", "ELIGIBLE"),
                ("reward", 1),
                ("reward", 0),
                ("recovered_amount_paise", 50000),
                ("outstanding_amount_paise", -1),
                ("currency", "inr"),
                ("simulation_only", False),
                ("outcome_verified", True),
                ("attribution_verified", True),
                ("execution_authorized", True),
                ("execution_performed", True),
                ("learning_allowed", True),
                ("feedback_expected", True),
                ("posterior_updated", True),
                ("learning_mode", "CONTROLLED_SIMULATION"),
                ("deployment_status", "APPROVED"),
                ("reasons", []),
                ("observation", {}),
            )

            for field, value in invalid_outcomes:

                await expect_rejection(
                    report,
                    session,
                    f"Unsafe outcome rejected: {field}={value}",
                    RecoveryOutcome,
                    {
                        **outcome_payload,
                        field: value,
                    },
                    "23514",
                )

            await expect_rejection(
                report,
                session,
                "Unknown execution foreign key rejected",
                RecoveryOutcome,
                {
                    **outcome_payload,
                    "execution_id": uuid4(),
                },
                "23503",
            )

            session.add(
                RecoveryOutcome(**outcome_payload)
            )

            await session.flush()

            report.check(
                "Valid protected outcome inserted",
                True,
            )

            invalid_feedback = (
                ("feedback_status", "ELIGIBLE"),
                ("reward", 1),
                ("reward", 0),
                ("reward_assigned", True),
                ("reward_eligible", True),
                ("alpha_increment", 1),
                ("beta_increment", 1),
                ("recovered_amount_paise", 50000),
                ("outcome_verified", True),
                ("attribution_verified", True),
                ("simulation_only", False),
                ("execution_authorized", True),
                ("execution_performed", True),
                ("learning_allowed", True),
                ("feedback_expected", True),
                ("posterior_updated", True),
                ("learning_mode", "CONTROLLED_SIMULATION"),
                ("deployment_status", "APPROVED"),
                ("schema_version", "2.0.0"),
                ("reasons", []),
            )

            for field, value in invalid_feedback:

                await expect_rejection(
                    report,
                    session,
                    f"Unsafe feedback rejected: {field}={value}",
                    RecoveryFeedback,
                    {
                        **reward_payload,
                        field: value,
                    },
                    "23514",
                )

            await expect_rejection(
                report,
                session,
                "Unknown outcome foreign key rejected",
                RecoveryFeedback,
                {
                    **reward_payload,
                    "outcome_id": uuid4(),
                },
                "23503",
            )

            session.add(
                RecoveryFeedback(**reward_payload)
            )

            await session.flush()

            report.check(
                "Valid protected feedback inserted",
                True,
            )

            await expect_rejection(
                report,
                session,
                "Duplicate outcome rejected",
                RecoveryOutcome,
                {
                    **outcome_payload,
                    "id": uuid4(),
                },
                "23505",
            )

            await expect_rejection(
                report,
                session,
                "Duplicate feedback rejected",
                RecoveryFeedback,
                {
                    **reward_payload,
                    "id": uuid4(),
                },
                "23505",
            )

            counts_during = await count_records(session)

            for name, count in counts_before.items():

                report.check(
                    f"{name}: one controlled record inserted",
                    counts_during[name] == count + 1,
                )

        finally:

            await transaction.rollback()

    async with AsyncSessionLocal() as session:

        counts_after = await count_records(session)

        for name, count in counts_before.items():

            report.check(
                f"{name}: controlled records rolled back",
                counts_after[name] == count,
            )


async def run(report, mode):

    try:

        if mode in ("schema", "all"):

            verify_metadata(report)

            await verify_schema(report)

        if mode in ("constraints", "all"):

            await verify_constraints(report)

    finally:

        await close_database_connection()


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--mode",
        choices=(
            "schema",
            "constraints",
            "all",
        ),
        default="all",
    )

    args = parser.parse_args()

    report = Verification()

    try:

        asyncio.run(
            run(
                report,
                args.mode,
            )
        )

    except Exception as error:

        print(
            f"Verification error: "
            f"{type(error).__name__}: {error}"
        )

        report.check(
            "Database verification completed",
            False,
        )

    return report.summary()


if __name__ == "__main__":

    sys.exit(main())