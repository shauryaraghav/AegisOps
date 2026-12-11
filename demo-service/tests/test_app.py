from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


def test_health_check() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["service"] == "demo-service"


def test_calculate_divide_valid() -> None:
    response = client.post(
        "/calculate",
        json={"numerator": 100, "denominator": 4, "operation": "divide"},
    )
    assert response.status_code == 200
    assert response.json()["result"] == 25.0


def test_calculate_multiply_valid() -> None:
    response = client.post(
        "/calculate",
        json={"numerator": 6, "denominator": 7, "operation": "multiply"},
    )
    assert response.status_code == 200
    assert response.json()["result"] == 42.0


def test_calculate_divide_by_zero_returns_400() -> None:
    response = client.post(
        "/calculate",
        json={"numerator": 100, "denominator": 0, "operation": "divide"},
    )
    assert response.status_code == 400
    body = response.json()
    assert "detail" in body
