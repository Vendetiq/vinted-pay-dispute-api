import os
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

_original_database_url = os.environ.get("DATABASE_URL")
os.environ["DATABASE_URL"] = "sqlite://"

from app.database import Base
from app.main import app, database_session
from app.models import Order, TransactionKind, WalletTransaction

if _original_database_url is None:
    os.environ.pop("DATABASE_URL", None)
else:
    os.environ["DATABASE_URL"] = _original_database_url


@pytest.fixture
def session_factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    testing_session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    yield testing_session_factory

    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture
def client(session_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    def override_database_session() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[database_session] = override_database_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.pop(database_session, None)


def create_order(
    client: TestClient,
    *,
    idempotency_key: str | None = None,
    item_price: str = "100.00",
) -> dict[str, object]:
    response = client.post(
        "/api/v1/orders",
        headers={"Idempotency-Key": idempotency_key or str(uuid4())},
        json={
            "buyer_id": "buyer-123",
            "seller_id": "seller-456",
            "item_price": item_price,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def deliver_order(client: TestClient, order_id: str) -> None:
    assert client.post(f"/api/v1/orders/{order_id}/ship").status_code == 200
    assert client.post(f"/api/v1/orders/{order_id}/deliver").status_code == 200


def open_dispute(client: TestClient, order_id: str):
    return client.post(
        f"/api/v1/orders/{order_id}/dispute",
        json={
            "reason": "Item differs from the description",
            "evidence_url": "https://example.com/evidence/photo.jpg",
        },
    )


def test_fee_calculation(client: TestClient) -> None:
    order = create_order(client)

    assert order["fee"] == "5.70"
    assert order["total_amount"] == "105.70"


def test_idempotency_returns_existing_order(client: TestClient) -> None:
    key = str(uuid4())
    payload = {"buyer_id": "buyer-123", "seller_id": "seller-456", "item_price": "25.00"}

    first = client.post("/api/v1/orders", headers={"Idempotency-Key": key}, json=payload)
    repeated = client.post("/api/v1/orders", headers={"Idempotency-Key": key}, json=payload)

    assert first.status_code == 201
    assert repeated.status_code == 200
    assert repeated.json()["id"] == first.json()["id"]


def test_complete_successful_order_lifecycle(client: TestClient) -> None:
    order = create_order(client)
    order_id = str(order["id"])

    shipped = client.post(f"/api/v1/orders/{order_id}/ship")
    delivered = client.post(f"/api/v1/orders/{order_id}/deliver")
    completed = client.post(f"/api/v1/orders/{order_id}/complete")

    assert shipped.status_code == 200
    assert shipped.json()["status"] == "SHIPPED"
    assert delivered.status_code == 200
    assert delivered.json()["status"] == "DELIVERED"
    assert delivered.json()["delivered_at"] is not None
    assert completed.status_code == 200
    assert completed.json()["status"] == "COMPLETED"


def test_invalid_transition_returns_conflict(client: TestClient) -> None:
    order = create_order(client)

    response = client.post(f"/api/v1/orders/{order['id']}/complete")

    assert response.status_code == 409
    assert "HELD" in response.json()["detail"]


def test_dispute_can_be_opened_within_48_hours(client: TestClient) -> None:
    order = create_order(client)
    order_id = str(order["id"])
    deliver_order(client, order_id)

    response = open_dispute(client, order_id)

    assert response.status_code == 200
    assert response.json()["status"] == "DISPUTED"
    assert response.json()["dispute_reason"] == "Item differs from the description"


def test_dispute_is_rejected_after_48_hours(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    order = create_order(client)
    order_id = str(order["id"])
    deliver_order(client, order_id)

    with session_factory() as session:
        stored_order = session.get(Order, order_id)
        assert stored_order is not None
        stored_order.delivered_at = datetime.now(timezone.utc) - timedelta(hours=49)
        session.commit()

    response = open_dispute(client, order_id)

    assert response.status_code == 409
    assert "48-hour" in response.json()["detail"]


@pytest.mark.parametrize(
    ("decision", "expected_status", "expected_kind", "expected_user", "expected_amount"),
    [
        ("refund", "REFUNDED", TransactionKind.BUYER_REFUND, "buyer-123", Decimal("105.70")),
        ("release", "COMPLETED", TransactionKind.SELLER_CREDIT, "seller-456", Decimal("100.00")),
    ],
)
def test_dispute_resolution(
    client: TestClient,
    session_factory: sessionmaker[Session],
    decision: str,
    expected_status: str,
    expected_kind: TransactionKind,
    expected_user: str,
    expected_amount: Decimal,
) -> None:
    order = create_order(client)
    order_id = str(order["id"])
    deliver_order(client, order_id)
    assert open_dispute(client, order_id).status_code == 200

    response = client.post(
        f"/api/v1/orders/{order_id}/resolve",
        json={"decision": decision},
    )

    assert response.status_code == 200
    assert response.json()["status"] == expected_status
    with session_factory() as session:
        transaction = session.scalar(
            select(WalletTransaction).where(WalletTransaction.order_id == order_id)
        )
    assert transaction is not None
    assert transaction.kind == expected_kind
    assert transaction.user_id == expected_user
    assert transaction.amount == expected_amount


@pytest.mark.parametrize("item_price", ["0", "-0.01", "10000.01"])
def test_invalid_item_price_returns_unprocessable_entity(
    client: TestClient,
    item_price: str,
) -> None:
    response = client.post(
        "/api/v1/orders",
        headers={"Idempotency-Key": str(uuid4())},
        json={"buyer_id": "buyer-123", "seller_id": "seller-456", "item_price": item_price},
    )

    assert response.status_code == 422
