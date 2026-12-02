from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Order, OrderStatus, TransactionKind, WalletTransaction
from app.schemas import DisputeCreate, DisputeResolve, OrderCreate


DISPUTE_WINDOW = timedelta(hours=48)


def get_order_or_404(session: Session, order_id: str) -> Order:
    order = session.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    return order


def create_order(session: Session, payload: OrderCreate, idempotency_key: str) -> tuple[Order, bool]:
    existing = session.scalar(select(Order).where(Order.idempotency_key == idempotency_key))
    if existing is not None:
        return existing, False

    fee = (payload.item_price * Decimal("0.05") + Decimal("0.70")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    order = Order(
        id=str(uuid4()),
        idempotency_key=idempotency_key,
        buyer_id=payload.buyer_id,
        seller_id=payload.seller_id,
        item_price=payload.item_price,
        fee=fee,
        total_amount=payload.item_price + fee,
        status=OrderStatus.HELD,
        created_at=datetime.now(timezone.utc),
    )
    session.add(order)
    session.commit()
    session.refresh(order)
    return order, True


def list_orders(session: Session, order_status: OrderStatus | None) -> list[Order]:
    query = select(Order).order_by(Order.created_at.desc())
    if order_status is not None:
        query = query.where(Order.status == order_status)
    return list(session.scalars(query).all())


def _require_status(order: Order, expected: OrderStatus) -> None:
    if order.status != expected:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot perform this action while order is {order.status.value}; expected {expected.value}",
        )


def ship_order(session: Session, order: Order) -> Order:
    _require_status(order, OrderStatus.HELD)
    order.status = OrderStatus.SHIPPED
    session.commit()
    session.refresh(order)
    return order


def deliver_order(session: Session, order: Order) -> Order:
    _require_status(order, OrderStatus.SHIPPED)
    order.status = OrderStatus.DELIVERED
    order.delivered_at = datetime.now(timezone.utc)
    session.commit()
    session.refresh(order)
    return order


def _credit_wallet(session: Session, order: Order, user_id: str, amount: Decimal, kind: TransactionKind) -> None:
    session.add(
        WalletTransaction(
            order_id=order.id,
            user_id=user_id,
            amount=amount,
            kind=kind,
            created_at=datetime.now(timezone.utc),
        )
    )


def complete_order(session: Session, order: Order) -> Order:
    _require_status(order, OrderStatus.DELIVERED)
    _credit_wallet(session, order, order.seller_id, order.item_price, TransactionKind.SELLER_CREDIT)
    order.status = OrderStatus.COMPLETED
    session.commit()
    session.refresh(order)
    return order


def dispute_order(session: Session, order: Order, payload: DisputeCreate) -> Order:
    _require_status(order, OrderStatus.DELIVERED)
    delivered_at = order.delivered_at
    if delivered_at is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Delivery timestamp is missing")
    if delivered_at.tzinfo is None:
        delivered_at = delivered_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > delivered_at + DISPUTE_WINDOW:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The 48-hour dispute window has expired")
    order.status = OrderStatus.DISPUTED
    order.dispute_reason = payload.reason
    order.evidence_url = str(payload.evidence_url)
    session.commit()
    session.refresh(order)
    return order


def resolve_dispute(session: Session, order: Order, payload: DisputeResolve) -> Order:
    _require_status(order, OrderStatus.DISPUTED)
    if payload.decision == "refund":
        _credit_wallet(session, order, order.buyer_id, order.total_amount, TransactionKind.BUYER_REFUND)
        order.status = OrderStatus.REFUNDED
    else:
        _credit_wallet(session, order, order.seller_id, order.item_price, TransactionKind.SELLER_CREDIT)
        order.status = OrderStatus.COMPLETED
    session.commit()
    session.refresh(order)
    return order