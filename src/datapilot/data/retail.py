import argparse
import json
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from random import Random

from datapilot.data.export import FileFormat, RetailBatch, Row, write_retail_dataset

BATCH_SIZE = 1024
GENERATOR_VERSION = 1
REGIONS = ("North", "South", "East", "West")
CHANNELS = ("online", "store", "partner")
PRODUCTS = (
    ("Notebook", "Stationery"),
    ("Pen Set", "Stationery"),
    ("Desk Lamp", "Home"),
    ("Storage Box", "Home"),
    ("Headphones", "Electronics"),
    ("Charging Cable", "Electronics"),
)


@dataclass(frozen=True)
class RetailConfig:
    seed: int = 42
    order_count: int = 128
    customer_count: int = 24
    start_date: date = date(2025, 1, 1)
    end_date: date = date(2025, 5, 15)
    analysis_reference_date: date = date(2025, 5, 15)

    def __post_init__(self) -> None:
        if self.order_count < 0:
            raise ValueError("order_count must be non-negative")
        if self.customer_count < 1:
            raise ValueError("customer_count must be positive")
        if self.start_date >= self.end_date:
            raise ValueError("date range must have start_date < end_date")
        if self.end_date > self.analysis_reference_date:
            raise ValueError("end_date cannot be later than analysis_reference_date")


def generate_retail(
    config: RetailConfig, output: Path, *, file_format: FileFormat = "both"
) -> dict[str, object]:
    """Generate a synthetic source with half-open order dates and integer cents."""
    metadata = {
        "source_id": "demo_retail",
        "synthetic": True,
        "generator_version": GENERATOR_VERSION,
        "timezone": "UTC",
        "currency": "CNY",
        "money_unit": "cents",
        "config": {
            key: value.isoformat() if isinstance(value, date) else value
            for key, value in asdict(config).items()
        },
        "complete_month_end_exclusive": config.analysis_reference_date.replace(
            day=1
        ).isoformat(),
    }
    return write_retail_dataset(output, _retail_batches(config), metadata, file_format)


def _retail_batches(config: RetailConfig) -> Iterator[RetailBatch]:
    rng = Random(config.seed)
    day_count = (config.end_date - config.start_date).days
    products = [
        {"product_id": product_id, "name": name, "category": category}
        for product_id, (name, category) in enumerate(PRODUCTS, start=1)
    ]
    channels = [
        {"channel_id": channel_id, "name": name}
        for channel_id, name in enumerate(CHANNELS, start=1)
    ]
    yield "products", products
    yield "channels", channels

    signup_offsets = bytearray()
    for first in range(1, config.customer_count + 1, BATCH_SIZE):
        batch: list[Row] = []
        for customer_id in range(
            first, min(first + BATCH_SIZE, config.customer_count + 1)
        ):
            signup_offset = rng.randrange(min(day_count, 30))
            signup_offsets.append(signup_offset)
            batch.append(
                {
                    "customer_id": customer_id,
                    "signup_date": config.start_date + timedelta(days=signup_offset),
                    "region": rng.choice(REGIONS),
                }
            )
        yield "customers", batch

    for first in range(1, config.order_count + 1, BATCH_SIZE):
        orders: list[Row] = []
        items: list[Row] = []
        for order_id in range(first, min(first + BATCH_SIZE, config.order_count + 1)):
            customer_id = rng.randint(1, config.customer_count)
            order_offset = rng.randrange(signup_offsets[customer_id - 1], day_count)
            channel_id = rng.randint(1, len(channels))
            lines: list[Row] = []
            total_cents = 0
            for line_id in range(1, rng.randint(1, 3) + 1):
                quantity = rng.randint(1, 4)
                price_cents = rng.randint(100, 50_000)
                lines.append(
                    {
                        "order_id": order_id,
                        "line_id": line_id,
                        "product_id": rng.randint(1, len(products)),
                        "quantity": quantity,
                        "unit_price_cents": price_cents,
                    }
                )
                total_cents += quantity * price_cents
            status = rng.choices(
                ("paid", "refunded", "pending", "cancelled"), (68, 16, 8, 8)
            )[0]
            paid_cents = total_cents if status in ("paid", "refunded") else 0
            refund_cents = 0
            if status == "refunded":
                refund_cents = (
                    paid_cents
                    if rng.randrange(3) == 0
                    else rng.randrange(1, paid_cents)
                )
            orders.append(
                {
                    "order_id": order_id,
                    "customer_id": customer_id,
                    "channel_id": channel_id,
                    "order_date": config.start_date + timedelta(days=order_offset),
                    "status": status,
                    "paid_amount_cents": paid_cents,
                    "refund_amount_cents": refund_cents,
                }
            )
            items.extend(lines)
        yield "orders", orders
        yield "order_items", items


def main() -> None:
    defaults = RetailConfig()
    parser = argparse.ArgumentParser(description="Generate synthetic retail test data.")
    parser.add_argument(
        "--output", type=Path, default=Path("data/generated/retail-demo")
    )
    parser.add_argument("--seed", type=int, default=defaults.seed)
    parser.add_argument("--orders", type=int, default=defaults.order_count)
    parser.add_argument("--customers", type=int, default=defaults.customer_count)
    parser.add_argument(
        "--start-date", type=date.fromisoformat, default=defaults.start_date
    )
    parser.add_argument(
        "--end-date", type=date.fromisoformat, default=defaults.end_date
    )
    parser.add_argument(
        "--as-of", type=date.fromisoformat, default=defaults.analysis_reference_date
    )
    parser.add_argument(
        "--format",
        choices=("csv", "parquet", "both", "monthly_parquet"),
        default="both",
    )
    args = parser.parse_args()
    try:
        config = RetailConfig(
            seed=args.seed,
            order_count=args.orders,
            customer_count=args.customers,
            start_date=args.start_date,
            end_date=args.end_date,
            analysis_reference_date=args.as_of,
        )
        generate_retail(config, args.output, file_format=args.format)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(
        json.dumps({"synthetic": True, "manifest": str(args.output / "manifest.json")})
    )


if __name__ == "__main__":
    main()
