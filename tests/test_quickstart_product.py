"""End-to-end offline tests for A1 Model Settings, A2 Quick Start, A3 Metric Recommendation, and A4 Unified Workbench."""

import json
import os
from datetime import date
from io import BytesIO
from pathlib import Path

import httpx
import pytest

from datapilot.service import ApplicationService
from datapilot.studio.dashboard import load_dashboard, save_dashboard
from datapilot.studio.metrics import metrics
from datapilot.studio.model_config import (
    CONFIG_FILENAME,
    build_model_settings,
    delete_model_config,
    inspect_model_status,
    probe_model_connection,
    resolve_model_settings,
    save_model_config,
)
from datapilot.studio.nl_workbench import (
    export_report_to_workspace,
    run_unified_workbench_analysis,
)
from datapilot.studio.onboarding import (
    build_column_drafts,
    build_single_table_source_spec,
    inspect_published_source_summary,
    load_source_context,
    publish_metric_batch,
    recommend_metrics_for_source,
    save_source_context,
    suggest_source_id,
    suggest_table_name,
    summarize_inspect_quality,
)
from datapilot.studio.specs import StudioError, WindowSpec
from datapilot.studio.store import StudioStore

APP = Path(__file__).parents[1] / "app" / "streamlit_app.py"


def test_model_config_priority_permissions_and_redaction(tmp_path):
    store = StudioStore(tmp_path / "ws")
    env_file = tmp_path / ".env"
    secret_env_key = "sk-env-secret-key-99999"
    secret_ws_key = "sk-ws-secret-key-88888"

    # 1. Unconfigured -> local_only
    cfg, status = resolve_model_settings(store, env={})
    assert cfg is None and status.active_source == "local_only"
    assert not status.configured

    # 2. .env / environment fallback when workspace has no saved config
    env_file.write_text(
        f"DATAPILOT_MODEL_PROVIDER=deepseek\nDEEPSEEK_API_KEY={secret_env_key}\n",
        encoding="utf-8",
    )
    # Use explicit env mapping simulating host environment
    env_map = {
        "DATAPILOT_MODEL_PROVIDER": "deepseek",
        "DEEPSEEK_API_KEY": secret_env_key,
    }
    cfg, status = resolve_model_settings(store, env=env_map)
    assert cfg is not None and status.active_source == "environment"
    assert cfg.provider == "deepseek" and cfg.model == "deepseek-flash"
    assert secret_env_key not in json.dumps(status.public_summary(), ensure_ascii=False)
    assert secret_env_key not in repr(cfg)

    # 3. Workspace UI config overrides environment with 0600 permissions
    saved_status = save_model_config(
        store,
        provider="openai-compatible",
        api_key=secret_ws_key,
        base_url="https://llm.example.invalid/v1",
        model="qwen-turbo-compat",
        enabled=True,
    )
    cfg_path = store.root / CONFIG_FILENAME
    assert cfg_path.is_file()
    assert (cfg_path.stat().st_mode & 0o777) == 0o600
    assert saved_status.active_source == "workspace"
    assert not saved_status.verified_provider

    cfg, status = resolve_model_settings(store, env=env_map)
    assert cfg is not None and status.active_source == "workspace"
    assert cfg.provider == "openai-compatible" and cfg.model == "qwen-turbo-compat"
    assert cfg.api_key == secret_ws_key
    assert secret_ws_key not in json.dumps(status.public_summary(), ensure_ascii=False)

    # 4. Updating model while leaving api_key blank preserves stored key
    save_model_config(
        store,
        provider="openai-compatible",
        api_key="",
        base_url="https://llm.example.invalid/v1",
        model="qwen-plus-compat",
        enabled=False,
    )
    # Disabled workspace config falls back to environment
    cfg, status = resolve_model_settings(store, env=env_map)
    assert status.active_source == "environment" and cfg.provider == "deepseek"
    assert status.workspace_saved and not status.workspace_enabled

    # 5. Tampered open file permissions fail closed
    os.chmod(cfg_path, 0o644)
    with pytest.raises(StudioError) as exc:
        inspect_model_status(store, env={})
    assert exc.value.code == "invalid_model_config"
    os.chmod(cfg_path, 0o600)

    # 6. Deleting workspace config falls back cleanly
    delete_model_config(store)
    assert not cfg_path.exists()
    _, after_del = resolve_model_settings(store, env={})
    assert after_del.active_source == "local_only"


def test_model_connection_probe_offline_transport_without_key_leak(tmp_path):
    store = StudioStore(tmp_path / "ws")
    secret = "sk-test-never-leak-123456"
    save_model_config(
        store,
        provider="deepseek",
        api_key=secret,
        base_url="https://api.deepseek.com",
        model="deepseek-flash",
    )
    settings = build_model_settings(
        provider="deepseek",
        api_key=secret,
        base_url="https://api.deepseek.com",
        model="deepseek-flash",
    )

    def ok_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["max_tokens"] <= 32
        assert "Reply with exactly OK." in json.dumps(body["messages"])
        return httpx.Response(
            200,
            json={
                "id": "ping-1",
                "object": "chat.completion",
                "created": 1,
                "model": "deepseek-flash",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "OK"},
                    }
                ],
                "usage": {
                    "prompt_tokens": 9,
                    "completion_tokens": 1,
                    "total_tokens": 10,
                },
            },
        )

    ok_res = probe_model_connection(
        settings, store=store, transport=httpx.MockTransport(ok_handler)
    )
    assert ok_res["ok"] is True
    assert ok_res["usage"]["total_tokens"] == 10
    assert secret not in json.dumps(ok_res, ensure_ascii=False)
    assert inspect_model_status(store, env={}).last_test_ok is True

    def auth_fail_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": f"Invalid key {secret}"}})

    fail_res = probe_model_connection(
        settings, store=store, transport=httpx.MockTransport(auth_fail_handler)
    )
    assert fail_res["ok"] is False
    assert fail_res["error_code"] == "model_provider_failure"
    assert secret not in json.dumps(fail_res, ensure_ascii=False)


def test_quickstart_onboarding_recommendations_and_unified_workbench(
    tmp_path, monkeypatch
):
    ws_root = tmp_path / "new_user_ws"
    monkeypatch.setenv("DATAPILOT_STUDIO_ROOT", str(ws_root))
    service = ApplicationService.from_env()
    store = service.studio()

    csv_content = (
        "order_id,order_date,channel,customer_id,amount_cents,customer_phone\n"
        "101,2025-01-01,online,c1,5000,13800000001\n"
        "102,2025-01-01,store,c2,3000,13800000002\n"
        "103,2025-01-02,online,c1,7000,13800000001\n"
        "104,2025-01-03,partner,c3,10000,\n"
    ).encode("utf-8")

    file_id = store.add(BytesIO(csv_content), "csv")
    info = store.inspect(file_id)
    drafts = build_column_drafts(info)
    quality = summarize_inspect_quality(info, drafts)

    # Sensitive phone column must be flagged and disallowed by default
    by_name = {c["name"]: c for c in drafts}
    assert by_name["customer_phone"]["allowed"] is False
    assert "customer_phone" in quality["sensitive_columns_flagged"]
    assert by_name["order_date"]["type"] == "date"
    assert by_name["amount_cents"]["type"] == "integer"

    source_id = suggest_source_id("shop_orders.csv")
    table_name = suggest_table_name("shop_orders.csv")
    spec = build_single_table_source_spec(
        source_id=source_id,
        label="门店订单测试集",
        table_name=table_name,
        file_id=file_id,
        grain="每行一笔订单",
        columns=drafts,
        coverage_field=f"{table_name}.order_date",
        coverage_start=date(2025, 1, 1),
        coverage_end=date(2025, 1, 4),
    )
    snapshot = store.publish(spec, 0)
    assert snapshot.revision == 1

    summary = inspect_published_source_summary(
        store, source_id, f"{table_name}.order_date"
    )
    assert summary["total_rows"] == 4
    assert summary["observed_min_date"] == "2025-01-01"
    assert summary["observed_max_date"] == "2025-01-03"
    assert summary["time_profile_evidence"]["query_id"]

    save_source_context(
        store,
        source_id,
        business_context="零售多渠道日常订单监测",
        primary_time=f"{table_name}.order_date",
        observed_start=summary["observed_min_date"],
        observed_end=summary["observed_max_date"],
    )
    assert (
        load_source_context(store, source_id)["business_context"]
        == "零售多渠道日常订单监测"
    )

    # A3: Metric recommendations strictly grounded in authorized fields
    recs = recommend_metrics_for_source(store, source_id)
    rec_ids = {r.id for r in recs}
    assert "sum_amount_cents" in rec_ids
    assert "avg_amount_cents" in rec_ids
    assert any("count" in rid for rid in rec_ids)
    assert "distinct_customer_id" in rec_ids
    # Must not aggregate order_id as a sum or invent profit/refunds
    assert "sum_order_id" not in rec_ids
    assert not any("profit" in r.id or "利润" in r.label for r in recs)
    assert all(r.spec["disclose"] is False for r in recs)

    # Batch publish selected recommendations
    published_batch = publish_metric_batch(
        store, source_id, [r.spec for r in recs if r.selected]
    )
    assert len(published_batch) >= 3
    published_map = metrics(store, source_id)
    assert "sum_amount_cents" in published_map

    # A4: Clarification when asking for unconfigured profit concept
    window = WindowSpec(start=date(2025, 1, 1), end=date(2025, 1, 4))
    with pytest.raises(StudioError) as clarify_exc:
        run_unified_workbench_analysis(
            service, source_id, "2025-01-01 至 2025-01-03 净利润是多少？", window
        )
    assert clarify_exc.value.code == "clarification"

    # A4: Multi-metric NL analysis + interactive dashboard + grounded diagnosis
    sum_label = published_map["sum_amount_cents"][1].label
    cnt_id = next(k for k in published_map if k.endswith("_count"))
    cnt_label = published_map[cnt_id][1].label
    bundle = run_unified_workbench_analysis(
        service,
        source_id,
        f"分析{sum_label}与{cnt_label}的趋势，并按 channel 拆解给出经营诊断",
        window,
    )
    assert bundle["diagnosis"]["strategy_origin"] == "local_deterministic"
    assert bundle["diagnosis"]["report_status"] == "complete"
    assert "不能单独证明业务因果关系" in bundle["diagnosis"]["markdown"]

    # Reconcile exact numbers: 5000 + 3000 + 7000 + 10000 = 25000, count = 4
    kpi_values = {
        t["request"]["metric"]: t["result"]["rows"][0]["value"]
        for t in bundle["tasks"]
        if t["request"]["kind"] == "kpi"
    }
    assert kpi_values["sum_amount_cents"] == "25000"
    assert kpi_values[cnt_id] == "4"

    # Save and recompute BI dashboard on narrowed window [2025-01-01, 2025-01-02) -> 8000, 2
    from datapilot.studio.dashboard import DashboardSpec

    board_spec = DashboardSpec.model_validate(bundle["dashboard_spec"])
    ver = save_dashboard(store, board_spec, 0)
    assert ver == 1
    recomputed = service.dashboard(
        board_spec, window=WindowSpec(start=date(2025, 1, 1), end=date(2025, 1, 2))
    )
    kpi_comp = next(
        c for c in recomputed["components"] if c["data"]["metric"] == "sum_amount_cents"
    )
    assert kpi_comp["data"]["rows"][0]["value"] == "8000"

    # Export report to workspace and verify reload from fresh StudioStore instance
    exported = export_report_to_workspace(
        store, "orders_report", bundle["diagnosis"]["markdown"], bundle
    )
    assert Path(exported["markdown_path"]).is_file()
    assert "25,000" in Path(exported["markdown_path"]).read_text(encoding="utf-8")

    reloaded_store = StudioStore(ws_root)
    assert source_id in reloaded_store.sources()
    assert load_dashboard(reloaded_store, board_spec.id)[0] == 1


def test_streamlit_apptest_navigation_quickstart_and_model_settings(
    tmp_path, monkeypatch
):
    testing = pytest.importorskip("streamlit.testing.v1")
    ws_root = tmp_path / "ui_ws"
    monkeypatch.setenv("DATAPILOT_STUDIO_ROOT", str(ws_root))

    # Pre-seed a custom dataset via Quick Start helpers, then verify UI pages render and execute
    store = StudioStore(ws_root)
    fid = store.add(
        BytesIO(b"day,category,revenue\n2025-01-01,A,120\n2025-01-02,B,180\n"),
        "csv",
    )
    drafts = build_column_drafts(store.inspect(fid))
    spec = build_single_table_source_spec(
        source_id="custom_demo_ui",
        label="UI 测试业务表",
        table_name="sales",
        file_id=fid,
        grain="每日每类汇总",
        columns=drafts,
    )
    store.publish(spec, 0)
    save_source_context(
        store,
        "custom_demo_ui",
        business_context="UI 自动化测试",
        primary_time="sales.day",
        observed_start="2025-01-01",
        observed_end="2025-01-02",
    )
    recs = recommend_metrics_for_source(store, "custom_demo_ui")
    publish_metric_batch(store, "custom_demo_ui", [r.spec for r in recs if r.selected])

    app = testing.AppTest.from_file(str(APP), default_timeout=45).run()
    assert not app.exception

    # Navigate to Model Settings
    app.radio[0].set_value("Model Settings").run()
    assert not app.exception

    # Navigate to Quick Start
    app.radio[0].set_value("Quick Start").run()
    assert not app.exception

    # Navigate to AI Analyst and switch to custom dataset
    app.radio[0].set_value("AI Analyst").run()
    assert not app.exception
    app.selectbox[0].set_value("custom_demo_ui").run()
    assert not app.exception

    # Click "开始智能商业分析" on the unified custom workbench
    submit_btn = next(b for b in app.button if "智能商业分析" in b.label)
    submit_btn.click().run()
    assert not app.exception
    assert any("300" in m.value for m in app.metric)
