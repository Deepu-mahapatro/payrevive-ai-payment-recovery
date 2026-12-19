"""Verifies database models, constraints and relationships."""

from sqlalchemy import (
    CheckConstraint,
    UniqueConstraint,
    inspect,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateIndex, CreateTable

from app.db.base import Base
from app.db.models import Order, Payment, WebhookEvent


def verify_database_models() -> None:

    print("=" * 60)
    print("DATABASE MODEL VERIFICATION")
    print("=" * 60)

    configure_mappers()

    # Verify registered tables
    expected_tables = {
        "orders",
        "payments",
        "webhook_events",
    }

    actual_tables = set(Base.metadata.tables.keys())

    assert actual_tables == expected_tables, (
        "Unexpected database table registration."
    )

    print("\nTable registration: PASSED")

    # Verify column counts
    expected_columns = {
        "orders": 12,
        "payments": 21,
        "webhook_events": 13,
    }

    total_columns = 0

    print("\nTable structure")
    print("-" * 60)

    for table_name, expected_count in expected_columns.items():

        table = Base.metadata.tables[table_name]
        actual_count = len(table.columns)

        assert actual_count == expected_count, (
            f"Incorrect column count for {table_name}."
        )

        total_columns += actual_count

        print(
            f"{table_name}: "
            f"{actual_count} columns - PASSED"
        )

    assert total_columns == 46

    print(f"\nTotal columns: {total_columns}")

    # Verify primary keys
    for table in Base.metadata.tables.values():

        primary_keys = [
            column.name
            for column in table.primary_key.columns
        ]

        assert primary_keys == ["id"], (
            f"Invalid primary key in {table.name}."
        )

    print("\nPrimary key verification: PASSED")

    # Verify foreign key
    payment_table = Payment.__table__

    foreign_keys = {
        foreign_key.target_fullname
        for foreign_key in payment_table.foreign_keys
    }

    assert foreign_keys == {"orders.id"}

    order_fk = next(iter(payment_table.foreign_keys))

    assert order_fk.ondelete == "RESTRICT"
    assert payment_table.c.order_id.nullable is True

    print("Foreign key verification: PASSED")

    # Verify unique constraints
    unique_columns = {
        "orders": "razorpay_order_id",
        "payments": "razorpay_payment_id",
        "webhook_events": "event_id",
    }

    for table_name, column_name in unique_columns.items():

        table = Base.metadata.tables[table_name]

        unique_constraints = [
            tuple(constraint.columns.keys())
            for constraint in table.constraints
            if isinstance(constraint, UniqueConstraint)
        ]

        assert (column_name,) in unique_constraints

    print("Unique constraint verification: PASSED")

    # Verify check constraints
    expected_checks = {
        "orders": 4,
        "payments": 1,
        "webhook_events": 2,
    }

    for table_name, expected_count in expected_checks.items():

        table = Base.metadata.tables[table_name]

        check_constraints = [
            constraint
            for constraint in table.constraints
            if isinstance(constraint, CheckConstraint)
        ]

        assert len(check_constraints) == expected_count

    print("Check constraint verification: PASSED")

    # Verify ORM relationships
    order_relationship = inspect(Order).relationships["payments"]
    payment_relationship = inspect(Payment).relationships["order"]

    assert order_relationship.uselist is True
    assert payment_relationship.uselist is False

    assert order_relationship.back_populates == "order"
    assert payment_relationship.back_populates == "payments"

    assert order_relationship.mapper.class_ is Payment
    assert payment_relationship.mapper.class_ is Order

    print("ORM relationship verification: PASSED")

    # Verify relationships using Python model instances
    order = Order(
        razorpay_order_id="order_MODEL_TEST",
        amount=50000,
        amount_paid=0,
        amount_due=50000,
        currency="INR",
        status="created",
        attempts=0,
    )

    payment = Payment(
        razorpay_payment_id="pay_MODEL_TEST",
        amount=50000,
        currency="INR",
        status="failed",
        captured=False,
    )

    order.payments.append(payment)

    assert payment.order is order
    assert len(order.payments) == 1

    print("Model instance relationship: PASSED")

    # Verify JSONB payload type
    assert isinstance(
        WebhookEvent.__table__.c.payload.type,
        postgresql.JSONB,
    )

    print("PostgreSQL JSONB verification: PASSED")

    # Verify PostgreSQL SQL generation
    dialect = postgresql.dialect()

    total_indexes = 0

    for table in Base.metadata.sorted_tables:

        compiled_sql = str(
            CreateTable(table).compile(
                dialect=dialect
            )
        )

        assert "CREATE TABLE" in compiled_sql

        for index in table.indexes:

            compiled_index = str(
                CreateIndex(index).compile(
                    dialect=dialect
                )
            )

            assert "CREATE INDEX" in compiled_index

            total_indexes += 1

    assert total_indexes == 8

    print("Index verification: PASSED")
    print("PostgreSQL SQL generation: PASSED")

    print("\n" + "=" * 60)
    print("VERIFICATION SUMMARY")
    print("=" * 60)

    print("Registered tables:", len(actual_tables))
    print("Total columns:", total_columns)
    print("Explicit indexes:", total_indexes)
    print("All database model tests passed.")


if __name__ == "__main__":
    verify_database_models()