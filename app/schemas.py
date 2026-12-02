from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from app.models import OrderStatus


class OrderCreate(BaseModel):
    buyer_id: str = Field(min_length=1, max_length=255)
    seller_id: str = Field(min_length=1, max_length=255)
    item_price: Decimal = Field(gt=0, le=10000, max_digits=12, decimal_places=2)


class DisputeCreate(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)
    evidence_url: HttpUrl


class DisputeResolve(BaseModel):
    decision: Literal["refund", "release"]


class OrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    buyer_id: str
    seller_id: str
    item_price: Decimal
    fee: Decimal
    total_amount: Decimal
    status: OrderStatus
    created_at: datetime
    delivered_at: datetime | None
    dispute_reason: str | None
    evidence_url: str | None
