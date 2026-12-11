"""Versioned synthetic studio scenarios and checkpointed local/paid validation."""

import argparse
import json
import os
import re
from datetime import date, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pyarrow as pa
import pyarrow.parquet as pq
from openpyxl import Workbook

from datapilot.studio.analyst_service import (
    analyze,
    draft_board,
    metric_draft,
    strategy_review,
)
from datapilot.studio.dashboard import load_dashboard, render_dashboard, save_dashboard
from datapilot.studio.egress import signature
from datapilot.studio.metrics import save_metric
from datapilot.studio.operators import OperatorRequest, run_operator
from datapilot.studio.specs import MetricSpec, SourceSpec
from datapilot.studio.store import StudioStore
from datapilot.studio.workflow import AnalysisInput

BASE = {"start": "2025-02-01", "end": "2025-04-01"}
MARCH = {"start": "2025-03-01", "end": "2025-04-01"}
SCENARIOS = {
    "cart": {
        "source": "custom_storefront",
        "board": "为电商经营组建看板，展示访客和购买转化，按渠道看结构并查阅趋势。",
        "dev": "先比较三月与二月的购买用户数。看到实际下降后，再决定是否需要比较渠道的分组变化，最后给行动建议。",
        "holdout": "三月购买用户变动对运营意味着什么？先和上月比，若下滑请定位渠道并建议如何查证。",
        "metric": "想度量访问能否转化为购买，应选哪个当前可用的指标模板？",
        "keys": ("active_shoppers", "payers", "purchase_rate"),
        "fields": ("routes.channel", "activity.kind"),
        "groups": ("total", "web", "partner", "visit", "buy", "return"),
    },
    "service": {
        "source": "custom_applications",
        "board": "生成申请运营看板，包含申请量、完成率以及按类别拆解或排名。",
        "dev": "先看三月申请量和上月的变化，再选择合适拆解，指出后续监测重点。",
        "holdout": "请先核对整体申请量近一个月的变化，然后依据实际结果决定应核查的申请类别，并据证据提出建议。",
        "metric": "我需要衡量申请转成已生效的比例，应使用哪个已有模板？",
        "keys": ("applications", "fulfilled", "fulfillment_rate"),
        "fields": ("pipeline.category",),
        "groups": ("total", "standard", "plus"),
    },
}


def emit(root, name, data):
    path = root / f"{name}.json"
    with path.open("x") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    return data


def add_table(store, root, name, kind, payload, column_specs, key, grain):
    staging = root / f"{name}.{kind}"
    staging.write_bytes(payload)
    with staging.open("rb") as handle:
        file_id = store.add(handle, kind)
    headers = store.inspect(file_id)["columns"]
    columns = [
        {"name": name, "type": kind, "label": header["label"], "allowed": True}
        for header, (name, kind) in zip(headers, column_specs, strict=True)
    ]
    return {
        "name": name,
        "file_id": file_id,
        "grain": grain,
        "primary_key": key,
        "columns": columns,
    }


def route_book():
    workbook = Workbook()
    workbook.properties.created = workbook.properties.modified = datetime(2025, 1, 1)
    workbook.active.append(["路线编号", "接入方式"])
    workbook.active.append([1, "web"])
    workbook.active.append([2, "partner"])
    content = BytesIO()
    workbook.save(content)
    content.seek(0)
    stable = BytesIO()
    with ZipFile(content) as source, ZipFile(stable, "w") as output:
        for name in sorted(source.namelist()):
            payload = source.read(name)
            if name == "docProps/core.xml":
                # Keep the pre-registered artifact's original modified metadata reproducible.
                payload = re.sub(
                    rb"(<dcterms:modified[^>]*>)[^<]+(</dcterms:modified>)",
                    rb"\g<1>2026-12-11T14:38:07Z\g<2>",
                    payload,
                )
            output.writestr(ZipInfo(name), payload)
    return stable.getvalue()


def cart(store, root):
    data = [
        ("w1", "2025-02-01", "visit", 1),
        ("w2", "2025-02-01", "visit", 1),
        ("p1", "2025-02-01", "visit", 2),
        ("p2", "2025-02-01", "visit", 2),
        ("w1", "2025-02-03", "buy", 1),
        ("w2", "2025-02-04", "buy", 1),
        ("p1", "2025-02-04", "buy", 2),
        ("w1", "2025-02-08", "return", 1),
        ("p1", "2025-02-08", "return", 2),
        ("w3", "2025-03-01", "visit", 1),
        ("w4", "2025-03-01", "visit", 1),
        ("p3", "2025-03-01", "visit", 2),
        ("p4", "2025-03-01", "visit", 2),
        ("p3", "2025-03-03", "buy", 2),
        ("p3", "2025-03-04", "buy", 2),
        ("p3", "2025-03-08", "return", 2),
    ]
    payload = "记录序号,访客键,发生日期,事件,接入代码\n" + "".join(
        f"{i},{member},{day},{kind},{route}\n"
        for i, (member, day, kind, route) in enumerate(data, 1)
    )
    fact = add_table(
        store,
        root,
        "activity",
        "csv",
        payload.encode(),
        [
            ("id", "integer"),
            ("member", "text"),
            ("at", "date"),
            ("kind", "text"),
            ("route", "integer"),
        ],
        ["id"],
        "每行一个访问或转化事件",
    )
    routes = add_table(
        store,
        root,
        "routes",
        "xlsx",
        route_book(),
        [("id", "integer"), ("channel", "text")],
        ["id"],
        "每行一个渠道",
    )
    spec = SourceSpec.model_validate(
        {
            "source_id": "custom_storefront",
            "label": "合成电商行为",
            "tables": [fact, routes],
            "relations": [
                {"child": "activity", "field": "route", "parent": "routes", "key": "id"}
            ],
        }
    )
    active = {
        "op": "count_distinct",
        "field": "activity.member",
        "filters": [{"field": "activity.kind", "value": "visit"}],
    }
    buyers = {
        "op": "count_distinct",
        "field": "activity.member",
        "filters": [{"field": "activity.kind", "value": "buy"}],
    }
    common = {
        "fact": "activity",
        "time": "activity.at",
        "dimensions": ["routes.channel", "activity.kind"],
        "disclose": True,
    }
    definitions = [
        common
        | {
            "id": "active_shoppers",
            "label": "活跃访客",
            "description": "有访问事件的独立访客",
            "value": active,
        },
        common
        | {
            "id": "payers",
            "label": "购买用户数",
            "description": "有购买事件的独立用户",
            "value": buyers,
        },
        common
        | {
            "id": "purchase_rate",
            "label": "购买转化率",
            "description": "购买用户除以访问用户",
            "value": buyers,
            "other": active,
            "combine": "ratio",
            "unit": "%",
            "scale": 100,
        },
    ]
    event = {
        "fact": "activity",
        "entity": "activity.member",
        "time": "activity.at",
        "event": "activity.kind",
        "steps": ["visit", "buy"],
        "observed_end": BASE,
        "cohort_offset": 7,
    }
    return spec, definitions, event


def service(store, root):
    submitted = [
        date(2025, 2, 1),
        date(2025, 2, 11),
        *(date(2025, 3, day) for day in range(1, 6)),
    ]
    checked = [
        value + timedelta(days=1) if index in {0, 2, 3, 4} else None
        for index, value in enumerate(submitted)
    ]
    activated = [
        value + timedelta(days=2)
        if index in {0, 2, 3}
        else value - timedelta(days=1)
        if index == 4
        else None
        for index, value in enumerate(submitted)
    ]
    matrix = pa.table(
        {
            "Reference": [f"app{i}" for i in range(1, 8)],
            "Person": [f"user{i}" for i in range(1, 8)],
            "Received": submitted,
            "Checked": checked,
            "Activated": activated,
            "Segment": [
                "standard",
                "plus",
                "standard",
                "plus",
                "standard",
                "standard",
                "plus",
            ],
            "Eligible": [i in {0, 2, 3} for i in range(7)],
        }
    )
    sink = BytesIO()
    pq.write_table(matrix, sink)
    fact = add_table(
        store,
        root,
        "pipeline",
        "parquet",
        sink.getvalue(),
        [
            ("case_no", "text"),
            ("member", "text"),
            ("submitted", "date"),
            ("checked", "date"),
            ("activated", "date"),
            ("category", "text"),
            ("eligible", "boolean"),
        ],
        ["case_no"],
        "每行一份服务申请",
    )
    spec = SourceSpec.model_validate(
        {"source_id": "custom_applications", "label": "合成服务申请", "tables": [fact]}
    )
    count = {"op": "count_distinct", "field": "pipeline.case_no"}
    complete = count | {"filters": [{"field": "pipeline.eligible", "value": True}]}
    common = {
        "fact": "pipeline",
        "time": "pipeline.submitted",
        "dimensions": ["pipeline.category"],
        "disclose": True,
    }
    definitions = [
        common
        | {
            "id": "applications",
            "label": "申请量",
            "description": "去重申请数量",
            "value": count,
        },
        common
        | {
            "id": "fulfilled",
            "label": "完成申请量",
            "description": "符合完整阶段条件的申请",
            "value": complete,
        },
        common
        | {
            "id": "fulfillment_rate",
            "label": "申请完成率",
            "description": "合格完成申请除以所有申请",
            "value": complete,
            "other": count,
            "combine": "ratio",
            "unit": "%",
            "scale": 100,
        },
    ]
    event = {
        "fact": "pipeline",
        "entity": "pipeline.member",
        "stage_times": ["pipeline.submitted", "pipeline.checked", "pipeline.activated"],
    }
    return spec, definitions, event


def setup(root, store):
    permit_rows = []
    for key, maker in (("cart", cart), ("service", service)):
        profile = SCENARIOS[key]
        spec, definitions, event = maker(store, root)
        snapshot = store.publish(spec)
        for definition in definitions:
            save_metric(store, spec.source_id, MetricSpec.model_validate(definition))
        permit_rows.append(
            {
                "source": spec.source_id,
                "snapshot": snapshot.id,
                "revision": snapshot.revision,
                "signature": signature(store, snapshot),
                "expires_on": str(date.today() + timedelta(days=3)),
                "questions": [
                    profile[lane] for lane in ("board", "dev", "holdout", "metric")
                ],
                "metrics": profile["keys"],
                "fields": profile["fields"],
                "group_values": profile["groups"],
                "tool_results": True,
            }
        )
        emit(
            root,
            f"{key}-config",
            {
                "source": spec.source_id,
                "snapshot": snapshot.id,
                "event": event,
                "profile": snapshot.profile,
            },
        )
    expire = root / "policy.json"
    with os.fdopen(
        os.open(expire, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
    ) as stream:
        json.dump({"permits": permit_rows}, stream, ensure_ascii=False)


def _request(config, **kwargs):
    return OperatorRequest.model_validate(
        {
            "source": config["source"],
            "snapshot": config["snapshot"],
            "window": MARCH,
            **kwargs,
        }
    )


def gold(root, store):
    cart_config = json.loads((root / "cart-config.json").read_text())
    service_config = json.loads((root / "service-config.json").read_text())
    evidence = {}
    for key, config, metric, expected in (
        ("cart", cart_config, "purchase_rate", "25"),
        ("service", service_config, "fulfillment_rate", "40"),
    ):
        kpi = run_operator(store, _request(config, kind="kpi", metric=metric))
        funnel = run_operator(
            store, _request(config, kind="funnel", event=config["event"])
        )
        assert kpi["rows"][0]["value"] == expected
        assert [row["count"] for row in funnel["rows"]] == (
            [4, 1] if key == "cart" else [5, 3, 2]
        )
        evidence[key] = {"kpi": kpi, "funnel": funnel}
    retained = cart_config["event"] | {"steps": ["visit", "return"]}
    retention = run_operator(
        store, _request(cart_config, kind="retention", event=retained, window=BASE)
    )
    assert [(row["entered"], row["retained"]) for row in retention["rows"]] == [
        (4, 2),
        (4, 1),
    ]
    comparison = run_operator(
        store,
        _request(
            cart_config,
            kind="dimension_compare",
            metric="payers",
            dimensions=["routes.channel"],
        ),
    )
    assert {row["key"][0]: row["change"] for row in comparison["rows"]} == {
        "partner": "0",
        "web": "-2",
    }
    evidence["cart"].update(retention=retention, contribution=comparison)
    rank = run_operator(
        store,
        _request(
            service_config,
            kind="rank",
            metric="applications",
            dimensions=["pipeline.category"],
        ),
    )
    assert [(row["key"][0], row["value"]) for row in rank["rows"]] == [
        ("standard", "3"),
        ("plus", "2"),
    ]
    evidence["service"]["rank"] = rank
    return emit(root, "independent-local", evidence)


def live(root, store, scenario, kind):
    config = json.loads((root / f"{scenario}-config.json").read_text())
    identity = f"studio-{scenario}-{kind}"
    if (root / f"{identity}.json").is_file():
        print(f"{identity}: existing audit retained")
        return
    purpose = (
        "holdout" if kind in {"holdout-recheck", "review", "review-bounded"} else kind
    )
    question = SCENARIOS[scenario][purpose]
    source = config["source"]
    window = MARCH
    if kind in {"review", "review-bounded"}:
        definition = AnalysisInput.model_validate(
            {
                "source": source,
                "snapshot": config["snapshot"],
                "question": question,
                "window": window,
            }
        )
        heading = SCENARIOS[scenario]["keys"][0 if scenario == "service" else 1]
        dim = SCENARIOS[scenario]["fields"][0]
        result = strategy_review(
            store,
            definition,
            (
                _request(config, kind="compare", metric=heading),
                _request(
                    config, kind="dimension_compare", metric=heading, dimensions=[dim]
                ),
            ),
            key=identity,
            bounded=kind == "review-bounded",
        )
    elif kind == "metric":
        result = metric_draft(store, source, question, key=identity)
    elif kind == "board":
        draft = draft_board(
            store,
            source,
            _request(config, kind="kpi", metric=SCENARIOS[scenario]["keys"][0]).window,
            question,
            key=identity,
        )
        version = save_dashboard(store, draft)
        _, restored = load_dashboard(store, draft.id, version)
        result = {
            "version": version,
            "spec": restored.model_dump(mode="json"),
            "run": render_dashboard(store, restored),
        }
    else:
        result = analyze(
            store,
            AnalysisInput.model_validate(
                {
                    "source": source,
                    "snapshot": config["snapshot"],
                    "question": question,
                    "window": window,
                }
            ),
            mode="deepseek",
            purpose="acceptance" if purpose == "holdout" else "analysis",
            request_cap=4 if kind == "holdout-recheck" else 6,
            run_id=sha256(identity.encode()).hexdigest()[:32],
        )
    emit(root, identity, result)
    print(
        identity,
        "components",
        len(result.get("run", {}).get("components", [])),
        "tasks",
        [
            (task["request"]["kind"], task.get("basis", []))
            for task in result.get("tasks", [])
        ],
        "status",
        result.get("status", "completed"),
        "reason",
        result.get("stop_reason"),
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("action", choices=("setup", "gold", "live"))
    parser.add_argument("--scenario", choices=("cart", "service"))
    parser.add_argument(
        "--kind",
        choices=(
            "dev",
            "holdout",
            "holdout-recheck",
            "board",
            "metric",
            "review",
            "review-bounded",
        ),
    )
    args = parser.parse_args()
    args.root.mkdir(mode=0o700, parents=True, exist_ok=True)
    store = StudioStore(args.root / "workspace")
    if args.action == "setup":
        setup(args.root, store)
    elif args.action == "gold":
        result = gold(args.root, store)
        print("Independent local reconciliation", list(result))
    else:
        if not args.scenario or not args.kind:
            parser.error("live requires a fixed --scenario and --kind")
        os.environ["DATAPILOT_STUDIO_POLICY"] = str(args.root / "policy.json")
        live(args.root, store, args.scenario, args.kind)


if __name__ == "__main__":
    main()
