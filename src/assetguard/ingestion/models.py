"""Pydantic v2 data contracts and TAG normalization for AssetGuard AI."""

from __future__ import annotations

import math
import re
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

TAG_PATTERN = re.compile(r"^([A-Z]+)[-\s_]*(\d+)([A-Z]?)$")


class AssetStatus(StrEnum):
    """Allowed lifecycle statuses in the Master ERP."""

    ACTIVE = "ACTIVE"
    UNDER_REVIEW = "UNDER_REVIEW"
    DECOMMISSIONED = "DECOMMISSIONED"
    SCRAP = "SCRAP"


class Criticality(StrEnum):
    """Asset criticality levels in the Master ERP."""

    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class BudgetType(StrEnum):
    """Budget classification for CAPEX/OPEX workbook rows."""

    CAPEX = "CAPEX"
    OPEX = "OPEX"


def normalize_tag(raw_tag: str) -> str:
    """Normalize an industrial asset TAG to canonical PREFIX-NUMBER[SUFFIX] format."""
    cleaned = raw_tag.strip().upper()
    match = TAG_PATTERN.match(cleaned)
    if not match:
        msg = f"Invalid TAG format: {raw_tag!r}"
        raise ValueError(msg)
    prefix, number, suffix = match.groups()
    return f"{prefix}-{number}{suffix}"


def _clean_optional_str(value: Any) -> str | None:
    """Convert blanks, whitespace, and pandas NaN values into None."""
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "null"}:
        return None
    return text


class MasterAsset(BaseModel):
    """Validated record from the Master ERP workbook."""

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

    tag: str = Field(alias="TAG")
    area: str = Field(alias="Area")
    equipment_type: str = Field(alias="Equipment_Type")
    brand: str = Field(alias="Brand")
    model: str | None = Field(default=None, alias="Model")
    capacity: str | None = Field(default=None, alias="Capacity")
    status: AssetStatus = Field(alias="Status")
    criticality: Criticality = Field(alias="Criticality")
    install_year: int = Field(alias="Install_Year", ge=1950, le=2035)

    @field_validator("tag")
    @classmethod
    def validate_tag(cls, value: str) -> str:
        return normalize_tag(value)

    @field_validator("model", "capacity", mode="before")
    @classmethod
    def sanitize_optionals(cls, value: Any) -> str | None:
        return _clean_optional_str(value)


class CapexOpexRecord(BaseModel):
    """Validated record from a dirty CAPEX/OPEX workbook sheet."""

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

    source_sheet: str
    work_package: str = Field(alias="Work_Package")
    raw_tag: str = Field(alias="TAG")
    normalized_tag: str = ""
    equipment_description: str = Field(alias="Equipment_Description")
    brand: str | None = Field(default=None, alias="Brand")
    model: str | None = Field(default=None, alias="Model")
    capacity: str | None = Field(default=None, alias="Capacity")
    budget_type: BudgetType = Field(alias="Budget_Type")
    estimated_usd: float = Field(alias="Estimated_USD", ge=0.0)
    field_notes: str | None = Field(default=None, alias="Field_Notes")

    @field_validator("brand", "model", "capacity", "field_notes", mode="before")
    @classmethod
    def sanitize_optionals(cls, value: Any) -> str | None:
        return _clean_optional_str(value)

    def model_post_init(self, _context: Any, /) -> None:
        """Preserve the original dirty TAG while storing its canonical form."""
        self.normalized_tag = normalize_tag(self.raw_tag)
