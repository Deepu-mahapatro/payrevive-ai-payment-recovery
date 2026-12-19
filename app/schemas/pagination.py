"""Defines reusable pagination response information."""

from pydantic import BaseModel, Field


class PaginationMetadata(BaseModel):
    """Describes the current page of database records."""

    total: int = Field(
        ge=0,
        description="Total records matching the supplied filters.",
    )

    limit: int = Field(
        ge=1,
        le=100,
        description="Maximum records requested.",
    )

    offset: int = Field(
        ge=0,
        description="Number of records skipped.",
    )

    count: int = Field(
        ge=0,
        le=100,
        description="Number of records returned.",
    )

    has_next: bool = Field(
        description="Whether additional records are available.",
    )

    has_previous: bool = Field(
        description="Whether earlier records are available.",
    )


def build_pagination_metadata(
    *,
    total: int,
    limit: int,
    offset: int,
    count: int,
) -> PaginationMetadata:
    """Builds pagination information for a query response."""

    return PaginationMetadata(
        total=total,
        limit=limit,
        offset=offset,
        count=count,
        has_next=(offset + count) < total,
        has_previous=offset > 0 and total > 0,
    )