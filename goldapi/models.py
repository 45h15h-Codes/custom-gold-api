"""Response models (they also drive the /docs page)."""

from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class UnitPrices(BaseModel):
    per_gram: float
    per_10g: float
    per_tola: float


class Gold22kPrices(UnitPrices):
    derived: bool = Field(description="true = calculated as 24K × 0.916; false = rate published by the source")


class GoldPrices(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    k22: Gold22kPrices = Field(alias="22k")
    k24: UnitPrices = Field(alias="24k")


class SilverUnitPrices(UnitPrices):
    per_kg: float


class SilverPrices(BaseModel):
    silver: SilverUnitPrices


class Meta(BaseModel):
    source: str
    accuracy: str
    is_estimate: bool
    stale: bool
    age_seconds: int = Field(description="Seconds since this rate was fetched from the source")
    fetched_at: str
    source_time: Optional[str] = Field(None, description="When the source says the rate is from, if it says")
    updated_at: str
    location: Optional[str] = None
    warnings: List[str] = []


class _PriceResponse(BaseModel):
    status: str = "ok"
    currency: str = "INR"
    provider: str
    is_estimate: bool = Field(description="true = calculated from international spot, not a market rate")
    stale: bool = Field(description="true = live sources are failing; this is the last known rate")
    meta: Meta


class GoldResponse(_PriceResponse):
    prices: GoldPrices


class SilverResponse(_PriceResponse):
    prices: SilverPrices


class ErrorResponse(BaseModel):
    status: str = "error"
    message: str
