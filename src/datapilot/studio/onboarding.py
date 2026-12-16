"""Quick Start data onboarding, quality inspection, and grounded metric recommendation."""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction

from datapilot.engine import DuckDBEngine
from datapilot.studio.metrics import (
    Compiler,
    evaluate_value,
    metrics,
    save_metric,
    verified_query,
)
from datapilot.studio.specs import (
    ColumnSpec,
    Coverage,
    MetricSpec,
    SourceSpec,
    StudioError,
)

_SENSITIVE_MARKERS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "credential",
    "ssn",
    "id_card",
    "idcard",
    "phone",
    "mobile",
    "email",
    "密码",
    "密钥",
    "令牌",
    "身份证",
    "手机号",
    "电话",
    "邮箱",
)

_ID_LIKE_EXACT = {
    "id",
    "pk",
    "uuid",
    "guid",
    "code",
    "index",
    "idx",
    "seq",
    "row_id",
    "rowid",
    "sample_row",
    "year",
    "month",
    "day",
}

_ID_LIKE_MARKERS = (
    "_id",
    "_key",
    "_code",
    "_no",
    "_num",
    "_seq",
    "sample_row",
    "序号",
    "编号",
    "代码",
    "标识",
    "主键",
)

_ENTITY_ID_MARKERS = (
    "user",
    "customer",
    "buyer",
    "member",
    "visitor",
    "client",
    "account",
    "order",
    "trip",
    "ticket",
    "application",
    "merchant",
    "shop",
    "store",
    "product",
    "sku",
    "item",
    "用户",
    "客户",
    "访客",
    "会员",
    "买家",
    "订单",
    "行程",
    "工单",
    "申请",
    "门店",
    "商品",
)


@dataclass(frozen=True)
class RecommendedMetric:
    id: str
    label: str
    description: str
    formula_display: str
    related_fields: tuple[str, ...]
    recommended_grain: str
    scenarios: tuple[str, ...]
    spec: dict[str, object]
    selected: bool = True

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "label": self.label,
            "description": self.description,
            "formula_display": self.formula_display,
            "related_fields": list(self.related_fields),
            "recommended_grain": self.recommended_grain,
            "scenarios": list(self.scenarios),
            "spec": self.spec,
            "selected": self.selected,
        }


def _ensure_meta_table(store) -> None:
    with store.db() as db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS source_onboarding(
                source TEXT PRIMARY KEY,
                business_context TEXT,
                primary_time TEXT,
                observed_start TEXT,
                observed_end TEXT,
                updated_at TEXT
            )
            """
        )


def save_source_context(
    store,
    source: str,
    *,
    business_context: str = "",
    primary_time: str = "",
    observed_start: str | None = None,
    observed_end: str | None = None,
) -> None:
    _ensure_meta_table(store)
    clean_ctx = business_context.strip()[:240]
    now = datetime.now(UTC).replace(microsecond=0).isoformat()
    with store.db() as db:
        db.execute(
            """
            INSERT INTO source_onboarding VALUES(?,?,?,?,?,?)
            ON CONFLICT(source) DO UPDATE SET
                business_context=excluded.business_context,
                primary_time=excluded.primary_time,
                observed_start=COALESCE(excluded.observed_start, source_onboarding.observed_start),
                observed_end=COALESCE(excluded.observed_end, source_onboarding.observed_end),
                updated_at=excluded.updated_at
            """,
            (
                source,
                clean_ctx,
                primary_time.strip(),
                observed_start,
                observed_end,
                now,
            ),
        )


def load_source_context(store, source: str) -> dict[str, str | None]:
    _ensure_meta_table(store)
    with store.db() as db:
        row = db.execute(
            "SELECT * FROM source_onboarding WHERE source=?", (source,)
        ).fetchone()
    if row is None:
        return {
            "business_context": "",
            "primary_time": "",
            "observed_start": None,
            "observed_end": None,
            "updated_at": None,
        }
    return {
        "business_context": row["business_context"] or "",
        "primary_time": row["primary_time"] or "",
        "observed_start": row["observed_start"],
        "observed_end": row["observed_end"],
        "updated_at": row["updated_at"],
    }


def sanitize_identifier(raw: str, fallback: str, *, max_len: int = 48) -> str:
    slug = re.sub(r"[^a-z0-9_]+", "_", raw.strip().lower()).strip("_")
    if not slug or not slug[0].isalpha():
        slug = f"f_{slug}" if slug else fallback
    if slug == "row_key":
        slug = "record_row_key"
    return slug[:max_len].rstrip("_") or fallback


def suggest_source_id(filename: str) -> str:
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    slug = re.sub(r"[^a-z0-9_]+", "_", stem.strip().lower()).strip("_")
    slug = slug[:36].rstrip("_") or "dataset"
    return f"custom_{slug}"


def suggest_table_name(filename: str, index: int = 1) -> str:
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    return sanitize_identifier(stem, f"records_{index}", max_len=32)


def is_sensitive_column(label: str, name: str = "") -> bool:
    combined = f"{label} {name}".casefold()
    return any(marker in combined for marker in _SENSITIVE_MARKERS)


def build_column_drafts(inspect_info: dict) -> list[dict[str, object]]:
    """Build editable column definitions with readable identifiers and privacy defaults."""
    seen: set[str] = set()
    drafts: list[dict[str, object]] = []
    preview_rows = inspect_info.get("preview", [])
    rows_previewed = max(
        1, int(inspect_info.get("rows_previewed", len(preview_rows) or 1))
    )
    for idx, col in enumerate(inspect_info["columns"], 1):
        label = str(col["label"]).strip()
        base = sanitize_identifier(label, f"col_{idx}", max_len=40)
        candidate = base
        suffix = 2
        while candidate in seen:
            candidate = f"{base[:36]}_{suffix}"
            suffix += 1
        seen.add(candidate)
        sensitive = is_sensitive_column(label, candidate)
        sample_values = [
            row[idx - 1]
            for row in preview_rows
            if idx - 1 < len(row) and row[idx - 1] not in (None, "")
        ]
        unique_preview = len(sample_values) == rows_previewed and len(
            set(sample_values)
        ) == len(sample_values)
        sample_missing = int(col.get("sample_missing", 0))
        drafts.append(
            {
                "name": candidate,
                "label": label,
                "type": col["type"],
                "allowed": not sensitive,
                "sensitive_hint": sensitive,
                "sample_missing": sample_missing,
                "sample_missing_rate": round(100 * sample_missing / rows_previewed, 1),
                "sample_example": sample_values[0] if sample_values else "",
                "primary_key_candidate": bool(
                    not sensitive
                    and sample_missing == 0
                    and unique_preview
                    and col["type"] in {"integer", "text"}
                    and _looks_like_identifier(label, candidate)
                ),
            }
        )
    return drafts


def summarize_inspect_quality(
    inspect_info: dict, column_drafts: list[dict[str, object]] | None = None
) -> dict[str, object]:
    """Summarize automatic field type detection and preview data quality."""
    cols = (
        column_drafts
        if column_drafts is not None
        else build_column_drafts(inspect_info)
    )
    rows_previewed = int(inspect_info.get("rows_previewed", 0))
    time_cols = [c for c in cols if c["type"] in {"date", "timestamp"}]
    numeric_cols = [c for c in cols if c["type"] in {"integer", "decimal"}]
    dimension_cols = [c for c in cols if c["type"] in {"text", "boolean"}]
    missing_cols = [c for c in cols if int(c.get("sample_missing", 0)) > 0]
    sensitive_cols = [c for c in cols if c.get("sensitive_hint")]

    preview_dates: dict[str, dict[str, str]] = {}
    raw_headers = [str(c["label"]) for c in inspect_info.get("columns", [])]
    for col in time_cols:
        if col["label"] in raw_headers:
            pos = raw_headers.index(col["label"])
            parsed: list[str] = []
            for row in inspect_info.get("preview", []):
                if pos < len(row) and row[pos]:
                    day_part = str(row[pos])[:10]
                    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day_part):
                        parsed.append(day_part)
            if parsed:
                preview_dates[str(col["name"])] = {
                    "sample_min": min(parsed),
                    "sample_max": max(parsed),
                }

    return {
        "rows_previewed": rows_previewed,
        "column_count": len(cols),
        "time_columns": [c["name"] for c in time_cols],
        "numeric_columns": [c["name"] for c in numeric_cols],
        "dimension_columns": [c["name"] for c in dimension_cols],
        "columns_with_sample_missing": [c["name"] for c in missing_cols],
        "sensitive_columns_flagged": [c["name"] for c in sensitive_cols],
        "preview_date_bounds": preview_dates,
    }


def build_single_table_source_spec(
    *,
    source_id: str,
    label: str,
    table_name: str,
    file_id: str,
    grain: str,
    columns: list[dict[str, object]],
    sheet: str | None = None,
    timezone: str = "UTC",
    primary_key: tuple[str, ...] = (),
    coverage_field: str | None = None,
    coverage_start: date | None = None,
    coverage_end: date | None = None,
) -> SourceSpec:
    col_specs = tuple(
        ColumnSpec(
            name=str(item["name"]).strip(),
            label=str(item["label"]).strip(),
            type=str(item["type"]).strip(),
            allowed=bool(item.get("allowed", True)),
            nullable=bool(item.get("nullable", True)),
        )
        for item in columns
    )
    if not any(c.allowed for c in col_specs):
        raise StudioError(
            "permission_denied", "请至少勾选一个允许用于分析的字段（allowed=True）。"
        )
    coverage: dict[str, Coverage] = {}
    if coverage_field and coverage_start and coverage_end:
        coverage[coverage_field] = Coverage(start=coverage_start, end=coverage_end)
    return SourceSpec(
        source_id=source_id.strip(),
        label=label.strip(),
        timezone=timezone.strip() or "UTC",
        tables=(
            {
                "name": table_name.strip(),
                "file_id": file_id,
                "sheet": sheet.strip() if sheet and sheet.strip() else None,
                "grain": grain.strip() or "每行一条业务记录",
                "columns": col_specs,
                "primary_key": tuple(primary_key),
            },
        ),
        coverage=coverage,
    )


def inspect_published_source_summary(
    store, source: str, time_field: str | None = None
) -> dict[str, object]:
    """Query exact row counts, missingness, and observed date bounds via the governed engine."""
    snapshot = store.snapshot(source)
    spec = snapshot.definition
    authorized_times: list[str] = [
        f"{table.name}.{col.name}"
        for table in spec.tables
        for col in table.columns
        if col.allowed and col.type in {"date", "timestamp"}
    ]
    chosen_time = (
        time_field
        if time_field in authorized_times
        else (authorized_times[0] if authorized_times else None)
    )

    observed_min: str | None = None
    observed_max: str | None = None
    suggested_start: str | None = None
    suggested_end: str | None = None
    time_non_null = 0
    evidence = None

    if chosen_time is not None:
        fact_name = chosen_time.split(".", 1)[0]
        compiler = Compiler(snapshot, fact_name)
        day_expr = compiler.day(chosen_time)
        sql = (
            f"SELECT COUNT(*), COUNT({day_expr}), MIN({day_expr}), MAX({day_expr}) "
            f"FROM {compiler.from_clause()}"
        )
        with store.query_slot(), DuckDBEngine([snapshot.registered]) as engine:
            rows, evidence = verified_query(engine, snapshot, sql)
        if rows:
            _, present, low, high = rows[0]
            time_non_null = int(present or 0)
            if low is not None and high is not None:
                low_date = (
                    low
                    if isinstance(low, date) and not isinstance(low, datetime)
                    else date.fromisoformat(str(low)[:10])
                )
                high_date = (
                    high
                    if isinstance(high, date) and not isinstance(high, datetime)
                    else date.fromisoformat(str(high)[:10])
                )
                observed_min = low_date.isoformat()
                observed_max = high_date.isoformat()
                suggested_start = low_date.isoformat()
                suggested_end = (high_date + timedelta(days=1)).isoformat()

    tables_summary = []
    total_rows = 0
    total_missing_cells = 0
    for table in spec.tables:
        prof = snapshot.profile.get(table.name, {})
        row_count = int(prof.get("rows", 0))
        missing_map = prof.get("missing", {})
        total_rows += row_count
        table_missing = sum(int(v) for v in missing_map.values())
        total_missing_cells += table_missing
        tables_summary.append(
            {
                "table": table.name,
                "grain": table.grain,
                "rows": row_count,
                "authorized_columns": sum(1 for c in table.columns if c.allowed),
                "total_columns": len(table.columns),
                "missing_by_column": {
                    c.label: int(missing_map.get(c.name, 0)) for c in table.columns
                },
            }
        )

    declared_coverage = (
        spec.coverage[chosen_time].model_dump(mode="json")
        if chosen_time and chosen_time in spec.coverage
        else None
    )

    return {
        "source_id": source,
        "label": spec.label,
        "snapshot_id": snapshot.id,
        "revision": snapshot.revision,
        "total_rows": total_rows,
        "total_missing_cells": total_missing_cells,
        "tables": tables_summary,
        "authorized_time_fields": authorized_times,
        "primary_time_field": chosen_time,
        "time_non_null_rows": time_non_null,
        "observed_min_date": observed_min,
        "observed_max_date": observed_max,
        "suggested_window": (
            {"start": suggested_start, "end": suggested_end}
            if suggested_start and suggested_end
            else None
        ),
        "declared_coverage": declared_coverage,
        "time_profile_evidence": evidence,
    }


def _looks_like_identifier(label: str, name: str) -> bool:
    clean_name = name.strip().casefold()
    clean_label = label.strip().casefold()
    if clean_name in _ID_LIKE_EXACT or clean_label in _ID_LIKE_EXACT:
        return True
    combined = f"{clean_name} {clean_label}"
    return any(marker in combined for marker in _ID_LIKE_MARKERS)


def _looks_like_business_entity(label: str, name: str) -> bool:
    combined = f"{name} {label}".casefold()
    if "sample_row" in combined or "记录序号" in combined or "行号" in combined:
        return False
    return any(marker in combined for marker in _ENTITY_ID_MARKERS)


def _infer_unit_from_column(label: str, name: str) -> str:
    combined = f"{name} {label}".casefold()
    if "cents" in combined or ("分" in label and ("金额" in label or "费" in label)):
        return "cents"
    if "usd" in combined or "美元" in label:
        return "USD"
    if "cny" in combined or "rmb" in combined or "元" in label:
        return "CNY"
    if "percent" in combined or "pct" in combined or "率" in label or "%" in label:
        return "%"
    return "number"


def _recommended_grain_for_span(
    observed_start: str | None, observed_end: str | None
) -> str:
    if observed_start and observed_end:
        try:
            days = (
                date.fromisoformat(observed_end) - date.fromisoformat(observed_start)
            ).days + 1
            if days <= 45:
                return "day"
            if days <= 180:
                return "week"
            return "month"
        except ValueError:
            pass
    return "month"


def _authorized_dimensions_for_fact(snapshot, fact_table) -> tuple[str, ...]:
    spec = snapshot.definition
    dims: list[str] = []
    for col in fact_table.columns:
        if col.allowed and col.type in {"text", "boolean", "date"}:
            dims.append(f"{fact_table.name}.{col.name}")
    allowed_set = {
        (t.name, c.name) for t in spec.tables for c in t.columns if c.allowed
    }
    for rel in spec.relations:
        if (
            rel.child == fact_table.name
            and (rel.child, rel.field) in allowed_set
            and (rel.parent, rel.key) in allowed_set
        ):
            parent = next((t for t in spec.tables if t.name == rel.parent), None)
            if parent:
                for col in parent.columns:
                    if (
                        col.allowed
                        and col.name != rel.key
                        and col.type in {"text", "boolean"}
                    ):
                        dims.append(f"{parent.name}.{col.name}")
    # Keep up to 8 dimensions per MetricSpec contract, prioritizing categorical text/boolean first
    categorical = [
        d
        for d in dims
        if not d.endswith(
            tuple(f".{c.name}" for c in fact_table.columns if c.type == "date")
        )
    ]
    date_dims = [d for d in dims if d not in categorical]
    return tuple((categorical + date_dims)[:8])


def recommend_metrics_for_source(
    store,
    source: str,
    *,
    business_context: str = "",
    primary_time: str | None = None,
) -> list[RecommendedMetric]:
    """Recommend compiler-validated business metrics strictly grounded in authorized schema."""
    snapshot = store.snapshot(source)
    meta = load_source_context(store, source)
    ctx = (business_context or meta.get("business_context") or "").strip()
    grain = _recommended_grain_for_span(
        meta.get("observed_start"), meta.get("observed_end")
    )

    fact = next(
        (
            table
            for table in snapshot.definition.tables
            if any(
                col.allowed and col.type in {"date", "timestamp"}
                for col in table.columns
            )
        ),
        None,
    )
    if fact is None:
        raise StudioError(
            "invalid_time",
            "当前已授权字段中没有可用的日期或时间字段（date / timestamp），无法生成带时间口径的业务指标。",
        )

    time_candidates = [
        f"{fact.name}.{col.name}"
        for col in fact.columns
        if col.allowed and col.type in {"date", "timestamp"}
    ]
    chosen_time = (
        primary_time
        if primary_time in time_candidates
        else (
            meta["primary_time"]
            if meta.get("primary_time") in time_candidates
            else time_candidates[0]
        )
    )
    dimensions = _authorized_dimensions_for_fact(snapshot, fact)
    fk_fields = {
        rel.field for rel in snapshot.definition.relations if rel.child == fact.name
    }
    pk_fields = set(fact.primary_key)

    context_prefix = f"结合「{ctx[:40]}」背景，" if ctx else ""
    candidates: list[RecommendedMetric] = []
    used_ids: set[str] = set()

    def register_candidate(
        raw_id: str,
        label: str,
        description: str,
        formula: str,
        value_spec: dict,
        *,
        other_spec: dict | None = None,
        combine: str = "identity",
        unit: str = "count",
        scale: int = 1,
        selected: bool = True,
        extra_fields: tuple[str, ...] = (),
        scenarios: tuple[str, ...] = (),
    ) -> None:
        metric_id = sanitize_identifier(
            raw_id, f"metric_{len(candidates) + 1}", max_len=40
        )
        suffix = 2
        base_id = metric_id
        while metric_id in used_ids:
            metric_id = f"{base_id[:36]}_{suffix}"
            suffix += 1
        spec_payload: dict[str, object] = {
            "id": metric_id,
            "label": label[:120],
            "description": description[:500],
            "fact": fact.name,
            "time": chosen_time,
            "dimensions": list(dimensions),
            "value": value_spec,
            "other": other_spec,
            "combine": combine,
            "unit": unit,
            "scale": scale,
            "disclose": False,
        }
        metric_obj = MetricSpec.model_validate(spec_payload)
        Compiler(snapshot, metric_obj.fact).validate_metric(metric_obj)
        used_ids.add(metric_id)
        related = tuple(dict.fromkeys((chosen_time, *extra_fields, *dimensions[:4])))
        candidates.append(
            RecommendedMetric(
                id=metric_id,
                label=metric_obj.label,
                description=metric_obj.description,
                formula_display=formula,
                related_fields=related,
                recommended_grain=grain,
                scenarios=scenarios
                or (
                    ("KPI 概览", "时间趋势", "同环比对比", "维度拆解与贡献")
                    if metric_obj.additive
                    else ("KPI 概览", "时间趋势", "同环比对比", "分组独立对比")
                ),
                spec=metric_obj.model_dump(mode="json"),
                selected=selected,
            )
        )

    # 1. Base record volume metric (always valid & additive)
    base_label = f"{snapshot.definition.label}记录数"
    if len(base_label) > 20:
        base_label = "业务记录数"
    register_candidate(
        f"{fact.name}_count",
        base_label,
        f"{context_prefix}统计事实表 {fact.name} 在分析窗口内的已观测记录条数（粒度：{fact.grain}）。",
        f"COUNT(*) ON {fact.name}",
        {"op": "count_rows"},
        unit="count",
        selected=True,
        scenarios=("规模监控", "时间趋势", "维度分布", "异常波动排查"),
    )

    # 2. Distinct business entity count metrics (only for genuine entity/key columns)
    for col in fact.columns:
        if not col.allowed:
            continue
        is_key = col.name in pk_fields or col.name in fk_fields
        if _looks_like_business_entity(col.label, col.name) and (
            is_key
            or _looks_like_identifier(col.label, col.name)
            or col.type in {"text", "integer"}
        ):
            field_ref = f"{fact.name}.{col.name}"
            register_candidate(
                f"distinct_{col.name}",
                f"{col.label}去重数",
                f"{context_prefix}按 {col.label}（{field_ref}）统计去重后的独立实体数量。",
                f"COUNT(DISTINCT {field_ref})",
                {"op": "count_distinct", "field": field_ref},
                unit="count",
                selected=True,
                extra_fields=(field_ref,),
                scenarios=("活跃主体规模", "时间趋势", "分组覆盖对比"),
            )

    # 3. Numeric measure aggregations (SUM & AVG, strictly excluding ID/code/sequence columns)
    measure_cols = [
        col
        for col in fact.columns
        if col.allowed
        and col.type in {"integer", "decimal"}
        and col.name not in pk_fields
        and col.name not in fk_fields
        and not _looks_like_identifier(col.label, col.name)
    ]
    for idx, col in enumerate(measure_cols[:4]):
        field_ref = f"{fact.name}.{col.name}"
        unit = _infer_unit_from_column(col.label, col.name)
        register_candidate(
            f"sum_{col.name}",
            f"{col.label}合计",
            f"{context_prefix}汇总已观测非空记录的 {col.label}（{field_ref}）总额，空值不计为 0。",
            f"SUM({field_ref})",
            {"op": "sum", "field": field_ref},
            unit=unit,
            selected=True,
            extra_fields=(field_ref,),
            scenarios=("核心总量 KPI", "时间趋势", "同环比变化", "维度贡献拆解"),
        )
        register_candidate(
            f"avg_{col.name}",
            f"平均{col.label}",
            f"{context_prefix}计算有效非空记录的 {col.label}（{field_ref}）算术平均值。",
            f"SUM({field_ref}) / COUNT({field_ref})",
            {"op": "avg", "field": field_ref},
            unit=unit,
            selected=idx < 2,
            extra_fields=(field_ref,),
            scenarios=("单均质量评估", "时间趋势", "分组均值对比"),
        )

    # 4. Boolean rate metric (only if an authorized boolean column actually exists)
    bool_cols = [col for col in fact.columns if col.allowed and col.type == "boolean"]
    for col in bool_cols[:2]:
        field_ref = f"{fact.name}.{col.name}"
        register_candidate(
            f"{col.name}_rate",
            f"{col.label}占比",
            f"{context_prefix}统计 {col.label} 为 True 的记录占总观测记录的百分比（零分母保持未定义）。",
            f"100 * COUNT(CASE WHEN {field_ref}=TRUE) / COUNT(*)",
            {
                "op": "count",
                "field": field_ref,
                "filters": [{"field": field_ref, "op": "eq", "value": True}],
            },
            other_spec={"op": "count_rows"},
            combine="ratio",
            unit="%",
            scale=100,
            selected=True,
            extra_fields=(field_ref,),
            scenarios=("达标率/占比监控", "时间趋势", "分组率值比较"),
        )

    return candidates


def publish_metric_batch(
    store, source: str, specs: list[MetricSpec | dict[str, object]]
) -> list[dict[str, object]]:
    """Validate all selected metrics through the semantic compiler before publishing."""
    if not specs:
        raise StudioError("missing_metric", "请至少选择一项要发布的业务指标。")
    snapshot = store.snapshot(source)
    existing = metrics(store, source)
    validated: list[tuple[MetricSpec, int]] = []
    seen_ids: set[str] = set()
    for raw in specs:
        spec = raw if isinstance(raw, MetricSpec) else MetricSpec.model_validate(raw)
        if spec.id in seen_ids:
            raise StudioError(
                "duplicate_metric", f"批次内存在重复的指标 ID：{spec.id}。"
            )
        seen_ids.add(spec.id)
        Compiler(snapshot, spec.fact).validate_metric(spec)
        expected_version = existing[spec.id][0] if spec.id in existing else 0
        validated.append((spec, expected_version))

    published_results: list[dict[str, object]] = []
    for spec, expected_version in validated:
        new_version = save_metric(store, source, spec, expected_version)
        published_results.append(
            {
                "id": spec.id,
                "label": spec.label,
                "version": new_version,
                "unit": spec.unit,
                "time": spec.time,
                "dimensions": list(spec.dimensions),
            }
        )
    return published_results


def preview_metric_value(
    store, source: str, metric_id: str, window
) -> dict[str, object]:
    """Run one governed read-only KPI preview for a published metric."""
    snapshot = store.snapshot(source)
    published = metrics(store, source)
    if metric_id not in published:
        raise StudioError("missing_metric", f"指标 {metric_id} 尚未发布。")
    version, spec = published[metric_id]
    compiler = Compiler(snapshot, spec.fact)
    sql = compiler.metric(spec, window)
    with store.query_slot(), DuckDBEngine([snapshot.registered]) as engine:
        rows, evidence = verified_query(engine, snapshot, sql)
    val: Fraction | None = evaluate_value(spec, rows[0]) if rows else None
    return {
        "metric": metric_id,
        "label": spec.label,
        "version": version,
        "unit": spec.unit,
        "value": str(val) if val is not None else None,
        "evidence": evidence,
    }
