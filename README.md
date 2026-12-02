# Vinted Pay & Dispute API

[![Tests](https://github.com/Vendetiq/vinted-pay-dispute-api/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Vendetiq/vinted-pay-dispute-api/actions/workflows/tests.yml)

A typed REST API that simulates escrow payments, platform fee calculation, order fulfillment, and buyer-seller disputes. Built with FastAPI, Pydantic v2, and SQLAlchemy, with a SQLite database that can be configured for another SQLAlchemy-supported database.

## Live Demo (Swagger UI)

[https://vinted-pay-dispute-api.onrender.com/docs](https://vinted-pay-dispute-api.onrender.com/docs)

## Features

- Calculates the platform fee as `5% + €0.70` and holds the order total in escrow.
- Uses an `Idempotency-Key` header to make order creation safe to retry.
- Enforces valid order transitions and a 48-hour dispute window after delivery.
- Records buyer refunds and seller credits when a dispute is resolved.
- Provides interactive API documentation through Swagger UI.

## Order State Machine

```mermaid
stateDiagram-v2
		[*] --> HELD: order created
		HELD --> SHIPPED: seller ships
		SHIPPED --> DELIVERED: delivery confirmed
		DELIVERED --> COMPLETED: release to seller
		DELIVERED --> DISPUTED: dispute within 48 hours
		DISPUTED --> REFUNDED: buyer wins
		DISPUTED --> COMPLETED: seller wins
		COMPLETED --> [*]
		REFUNDED --> [*]
```

## API Endpoints

All order routes are under `/api/v1`. Invalid state transitions and disputes opened after the 48-hour window return `409 Conflict`.

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/health` | Health check |
| `POST` | `/api/v1/orders` | Create an order and hold its total; requires `Idempotency-Key` |
| `GET` | `/api/v1/orders` | List orders; optionally filter with `?status=HELD` |
| `GET` | `/api/v1/orders/{order_id}` | Get order details |
| `POST` | `/api/v1/orders/{order_id}/ship` | Move `HELD` to `SHIPPED` |
| `POST` | `/api/v1/orders/{order_id}/deliver` | Move `SHIPPED` to `DELIVERED` and set `delivered_at` |
| `POST` | `/api/v1/orders/{order_id}/complete` | Move `DELIVERED` to `COMPLETED` and credit the seller |
| `POST` | `/api/v1/orders/{order_id}/dispute` | Open a dispute within 48 hours of delivery |
| `POST` | `/api/v1/orders/{order_id}/resolve` | Resolve a dispute with `refund` or `release` |

### Create an Order

Request:

```http
POST /api/v1/orders
Idempotency-Key: order-demo-001
Content-Type: application/json
```

```json
{
	"buyer_id": "buyer-123",
	"seller_id": "seller-456",
	"item_price": "100.00"
}
```

Example response (`201 Created`):

```json
{
	"id": "7aa8a6ce-282b-44d5-8561-2538b9123ab1",
	"buyer_id": "buyer-123",
	"seller_id": "seller-456",
	"item_price": "100.00",
	"fee": "5.70",
	"total_amount": "105.70",
	"status": "HELD",
	"created_at": "2026-12-02T12:00:00Z",
	"delivered_at": null,
	"dispute_reason": null,
	"evidence_url": null
}
```

Repeating the request with the same `Idempotency-Key` returns the existing order with `200 OK`.

### Open and Resolve a Dispute

Open a dispute with `POST /api/v1/orders/{order_id}/dispute`:

```json
{
	"reason": "Item differs from the description",
	"evidence_url": "https://example.com/evidence/photo.jpg"
}
```

Resolve it with `POST /api/v1/orders/{order_id}/resolve` and one of these request bodies:

```json
{ "decision": "refund" }
```

```json
{ "decision": "release" }
```

## Run Locally

Python 3.11 or newer is required.

Create and activate a virtual environment:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

On macOS or Linux, use `python3.11 -m venv .venv` and `source .venv/bin/activate` instead.

Install dependencies and start the API from the project directory:

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

The API is available at `http://127.0.0.1:8000`; Swagger UI is at `http://127.0.0.1:8000/docs`.

## Run Tests

With the virtual environment activated, run:

```bash
pytest -v
```

The test suite uses an isolated in-memory SQLite database.

## Postman

Import [`postman/vinted_pay_collection.json`](postman/vinted_pay_collection.json) into Postman. Set the `base_url` collection variable to the API origin, then run the collection in order to exercise the lifecycle and both dispute-resolution paths.
