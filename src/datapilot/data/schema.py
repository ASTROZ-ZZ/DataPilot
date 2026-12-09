from dataclasses import dataclass

import pyarrow as pa


@dataclass(frozen=True)
class TableSpec:
    schema: pa.Schema
    primary_key: tuple[str, ...]
    grain: str
    foreign_keys: tuple[tuple[str, str, str], ...] = ()

    def catalog_entry(self) -> dict[str, object]:
        return {
            "grain": self.grain,
            "fields": [
                {
                    "name": field.name,
                    "type": str(field.type),
                    "nullable": field.nullable,
                }
                for field in self.schema
            ],
            "primary_key": list(self.primary_key),
            "foreign_keys": [
                {"column": column, "table": table, "references": key}
                for column, table, key in self.foreign_keys
            ],
        }


def _required_schema(**types: pa.DataType) -> pa.Schema:
    return pa.schema(
        [pa.field(name, kind, nullable=False) for name, kind in types.items()]
    )


RETAIL_TABLES = {
    "customers": TableSpec(
        _required_schema(
            customer_id=pa.int64(), signup_date=pa.date32(), region=pa.string()
        ),
        ("customer_id",),
        "one row per synthetic customer",
    ),
    "channels": TableSpec(
        _required_schema(channel_id=pa.int64(), name=pa.string()),
        ("channel_id",),
        "one row per sales channel",
    ),
    "products": TableSpec(
        _required_schema(product_id=pa.int64(), name=pa.string(), category=pa.string()),
        ("product_id",),
        "one row per synthetic product",
    ),
    "orders": TableSpec(
        _required_schema(
            order_id=pa.int64(),
            customer_id=pa.int64(),
            channel_id=pa.int64(),
            order_date=pa.date32(),
            status=pa.string(),
            paid_amount_cents=pa.int64(),
            refund_amount_cents=pa.int64(),
        ),
        ("order_id",),
        "one row per order",
        (
            ("customer_id", "customers", "customer_id"),
            ("channel_id", "channels", "channel_id"),
        ),
    ),
    "order_items": TableSpec(
        _required_schema(
            order_id=pa.int64(),
            line_id=pa.int64(),
            product_id=pa.int64(),
            quantity=pa.int64(),
            unit_price_cents=pa.int64(),
        ),
        ("order_id", "line_id"),
        "one row per line within an order",
        (("order_id", "orders", "order_id"), ("product_id", "products", "product_id")),
    ),
}
