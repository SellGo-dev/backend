"""DynamoDB trend_signals 저장/조회 레이어."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from config import get_settings


class TrendSignalRepositoryError(RuntimeError):
    """DynamoDB 저장소 설정 또는 호출 실패."""


class TrendSignalRepository:
    def __init__(self) -> None:
        settings = get_settings()
        if not settings.dynamodb_trend_table:
            raise TrendSignalRepositoryError("DYNAMODB_TREND_TABLE이 설정되어 있지 않습니다.")

        import boto3

        self.table_name = settings.dynamodb_trend_table
        self.table = boto3.resource("dynamodb", region_name=settings.aws_region).Table(self.table_name)

    def save_trend_signal(self, item: dict[str, Any]) -> None:
        self.table.put_item(Item=_to_dynamodb_value(item))

    def get_latest_trend_signals(self, *, limit: int = 20, source: str = "tiktok") -> list[dict[str, Any]]:
        from boto3.dynamodb.conditions import Key

        try:
            response = self.table.query(
                IndexName="source-collected_at-index",
                KeyConditionExpression=Key("source").eq(source),
                ScanIndexForward=False,
                Limit=limit,
            )
        except Exception:
            response = self.table.scan(Limit=limit)

        items = response.get("Items", [])
        return [_from_dynamodb_value(item) for item in items]


def _to_dynamodb_value(value: Any) -> Any:
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {str(key): _to_dynamodb_value(val) for key, val in value.items() if val is not None}
    if isinstance(value, list):
        return [_to_dynamodb_value(item) for item in value if item is not None]
    return value


def _from_dynamodb_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        if value % 1 == 0:
            return int(value)
        return float(value)
    if isinstance(value, dict):
        return {key: _from_dynamodb_value(val) for key, val in value.items()}
    if isinstance(value, list):
        return [_from_dynamodb_value(item) for item in value]
    return value
