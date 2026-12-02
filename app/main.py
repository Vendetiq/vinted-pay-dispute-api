from collections.abc import Generator

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.database import Base, engine, get_db
from app.models import OrderStatus
from app.schemas import DisputeCreate, DisputeResolve, OrderCreate, OrderRead
from app.services import (
    complete_order,
    create_order,
    deliver_order,
    dispute_order,
    get_order_or_404,
    list_orders,
    resolve_dispute,
    ship_order,
)


Base.metadata.create_all(bind=engine)

app = FastAPI(title="Vinted Pay & Dispute API", version="1.0.0")


def database_session() -> Generator[Session, None, None]:
    yield from get_db()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/v1/orders", response_model=OrderRead, status_code=status.HTTP_201_CREATED)
def create_order_route(
    payload: OrderCreate,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: Session = Depends(database_session),
) -> OrderRead:
    if idempotency_key is None or not idempotency_key.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The Idempotency-Key header is required and must not be blank",
        )
    order, created = create_order(session, payload, idempotency_key.strip())
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return OrderRead.model_validate(order)


@app.get("/api/v1/orders", response_model=list[OrderRead])
def get_orders(
    order_status: OrderStatus | None = Query(default=None, alias="status"),
    session: Session = Depends(database_session),
) -> list[OrderRead]:
    return [OrderRead.model_validate(order) for order in list_orders(session, order_status)]


@app.get("/api/v1/orders/{order_id}", response_model=OrderRead)
def get_order(order_id: str, session: Session = Depends(database_session)) -> OrderRead:
    return OrderRead.model_validate(get_order_or_404(session, order_id))


@app.post("/api/v1/orders/{order_id}/ship", response_model=OrderRead)
def ship(order_id: str, session: Session = Depends(database_session)) -> OrderRead:
    return OrderRead.model_validate(ship_order(session, get_order_or_404(session, order_id)))


@app.post("/api/v1/orders/{order_id}/deliver", response_model=OrderRead)
def deliver(order_id: str, session: Session = Depends(database_session)) -> OrderRead:
    return OrderRead.model_validate(deliver_order(session, get_order_or_404(session, order_id)))


@app.post("/api/v1/orders/{order_id}/complete", response_model=OrderRead)
def complete(order_id: str, session: Session = Depends(database_session)) -> OrderRead:
    return OrderRead.model_validate(complete_order(session, get_order_or_404(session, order_id)))


@app.post("/api/v1/orders/{order_id}/dispute", response_model=OrderRead)
def dispute(
    order_id: str,
    payload: DisputeCreate,
    session: Session = Depends(database_session),
) -> OrderRead:
    order = dispute_order(session, get_order_or_404(session, order_id), payload)
    return OrderRead.model_validate(order)


@app.post("/api/v1/orders/{order_id}/resolve", response_model=OrderRead)
def resolve(
    order_id: str,
    payload: DisputeResolve,
    session: Session = Depends(database_session),
) -> OrderRead:
    order = resolve_dispute(session, get_order_or_404(session, order_id), payload)
    return OrderRead.model_validate(order)