"""Verify recovery execution storage and database safety."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import asyncio

from copy import deepcopy
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    UniqueConstraint,
    func,
    insert,
    select,
    text,
)

from sqlalchemy.exc import IntegrityError

from app.db.base import Base

from app.db.models.payment import Payment

from app.db.models.recovery_decision import (
    RecoveryDecision,
)

from app.db.models.recovery_execution import (
    RecoveryExecution,
)

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.schemas.recovery_execution_result import (
    RecoveryExecutionRequest,
)

from app.services.recovery_execution_service import (
    recovery_execution_service,
)


PAYMENT_ID = verification_payment_id()

DECISION_ID = UUID(
    "d6f6b05f-856d-4b69-9e42-dd620622e01c"
)


SAFETY_FLAGS = {

    "simulation_only": True,

    "recovery_blocked": True,

    "execution_authorized": False,

    "execution_performed": False,

    "gateway_called": False,

    "customer_contacted": False,

    "payment_link_created": False,

    "automatic_payment_retry_allowed": False,

    "manual_review_required": True,

    "learning_allowed": False,

    "feedback_expected": False,

}


passed = 0

failed = 0


def check(description, condition):

    global passed, failed

    if condition:

        passed += 1

        print(f"[PASSED] {description}")

    else:

        failed += 1

        print(f"[FAILED] {description}")


def verify_metadata():

    print("\nMODEL METADATA")

    table = RecoveryExecution.__table__

    checks = [

        constraint

        for constraint in table.constraints

        if isinstance(
            constraint,
            CheckConstraint,
        )
    ]

    unique_constraints = [

        constraint

        for constraint in table.constraints

        if isinstance(
            constraint,
            UniqueConstraint,
        )
    ]

    check(
        "Model registered",
        table.name in Base.metadata.tables,
    )

    check(
        "Correct table name",
        table.name == "recovery_executions",
    )

    check(
        "33 database columns",
        len(table.columns) == 33,
    )

    check(
        "21 check constraints",
        len(checks) == 21,
    )

    check(
        "Two foreign keys",
        len(table.foreign_keys) == 2,
    )

    check(
        "Two unique constraints",
        len(unique_constraints) == 2,
    )

    check(
        "Three explicit indexes",
        len(table.indexes) == 3,
    )

    check(
        "Primary key available",
        table.c.id.primary_key,
    )

    check(
        "Decision reference required",
        not table.c.decision_id.nullable,
    )

    check(
        "Payment reference required",
        not table.c.payment_id.nullable,
    )

    check(
        "Eligibility snapshot required",
        not table.c.eligibility.nullable,
    )

    check(
        "Block reasons required",
        not table.c.block_reasons.nullable,
    )

    check(
        "Payment link nullable",
        table.c.payment_link.nullable,
    )

    check(
        "Timezone-aware creation column",
        table.c.created_at.type.timezone,
    )

    check(
        "Timezone-aware update column",
        table.c.updated_at.type.timezone,
    )

    targets = {
        key.target_fullname
        for key in table.foreign_keys
    }

    check(
        "Recovery decision foreign key",
        "recovery_decisions.id" in targets,
    )

    check(
        "Payment foreign key",
        "payments.id" in targets,
    )

    check(
        "Foreign key deletion restricted",
        all(
            key.ondelete == "RESTRICT"
            for key in table.foreign_keys
        ),
    )

    for field in SAFETY_FLAGS:

        check(
            f"Required safety column: {field}",
            not table.c[field].nullable,
        )

        check(
            f"Safety server default: {field}",
            table.c[field].server_default is not None,
        )


async def verify_database_schema(session):

    print("\nDATABASE SCHEMA")

    columns = await session.execute(
        text(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'recovery_executions'
            """
        )
    )

    actual_columns = set(
        columns.scalars().all()
    )

    expected_columns = set(
        RecoveryExecution.__table__.columns.keys()
    )

    check(
        "Database columns match model",
        actual_columns == expected_columns,
    )

    check(
        "Database contains 33 columns",
        len(actual_columns) == 33,
    )

    rls_enabled = await session.scalar(
        text(
            """
            SELECT c.relrowsecurity
            FROM pg_class AS c
            JOIN pg_namespace AS n
              ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relname = 'recovery_executions'
            """
        )
    )

    check(
        "Row-level security enabled",
        rls_enabled is True,
    )

    for role in ("anon", "authenticated"):

        for privilege in (
            "SELECT",
            "INSERT",
            "UPDATE",
            "DELETE",
            "TRUNCATE",
            "REFERENCES",
            "TRIGGER",
        ):

            allowed = await session.scalar(
                text(
                    """
                    SELECT has_table_privilege(
                        :role,
                        'public.recovery_executions',
                        :privilege
                    )
                    """
                ),
                {
                    "role": role,
                    "privilege": privilege,
                },
            )

            check(
                f"{role} {privilege} denied",
                allowed is False,
            )

    public_grants = await session.scalar(
        text(
            """
            SELECT count(*)
            FROM information_schema.table_privileges
            WHERE table_schema = 'public'
              AND table_name = 'recovery_executions'
              AND grantee = 'PUBLIC'
            """
        )
    )

    check(
        "No PUBLIC table privileges",
        public_grants == 0,
    )

    result = await session.execute(
    text(
        """
        SELECT
            contype::text AS constraint_type,
            COUNT(*) AS total
        FROM pg_constraint
        WHERE conrelid =
            'public.recovery_executions'::regclass
        GROUP BY contype
        """
    )
)

    counts = {
    str(constraint_type): int(total)
    for constraint_type, total in result.all()
}

    print("\nDATABASE CONSTRAINT COUNTS")

    print("Primary keys:", counts.get("p", 0))
    print("Foreign keys:", counts.get("f", 0))
    print("Unique constraints:", counts.get("u", 0))
    print("Check constraints:", counts.get("c", 0))

    check(
    "Database primary key exists",
    counts.get("p") == 1,
)

    check(
    "Database foreign keys exist",
    counts.get("f") == 2,
)

    check(
    "Database unique constraints exist",
    counts.get("u") == 2,
)

    check(
    "Database check constraints exist",
    counts.get("c") == 21,
    )
    indexes = await session.execute(
        text(
            """
            SELECT indexname
            FROM pg_indexes
            WHERE schemaname = 'public'
              AND tablename = 'recovery_executions'
            """
        )
    )

    actual_indexes = set(
        indexes.scalars().all()
    )

    for index in RecoveryExecution.__table__.indexes:

        check(
            f"Database index: {index.name}",
            index.name in actual_indexes,
        )


async def count_executions(session):

    return await session.scalar(
        select(func.count())
        .select_from(RecoveryExecution)
    )


async def expect_database_rejection(
    session,
    description,
    values,
    expected_sqlstate,
):

    try:

        async with session.begin_nested():

            await session.execute(
                insert(RecoveryExecution)
                .values(**values)
            )

    except IntegrityError as exc:

        sqlstate = getattr(
            exc.orig,
            "sqlstate",
            None,
        )

        check(
            description,
            sqlstate == expected_sqlstate,
        )

        if sqlstate != expected_sqlstate:

            print(
                f"Expected SQLSTATE: {expected_sqlstate}"
            )

            print(
                f"Actual SQLSTATE: {sqlstate}"
            )

    else:

        check(description, False)


async def build_execution_values(session):

    payment = await session.scalar(
        select(Payment)
        .where(
            Payment.razorpay_payment_id
            == PAYMENT_ID
        )
    )

    if payment is None:

        raise RuntimeError(
            "Verification payment is unavailable."
        )

    decision = await session.scalar(
        select(RecoveryDecision)
        .where(
            RecoveryDecision.id == DECISION_ID
        )
    )

    if decision is None:

        raise RuntimeError(
            "Verification decision is unavailable."
        )

    if decision.payment_id != payment.id:

        raise RuntimeError(
            "Decision and payment identity mismatch."
        )

    result = await (
        recovery_execution_service.execute_payment(

            session,

            request=RecoveryExecutionRequest(

                decision_id=DECISION_ID,

                payment_id=PAYMENT_ID,
            ),
        )
    )

    if result.execution_status != "STOPPED":

        raise RuntimeError(
            "Expected terminal verification fixture."
        )

    payload = result.model_dump(
        mode="python"
    )

    payload["id"] = payload.pop(
        "execution_id"
    )

    payload["payment_id"] = payment.id

    payload.pop("order_id")

    payload["eligibility"] = (
        result.eligibility.model_dump(
            mode="json"
        )
    )

    payload["block_reasons"] = list(
        result.block_reasons
    )

    payload["updated_at"] = (
        result.created_at
    )

    return payload


async def verify_invalid_inserts(
    session,
    baseline,
):

    print("\nDATABASE CONSTRAINT PROTECTION")

    cases = [

        (
            "Controlled simulation source rejected",
            {"execution_source": "CONTROLLED_SIMULATION"},
        ),

        (
            "Executed status rejected",
            {"execution_status": "EXECUTED"},
        ),

        (
            "Unknown selected action rejected",
            {"selected_action": "UNKNOWN_ACTION"},
        ),

        (
            "Unsafe effective action rejected",
            {"effective_action": "IMMEDIATE_RETRY"},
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
            "Empty operation rejected",
            {"operation": ""},
        ),

        (
            "Execution delay rejected",
            {"minimum_delay_minutes": 15},
        ),

        (
            "Scheduled execution rejected",
            {
                "earliest_execution_at":
                    baseline["created_at"]
                    + timedelta(minutes=15)
            },
        ),

        (
            "Invalid eligibility object rejected",
            {"eligibility": []},
        ),

        (
            "Missing eligibility identity rejected",
            {"eligibility": {}},
        ),

        (
            "Empty block reasons rejected",
            {"block_reasons": []},
        ),

        (
            "Invalid block reasons rejected",
            {"block_reasons": {}},
        ),

        (
            "Payment link persistence rejected",
            {"payment_link": {"status": "CREATED"}},
        ),

        (
            "Empty message rejected",
            {"message": ""},
        ),

        (
            "Live execution mode rejected",
            {"execution_mode": "LIVE"},
        ),

        (
            "Approved deployment rejected",
            {"deployment_status": "APPROVED"},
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
            "Invalid update timestamp rejected",
            {
                "updated_at":
                    baseline["created_at"]
                    - timedelta(seconds=1)
            },
        ),

        (
            "Invalid terminal operation rejected",
            {"operation": "MANUAL_REVIEW"},
        ),

        (
            "Inconsistent execution status rejected",
            {"execution_status": "BLOCKED"},
        ),

    ]

    for field, expected in SAFETY_FLAGS.items():

        cases.append(
            (
                f"Unsafe {field} rejected",
                {field: not expected},
            )
        )

    for description, overrides in cases:

        values = deepcopy(baseline)

        values["id"] = uuid4()

        values.update(overrides)

        await expect_database_rejection(

            session,

            description,

            values,

            "23514",
        )

    for field, value in (

        ("execution_authorized", True),

        ("external_execution_allowed", True),

        ("gateway_operation_allowed", True),

        ("customer_contact_allowed", True),

        ("simulation_only", False),

        ("deployment_status", "APPROVED"),

        ("decision_id", str(uuid4())),

        ("effective_action", "MANUAL_REVIEW"),

    ):

        values = deepcopy(baseline)

        values["id"] = uuid4()

        values["eligibility"][field] = value

        await expect_database_rejection(

            session,

            f"Unsafe eligibility {field} rejected",

            values,

            "23514",
        )

    values = deepcopy(baseline)

    values["id"] = uuid4()

    values["decision_id"] = uuid4()

    values["eligibility"]["decision_id"] = str(
        values["decision_id"]
    )

    await expect_database_rejection(

        session,

        "Unknown decision foreign key rejected",

        values,

        "23503",
    )

    values = deepcopy(baseline)

    values["id"] = uuid4()

    values["payment_id"] = uuid4()

    await expect_database_rejection(

        session,

        "Unknown payment foreign key rejected",

        values,

        "23503",
    )


async def verify_valid_insert(
    session,
    baseline,
):

    print("\nTRANSACTIONAL EXECUTION STORAGE")

    await session.execute(
        insert(RecoveryExecution)
        .values(**baseline)
    )

    stored = await session.scalar(
        select(RecoveryExecution)
        .where(
            RecoveryExecution.id == baseline["id"]
        )
    )

    check(
        "Execution inserted successfully",
        stored is not None,
    )

    if stored is None:

        raise RuntimeError(
            "Stored execution is unavailable."
        )

    check(
        "Execution ID preserved",
        stored.id == baseline["id"],
    )

    check(
        "Decision ID preserved",
        stored.decision_id == DECISION_ID,
    )

    check(
        "Internal payment ID preserved",
        stored.payment_id == baseline["payment_id"],
    )

    check(
        "Database execution source",
        stored.execution_source == "DATABASE",
    )

    check(
        "Terminal execution stored",
        stored.execution_status == "STOPPED",
    )

    check(
        "Selected action preserved",
        stored.selected_action == "STOP_RETRY",
    )

    check(
        "Effective action preserved",
        stored.effective_action == "STOP_RETRY",
    )

    check(
        "Zero outstanding balance preserved",
        stored.outstanding_amount_paise == 0,
    )

    check(
        "No payment link stored",
        stored.payment_link is None,
    )

    check(
        "No execution schedule stored",
        stored.earliest_execution_at is None,
    )

    check(
        "Eligibility snapshot preserved",
        stored.eligibility == baseline["eligibility"],
    )

    check(
        "Block reasons preserved",
        stored.block_reasons == baseline["block_reasons"],
    )

    check(
        "Creation timestamp preserved",
        stored.created_at == baseline["created_at"],
    )

    check(
        "Creation and update timestamps consistent",
        stored.created_at == stored.updated_at,
    )

    for field, expected in SAFETY_FLAGS.items():

        check(
            f"Stored safety: {field}",
            getattr(stored, field) == expected,
        )

    duplicate = deepcopy(baseline)

    duplicate["id"] = uuid4()

    await expect_database_rejection(

        session,

        "Duplicate recovery execution rejected",

        duplicate,

        "23505",
    )

    print("\nTEMPORARY EXECUTION RECORD")

    print("Execution ID:", stored.id)

    print("Decision ID:", stored.decision_id)

    print("Payment ID:", stored.payment_id)

    print("Execution status:", stored.execution_status)

    print("Effective action:", stored.effective_action)

    print("Execution performed:", stored.execution_performed)

    print("Gateway called:", stored.gateway_called)


async def main():

    print(
        "RECOVERY EXECUTION DATABASE VERIFICATION"
    )

    verify_metadata()

    try:

        async with AsyncSessionLocal() as session:

            try:

                await verify_database_schema(
                    session
                )

                before = await count_executions(
                    session
                )

                print(
                    "\nExisting execution records:",
                    before,
                )

                if before != 0:

                    raise RuntimeError(
                        "Expected an empty execution table. "
                        "Existing records will not be modified."
                    )

                check(
                    "New execution table is empty",
                    before == 0,
                )

                baseline = await build_execution_values(
                    session
                )

                await verify_invalid_inserts(

                    session,

                    baseline,
                )

                check(
                    "Rejected inserts created no records",
                    await count_executions(session) == before,
                )

                await verify_valid_insert(

                    session,

                    baseline,
                )

                check(
                    "One temporary execution inserted",
                    await count_executions(session)
                    == before + 1,
                )

            finally:

                await session.rollback()

            check(
                "Verification transaction rolled back",
                not session.in_transaction(),
            )

            after = await count_executions(
                session
            )

            check(
                "No permanent verification records",
                after == before,
            )

            print(
                "Permanent execution records:",
                after,
            )

            await session.rollback()

    finally:

        await close_database_connection()

    print("\nVERIFICATION SUMMARY")

    print(f"Total checks: {passed + failed}")

    print(f"Passed: {passed}")

    print(f"Failed: {failed}")

    print("Skipped: 0")

    print(
        "Status: PASSED"
        if failed == 0
        else "Status: FAILED"
    )

    return 0 if failed == 0 else 1


if __name__ == "__main__":

    raise SystemExit(
        asyncio.run(main())
    )