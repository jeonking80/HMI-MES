#!/usr/bin/env python3
"""Record a real live HMI-MES portfolio demo video using PostgreSQL 17, OPC UA, and Chromium.

Boots disposable PostgreSQL, real SimulatorController + encrypted OPC UA server,
real GatewayPump + CommandWorker + RunSummaryWorker, real FastAPI user/internal apps,
and real Chromium via Playwright. Produces an H.264 +faststart MP4 and chapter metadata.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _load_browser_helpers():
    spec = importlib.util.spec_from_file_location(
        "app_a_browser_helpers", ROOT / "scripts/check-app-a-browser.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _now() -> datetime:
    return datetime.now(UTC)


def _chromium_executable() -> str | None:
    configured = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
    if configured:
        return configured
    for candidate in ("/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome"):
        if Path(candidate).is_file():
            return candidate
    return None


@asynccontextmanager
async def _http_server(app, port: int):
    import uvicorn

    class _Server(uvicorn.Server):
        @contextmanager
        def capture_signals(self):
            yield

    server = _Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            access_log=False,
            log_level="critical",
            proxy_headers=False,
            lifespan="off",
        )
    )
    task = asyncio.create_task(server.serve())
    try:
        for _ in range(150):
            if server.started:
                break
            if task.done():
                task.result()
            await asyncio.sleep(0.02)
        if not server.started:
            raise RuntimeError(f"HTTP server failed to start on port {port}")
        yield
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, timeout=10)


async def _record(output_mp4: Path, frames_dir: Path | None, meta_path: Path | None) -> None:
    import httpx
    from alembic import command
    from playwright.async_api import async_playwright, expect

    from apps.api.alarm_consumer import ConfiguredClockPolicy
    from apps.api.alarm_coordinator import MixedAlarmChannel, MixedAlarmConsumerConfig
    from apps.api.alarm_lifecycle import AlarmRule
    from apps.api.alarm_qualification import TemperatureRuleConfig
    from apps.api.alarm_rules import PLCFaultRuleConfig
    from apps.api.alarm_runtime import (
        MixedRuleOperation,
        MixedRuleProvisioningConfig,
        configure_alarm_rules,
        start_alarm_runtime,
    )
    from apps.api.auth import UserAuth
    from apps.api.bootstrap import LINE_ID, bootstrap_reference_data
    from apps.api.database import create_database_engine, migration_config
    from apps.api.ingestion import IngestionService
    from apps.api.internal import InternalConfig, ServiceCredential, create_internal_app
    from apps.api.user_http import UserHTTPConfig, create_user_app
    from apps.api.web import mount_web
    from apps.gateway.buffer import GatewayBuffer
    from apps.gateway.commands import CommandTransport, CommandWorker
    from apps.gateway.http_client import IntakeClient, IntakeConfig
    from apps.gateway.opcua_client import GatewayOPCUAClient, GatewayOPCUAConfig
    from apps.gateway.settlement import RunSummaryTransport, RunSummaryWorker
    from apps.gateway.worker import GatewayPump
    from apps.simulator.certificates import (
        GATEWAY_URI,
        SERVER_URI,
        provision_development_certificates,
    )
    from apps.simulator.controller import SimulatorController
    from apps.simulator.field_channels import FieldChannels
    from apps.simulator.opcua_server import OPCUAServerConfig, SimulatorOPCUAServer
    from apps.simulator.plc import PLCInputs, RecoveryChecks
    from apps.simulator.process import ProcessConfig
    from apps.simulator.storage import SimulatorStorage
    from contracts.models import CommandRequest

    web_dist = ROOT / "apps/web/dist"
    if not (web_dist / "index.html").is_file():
        raise RuntimeError("apps/web/dist/index.html is missing; build the web bundle first")

    helpers = _load_browser_helpers()
    chapters: list[dict[str, object]] = []
    rec_start: float = 0.0

    def mark(label: str) -> None:
        elapsed = round(max(0.0, time.monotonic() - rec_start), 1) if rec_start else 0.0
        chapters.append({"time": elapsed, "label": label})
        print(f"[{elapsed:5.1f}s] {label}", flush=True)

    with tempfile.TemporaryDirectory(prefix="hmi-mes-demo-") as tmp:
        work = Path(tmp)
        video_dir = work / "video"
        video_dir.mkdir(parents=True, exist_ok=True)

        with helpers.disposable_postgres(work) as pg_url:
            engine = create_database_engine(pg_url)
            try:
                with engine.connect() as conn:
                    command.upgrade(migration_config(conn), "head")
                bootstrap_reference_data(engine)

                certs = work / "certs"
                provision_development_certificates(certs)
                sim_storage = SimulatorStorage(work / "simulator.sqlite3")
                controller = SimulatorController(
                    sim_storage,
                    now=_now(),
                    process_config=ProcessConfig(
                        stage_lengths_mm=(250, 250, 250),
                        ambient_temperature_c=150.0,
                        pattern=(
                            "GOOD",
                            "GOOD",
                            "GOOD",
                            "GOOD",
                            "GOOD",
                            "GOOD",
                            "GOOD",
                            "GOOD",
                            "GOOD",
                            "REJECT",
                        ),
                    ),
                )
                controller.recover(
                    now=_now(),
                    operator_id="demo-setup",
                    checks=RecoveryChecks(
                        outputs_stopped=True,
                        positions_verified=True,
                        storage_reconciled=True,
                        commands_reconciled=True,
                        operator_confirmed=True,
                    ),
                )
                controller.set_inputs(
                    PLCInputs(temperature_c=150.0),
                    now=_now(),
                    control_mode="REMOTE",
                    operation_mode="AUTO",
                )
                identity = sim_storage.identity
                queue = GatewayBuffer(work / "gateway.sqlite3", gateway_id="demo-gateway")
                generation = queue.capture_position[0]
                binding = {
                    "line_id": LINE_ID,
                    "source_id": identity.source_id,
                    "stream_id": identity.stream_id,
                }

                user_port = _free_port()
                internal_port = _free_port()
                opc_port = _free_port()
                origin = f"http://127.0.0.1:{user_port}"
                login_name = "operator"
                initial_pw = "InitialDemoPass123!"
                demo_pw = "DemoOperatorPass123!"

                auth = UserAuth(engine, allowed_origins={origin})
                auth.bootstrap_user(
                    login_name,
                    initial_pw,
                    roles={"operator", "production_manager", "equipment_admin"},
                )
                ch1 = auth.begin_login()
                boot_session = auth.login(
                    login_name,
                    initial_pw,
                    challenge_token=ch1.token,
                    csrf_token=ch1.csrf_token,
                    origin=origin,
                )
                api_session = auth.change_password(
                    boot_session.token,
                    demo_pw,
                    csrf_token=boot_session.csrf_token,
                    origin=origin,
                )

                base_service = IngestionService(engine)
                base_service.configure_source(
                    source_id=identity.source_id,
                    stream_id=identity.stream_id,
                    gateway_id=queue.gateway_id,
                    line_id=LINE_ID,
                    capture_generation=generation,
                    now=_now(),
                )

                token = secrets.token_urlsafe(32)
                secret_file = work / "intake-token"
                secret_file.write_text(token, encoding="utf-8")
                secret_file.chmod(0o600)
                credential = ServiceCredential.from_secret_file(
                    key_id="demo-intake",
                    gateway_id=queue.gateway_id,
                    source_id=identity.source_id,
                    stream_id=identity.stream_id,
                    secret_file=secret_file,
                    expires_at=_now() + timedelta(hours=1),
                )

                opc_server = SimulatorOPCUAServer(
                    controller,
                    OPCUAServerConfig(
                        endpoint=f"opc.tcp://127.0.0.1:{opc_port}/hmi-mes/",
                        application_uri=SERVER_URI,
                        server_certificate=certs / "server.der",
                        server_private_key=certs / "server.pem",
                        trusted_client_certificate=certs / "gateway.der",
                    ),
                )
                opc_server.field_channels = FieldChannels(sim_storage)
                opc_client = GatewayOPCUAClient(
                    GatewayOPCUAConfig(
                        endpoint=f"opc.tcp://127.0.0.1:{opc_port}/hmi-mes/",
                        application_uri=GATEWAY_URI,
                        client_certificate=certs / "gateway.der",
                        client_private_key=certs / "gateway.pem",
                        trusted_server_certificate=certs / "server.der",
                        server_application_uri=SERVER_URI,
                    )
                )

                async with AsyncExitStack() as stack:
                    user_app = create_user_app(
                        auth, UserHTTPConfig(origin=origin, allow_insecure_loopback=True)
                    )
                    mount_web(user_app, web_dist)
                    await stack.enter_async_context(_http_server(user_app, user_port))

                    boot_internal = create_internal_app(
                        base_service,
                        [credential],
                        config=InternalConfig(allow_insecure_loopback=True),
                    )
                    boot_port = _free_port()
                    await stack.enter_async_context(_http_server(boot_internal, boot_port))

                    await opc_server.start()
                    stack.push_async_callback(opc_server.stop)
                    heartbeat = 1
                    await opc_server.publish_snapshot(acquired_at=_now(), heartbeat=heartbeat)
                    await opc_client.connect()
                    stack.push_async_callback(opc_client.disconnect)

                    boot_intake = IntakeClient(
                        IntakeConfig(
                            f"http://127.0.0.1:{boot_port}", token, allow_loopback_http=True
                        )
                    )
                    stack.push_async_callback(boot_intake.close)
                    pump = GatewayPump(
                        identity.source_id,
                        identity.stream_id,
                        opc=opc_client,
                        buffer=queue,
                        intake=boot_intake,
                    )
                    await pump.capture_once()
                    assert await pump.deliver_once()

                    async with httpx.AsyncClient(trust_env=False) as client:
                        resp = await client.get(
                            f"http://127.0.0.1:{boot_port}/internal/v1/alarm-clock-context",
                            headers={"Authorization": f"Bearer {token}"},
                        )
                        resp.raise_for_status()
                        epoch = resp.json()["latest_capture"]["capture_time"]["clock_epoch"]

                    clock_policy = ConfiguredClockPolicy(
                        policy_id="demo-local-kernel",
                        policy_version="v1",
                        reference_id="same-kernel-utc",
                        method="CONFIGURED_API_REFERENCE",
                        guarantee_kind="SAME_HOST_SHARED_KERNEL_UTC",
                        guarantee_basis="Local demo processes share host kernel UTC clock.",
                        gateway_id=queue.gateway_id,
                        source_id=identity.source_id,
                        stream_id=identity.stream_id,
                        capture_generation=generation,
                        clock_epoch=epoch,
                        valid_from_api_utc=_now() - timedelta(seconds=10),
                        valid_until_api_utc=_now() + timedelta(minutes=20),
                        offset_lower_seconds=0.0,
                        offset_upper_seconds=0.0,
                    )
                    channels = (
                        MixedAlarmChannel(
                            asset_id="Line",
                            config=PLCFaultRuleConfig(
                                rule=AlarmRule(
                                    rule_id="demo-plc-fault", version="v1", severity="HIGH"
                                )
                            ),
                        ),
                        MixedAlarmChannel(
                            asset_id="Sealer",
                            config=TemperatureRuleConfig(
                                rule=AlarmRule(
                                    rule_id="demo-temperature", version="v1", severity="HIGH"
                                ),
                                setpoint_c=155.0,
                            ),
                        ),
                    )
                    configure_alarm_rules(
                        auth,
                        login=login_name,
                        password=demo_pw,
                        origin=origin,
                        config=MixedRuleProvisioningConfig(
                            kind="MIXED_ALARM_RULES",
                            **binding,
                            gateway_id=queue.gateway_id,
                            capture_generation=generation,
                            operations=tuple(
                                MixedRuleOperation(
                                    asset_id=c.asset_id,
                                    operation_id="install-" + c.asset_id,
                                    expected_version=None,
                                    config=c.config,
                                )
                                for c in channels
                            ),
                        ),
                    )
                    coordinator = start_alarm_runtime(
                        engine,
                        MixedAlarmConsumerConfig(
                            kind="MIXED_ALARM_RUNTIME",
                            **binding,
                            gateway_id=queue.gateway_id,
                            capture_generation=generation,
                            channels=channels,
                            clock_policy=clock_policy,
                        ),
                        args=SimpleNamespace(
                            gateway_id=queue.gateway_id,
                            source_id=identity.source_id,
                            stream_id=identity.stream_id,
                            capture_generation=generation,
                        ),
                    )
                    service = IngestionService(
                        engine, alarm_consumer=coordinator, trend_clock_policy=clock_policy
                    )
                    internal_app = create_internal_app(
                        service,
                        [credential],
                        config=InternalConfig(allow_insecure_loopback=True),
                    )
                    await stack.enter_async_context(_http_server(internal_app, internal_port))
                    intake_cfg = IntakeConfig(
                        f"http://127.0.0.1:{internal_port}", token, allow_loopback_http=True
                    )
                    intake = IntakeClient(intake_cfg)
                    cmd_transport = CommandTransport(intake_cfg)
                    settle_transport = RunSummaryTransport(intake_cfg)
                    stack.push_async_callback(intake.close)
                    stack.push_async_callback(cmd_transport.close)
                    stack.push_async_callback(settle_transport.close)

                    pump.intake = intake
                    cmd_worker = CommandWorker(opc_client, cmd_transport)
                    settle_worker = RunSummaryWorker(
                        opc_client,
                        settle_transport,
                        source_id=identity.source_id,
                        stream_id=identity.stream_id,
                    )

                    capture_lock = asyncio.Lock()

                    async def capture_once() -> None:
                        nonlocal heartbeat
                        async with capture_lock:
                            heartbeat += 1
                            await opc_server.publish_snapshot(
                                acquired_at=_now(), heartbeat=heartbeat
                            )
                            await pump.capture_once()
                            assert await pump.deliver_once()

                    # Register realistic item, recipe, and 2 work orders via user HTTP API
                    headers = {"Origin": origin, "X-CSRF-Token": api_session.csrf_token}
                    async with httpx.AsyncClient(
                        base_url=origin,
                        cookies={"hmi_session": api_session.token},
                        trust_env=False,
                    ) as api_client:
                        for path, payload in [
                            (
                                "/api/v1/items",
                                {
                                    "id": "ITEM-POUCH-500",
                                    "name": "파우치 500g",
                                    "unit": "EA",
                                    "enabled": True,
                                },
                            ),
                            (
                                "/api/v1/recipe-versions",
                                {
                                    "id": "RCP-PACK-v1",
                                    "recipe_id": "RCP-PACK",
                                    "version": "v1",
                                    "item_id": "ITEM-POUCH-500",
                                    "parameters": {
                                        "temperature_c": 150.0,
                                        "speed_m_per_min": 10.0,
                                        "air_pressure_bar": 5.5,
                                    },
                                },
                            ),
                            (
                                "/api/v1/work-orders",
                                {
                                    "id": "WO-20261216-001",
                                    "item_id": "ITEM-POUCH-500",
                                    "line_id": LINE_ID,
                                    "recipe_version_id": "RCP-PACK-v1",
                                    "target_quantity": 30,
                                    "planned_date": "2026-12-16",
                                },
                            ),
                            (
                                "/api/v1/work-orders/WO-20261216-001/release",
                                {
                                    "release_id": "rel-001",
                                    "expected_row_version": "1",
                                },
                            ),
                            (
                                "/api/v1/work-orders",
                                {
                                    "id": "WO-20261216-002",
                                    "item_id": "ITEM-POUCH-500",
                                    "line_id": LINE_ID,
                                    "recipe_version_id": "RCP-PACK-v1",
                                    "target_quantity": 50,
                                    "planned_date": "2026-12-16",
                                },
                            ),
                            (
                                "/api/v1/work-orders/WO-20261216-002/release",
                                {
                                    "release_id": "rel-002",
                                    "expected_row_version": "1",
                                },
                            ),
                        ]:
                            r = await api_client.post(path, headers=headers, json=payload)
                            if r.status_code != 200:
                                raise RuntimeError(
                                    f"Setup POST {path} failed: {r.status_code} {r.text}"
                                )

                        await capture_once()
                        bind_resp = await api_client.post(
                            "/api/v1/work-orders/WO-20261216-001/bind",
                            headers=headers,
                            json={
                                **binding,
                                "command_id": "demo-load-001",
                                "expected_work_order_version": "2",
                                "expected_control_version": str(controller.state.control_version),
                                "auto_end_at_target": False,
                            },
                        )
                        if bind_resp.status_code != 200:
                            raise RuntimeError(
                                f"Bind failed: {bind_resp.status_code} {bind_resp.text}"
                            )
                        execution_id = bind_resp.json()["execution_id"]
                        load_req = CommandRequest.model_validate(bind_resp.json()["load_request"])
                        assert (await opc_client.submit_command(load_req)).disposition == "ACCEPTED"
                        for _ in range(15):
                            controller.tick(now=_now())
                            if controller.get_result(load_req.command_id).status == "SUCCEEDED":
                                break
                        assert controller.get_result(load_req.command_id).status == "SUCCEEDED"

                        start_req = CommandRequest(
                            command_id="demo-start-001",
                            target_id="Line",
                            execution_id=execution_id,
                            requested_by=login_name,
                            requested_at=_now(),
                            expires_at=_now() + timedelta(seconds=10),
                            expected_control_version=controller.state.control_version,
                            command={"kind": "START", "args": {}},
                        )
                        assert (
                            await opc_client.submit_command(start_req)
                        ).disposition == "ACCEPTED"
                        for _ in range(15):
                            controller.tick(now=_now())
                            if controller.get_result(start_req.command_id).status == "SUCCEEDED":
                                break
                        assert controller.get_result(start_req.command_id).status == "SUCCEEDED"

                    # Pre-run 8 captures so initial trends/SPC have live points immediately
                    for _ in range(8):
                        for _ in range(3):
                            controller.tick(now=_now())
                        await capture_once()
                        await asyncio.sleep(0.15)

                    async def bg_loop() -> None:
                        tick = 0
                        while True:
                            controller.tick(now=_now())
                            if tick % 3 == 0:
                                await capture_once()
                                await cmd_worker.run_once()
                                await settle_worker.run_once()
                            tick += 1
                            await asyncio.sleep(0.1)

                    loop_task = asyncio.create_task(bg_loop())

                    async def stop_loop() -> None:
                        loop_task.cancel()
                        await asyncio.gather(loop_task, return_exceptions=True)

                    stack.push_async_callback(stop_loop)

                    # Start Playwright Chromium with video recording
                    playwright = await stack.enter_async_context(async_playwright())
                    browser = await playwright.chromium.launch(
                        executable_path=_chromium_executable(),
                        headless=True,
                        args=["--no-sandbox", "--disable-dev-shm-usage"],
                    )
                    stack.push_async_callback(browser.close)

                    context = await browser.new_context(
                        viewport={"width": 1280, "height": 720},
                        device_scale_factor=1,
                        record_video_dir=str(video_dir),
                        record_video_size={"width": 1280, "height": 720},
                    )
                    page = await context.new_page()
                    page.set_default_timeout(25_000)
                    rec_start = time.monotonic()

                    async def open_page(page_id: str) -> None:
                        btn = page.locator(f"#workspace-{page_id}")
                        if await btn.get_attribute("aria-current") != "page":
                            await btn.click()
                            await expect(btn).to_have_attribute("aria-current", "page")

                    # Scene 1: Login
                    mark("로그인 및 실시간 HMI 진입")
                    await page.goto(origin, wait_until="networkidle")
                    await asyncio.sleep(1.2)
                    await page.locator("#login").fill(login_name)
                    await asyncio.sleep(0.4)
                    await page.locator("#login-password").fill(demo_pw)
                    await asyncio.sleep(0.6)
                    await page.locator("#login-submit").click()
                    await page.locator("#current-login").wait_for()
                    await expect(page.locator("#line-state")).to_have_text("운전 중")

                    # Scene 2: Live Line Monitoring + Sealer Modal + 48-tag detail
                    mark("실시간 라인 모니터링 · OPC UA 48개 태그")
                    await asyncio.sleep(3.5)
                    if frames_dir is not None:
                        frames_dir.mkdir(parents=True, exist_ok=True)
                        await page.screenshot(path=str(frames_dir / "01-monitoring.png"))
                    await page.locator('[data-equipment="Sealer"] button.lc-zone').click()
                    await asyncio.sleep(2.5)
                    await page.keyboard.press("Escape")
                    await asyncio.sleep(0.8)
                    details = page.locator("#equipment-details")
                    await details.scroll_into_view_if_needed()
                    if await details.get_attribute("open") is None:
                        await details.locator("summary").click()
                    await asyncio.sleep(2.2)
                    await page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'})")
                    await asyncio.sleep(0.8)

                    # Scene 3: Operation Control — live setpoint change + PAUSE/START
                    mark("운전 제어 · 실링 온도 설정 변경 (150 → 155 ℃)")
                    await open_page("control")
                    await expect(page.locator("#command-PAUSE")).to_be_enabled()
                    await asyncio.sleep(1.5)
                    temp_input = page.locator("#setpoint-temperature")
                    await temp_input.scroll_into_view_if_needed()
                    await temp_input.fill("155")
                    await asyncio.sleep(1.2)
                    await page.locator("#command-SET_PARAMETERS").click()
                    await expect(page.locator("#command-status")).to_have_attribute(
                        "data-status", "SUCCEEDED", timeout=20_000
                    )
                    await asyncio.sleep(2.5)
                    if frames_dir is not None:
                        await page.screenshot(path=str(frames_dir / "02-control-setpoint.png"))
                    await page.locator("#command-acknowledge").click()
                    await asyncio.sleep(0.6)

                    # Pause and resume to demonstrate PLC command feedback
                    mark("일시 정지 및 재가동 · 원래 명령 ID 추적")
                    await page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'})")
                    await page.locator("#command-PAUSE").click()
                    await expect(page.locator("#command-status")).to_have_attribute(
                        "data-status", "SUCCEEDED", timeout=20_000
                    )
                    await expect(page.locator("#line-state")).to_have_text("일시 정지")
                    await asyncio.sleep(1.8)
                    await page.locator("#command-acknowledge").click()
                    await asyncio.sleep(0.5)
                    await page.locator("#command-START").click()
                    await expect(page.locator("#command-status")).to_have_attribute(
                        "data-status", "SUCCEEDED", timeout=20_000
                    )
                    await expect(page.locator("#line-state")).to_have_text("운전 중")
                    await asyncio.sleep(1.5)
                    await page.locator("#command-acknowledge").click()

                    # Scene 4: Real Temperature Alarm + Operator ACK
                    mark("알람 발생 및 작업자 확인(ACK)")
                    controller.set_inputs(
                        PLCInputs.model_validate(
                            controller.state.inputs.model_dump() | {"temperature_offset_c": 25.0}
                        ),
                        now=_now(),
                    )
                    await open_page("alarms")
                    asset_select = page.get_by_label("알람 대상", exact=True)
                    range_select = page.get_by_label("조회 범위", exact=True)
                    await asset_select.select_option("Sealer")
                    await range_select.select_option("all")

                    deadline = time.monotonic() + 25
                    alarm_clicked = False
                    while time.monotonic() < deadline:
                        active_loc = page.locator('[data-alarm-status="ACTIVE_UNACKNOWLEDGED"]')
                        if await active_loc.count() > 0:
                            await active_loc.first.locator("button").click()
                            alarm_clicked = True
                            break
                        await asyncio.sleep(0.8)
                        await range_select.select_option("attention")
                        await range_select.select_option("all")
                    if not alarm_clicked:
                        raise RuntimeError("Demo temperature alarm did not appear in time")

                    await asyncio.sleep(1.8)
                    await expect(page.locator("#alarm-acknowledge")).to_be_enabled()
                    await page.locator("#alarm-acknowledge").click()
                    await expect(page.locator("#alarm-action-phase")).to_have_attribute(
                        "data-phase", "CONFIRMED", timeout=15_000
                    )
                    await expect(page.locator(".alarm-facts").first).to_contain_text(login_name)
                    await asyncio.sleep(2.2)
                    if frames_dir is not None:
                        await page.screenshot(path=str(frames_dir / "03-alarms-ack.png"))
                    controller.set_inputs(
                        PLCInputs.model_validate(
                            controller.state.inputs.model_dump() | {"temperature_offset_c": 0.0}
                        ),
                        now=_now(),
                    )

                    # Scene 5: Graceful END_RUN & Final Settlement
                    mark("작업 정상 종료 및 설비 최종 정산(SETTLED)")
                    await open_page("control")
                    await asyncio.sleep(1.8)
                    await expect(page.locator("#command-END_RUN")).to_be_enabled()
                    await page.locator("#command-END_RUN").click()
                    await asyncio.sleep(0.5)
                    await expect(page.locator("#command-END_RUN-confirm")).to_be_enabled()
                    await page.locator("#command-END_RUN-confirm").click()
                    await expect(page.locator("#command-status")).to_have_attribute(
                        "data-status", "SUCCEEDED", timeout=25_000
                    )
                    await asyncio.sleep(4.0)

                    # Scene 6: MES Analytics & Work Orders Walkthrough
                    mark("작업지시 · 트렌드 · 실적 보고서 · 대시보드 · SPC")
                    await open_page("orders")
                    await asyncio.sleep(2.5)

                    await open_page("trends")
                    await page.locator('[data-page="trends"] .chart svg').first.wait_for(
                        timeout=15_000
                    )
                    await asyncio.sleep(3.5)

                    await open_page("reports")
                    await page.locator(
                        '[data-page="reports"] .data-table .link-button'
                    ).first.wait_for(timeout=15_000)
                    await page.locator(
                        '[data-page="reports"] .data-table .link-button'
                    ).first.click()
                    await page.locator(".timeline-segment").first.wait_for(timeout=15_000)
                    await asyncio.sleep(3.5)
                    if frames_dir is not None:
                        await page.screenshot(path=str(frames_dir / "04-reports-detail.png"))

                    await open_page("dashboard")
                    await page.locator('[data-page="dashboard"] .kpi-grid').first.wait_for(
                        timeout=15_000
                    )
                    await asyncio.sleep(3.2)

                    await open_page("spc")
                    await page.locator('[data-page="spc"] .kpi-grid').first.wait_for(timeout=15_000)
                    await asyncio.sleep(3.2)

                    total_duration = round(time.monotonic() - rec_start, 1)
                    video = page.video
                    await context.close()
                    raw_video = Path(await video.path())

                    output_mp4.parent.mkdir(parents=True, exist_ok=True)
                    subprocess.run(
                        [
                            "ffmpeg",
                            "-y",
                            "-i",
                            str(raw_video),
                            "-c:v",
                            "libx264",
                            "-profile:v",
                            "high",
                            "-level",
                            "4.0",
                            "-pix_fmt",
                            "yuv420p",
                            "-r",
                            "24",
                            "-crf",
                            "23",
                            "-preset",
                            "medium",
                            "-movflags",
                            "+faststart",
                            str(output_mp4),
                        ],
                        check=True,
                    )
                    size_bytes = output_mp4.stat().st_size
                    meta = {
                        "recorded_at": datetime.now(UTC).isoformat(),
                        "duration_seconds": total_duration,
                        "size_bytes": size_bytes,
                        "resolution": "1280x720",
                        "chapters": chapters,
                    }
                    if meta_path is not None:
                        meta_path.parent.mkdir(parents=True, exist_ok=True)
                        meta_path.write_text(
                            json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8",
                        )
                    mb = size_bytes / 1_000_000
                    print(
                        f"Demo video saved: {output_mp4} ({mb:.2f} MB, {total_duration}s)",
                        flush=True,
                    )
            finally:
                engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Record a live HMI-MES demo video.")
    parser.add_argument("--output", required=True, type=Path, help="Output MP4 path")
    parser.add_argument("--frames-dir", type=Path, default=None, help="Optional keyframe PNG dir")
    parser.add_argument("--meta", type=Path, default=None, help="Optional metadata JSON path")
    args = parser.parse_args()
    asyncio.run(_record(args.output, args.frames_dir, args.meta))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
