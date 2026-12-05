"""开发联调种子数据（仅本地开发用；生产不执行）。

生成：管理员（若不存在）、正式故障库示例、待审核 AI 记录、搜索日志、客户端版本、
一份已发布离线库版本。配合 backend/run_dev.ps1 做 admin-web 真实联调。
"""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.security import hash_password
from app.core.utils import normalize_code, utcnow
from app.db.models import (
    AIFallbackRecord,
    AdminUser,
    ClientVersion,
    FaultCard,
    OfflineLibraryVersion,
    SearchLog,
)
from app.db.session import init_db, make_engine, make_sessionmaker
from app.services.fault_service import build_search_text
from app.services.offline_service import OfflineService


def _make_card(brand: str, model: str, code: str, title: str, summary: str, steps: list[str]) -> FaultCard:
    card = FaultCard(
        brand=brand,
        model=model,
        code=code,
        code_key=normalize_code(code),
        title=title,
        fault_summary=summary,
        causes=["连接器松动", "部件老化"],
        steps=steps,
        parts=[{"name": "定影组件", "part_no": "", "note": "按机型核对，未确认前勿下单"}],
        safety_notes=["高温部件，操作前断电冷却"],
        source="manual",
        review_status="published",
        confidence=0.9,
        created_by="dev-seed",
        updated_by="dev-seed",
    )
    card.search_text = build_search_text(
        brand=card.brand,
        model=card.model,
        code=card.code,
        code_key=card.code_key,
        title=card.title,
        fault_summary=card.fault_summary,
        causes=card.causes,
        steps=card.steps,
        parts=card.parts,
        safety_notes=card.safety_notes,
    )
    return card


AI_PAYLOADS = [
    {
        "title": "59 定影器温度异常",
        "fault_summary": "代码 59 表示定影器温度异常，请检查定影组件连接与热敏电阻状态。",
        "causes": ["定影器连接器松动", "热敏电阻脏污"],
        "steps": ["断电并等待定影器冷却", "检查定影器连接器是否松动", "清洁热敏电阻后重启测试"],
        "parts": [{"name": "定影组件", "part_no": "", "note": "按机型核对，未确认前勿下单"}],
        "safety_notes": ["定影器高温，操作前断电冷却"],
        "confidence": 0.62,
    },
    {
        "title": "E001 定影单元异常",
        "fault_summary": "E001 表示定影单元温度异常，请检查定影组件供电与连接器。",
        "causes": ["定影单元供电异常", "连接器接触不良"],
        "steps": ["断电重启", "检查定影单元连接器", "更换定影组件后测试"],
        "parts": [{"name": "定影单元", "part_no": "", "note": "按机型核对"}],
        "safety_notes": ["断电操作，避免烫伤"],
        "confidence": 0.58,
    },
    {
        "title": "卡纸 / 进纸异常",
        "fault_summary": "进纸异常多与搓纸轮磨损、纸路异物或进纸传感器有关，请逐项排查。",
        "causes": ["搓纸轮磨损", "纸路有异物"],
        "steps": ["取出卡纸并清理纸路", "清洁搓纸轮", "检查进纸传感器"],
        "parts": [{"name": "搓纸轮", "part_no": "", "note": "磨损严重时更换"}],
        "safety_notes": [],
        "confidence": 0.55,
    },
]


async def seed() -> None:
    settings = get_settings()
    engine = make_engine(settings)
    await init_db(engine)
    sessionmaker = make_sessionmaker(engine)
    offline = OfflineService(settings)

    async with sessionmaker() as db:
        # 管理员
        admin = (
            await db.execute(select(AdminUser).where(AdminUser.username == settings.ADMIN_BOOTSTRAP_USERNAME))
        ).scalar_one_or_none()
        if admin is None and settings.ADMIN_BOOTSTRAP_PASSWORD:
            password_hash, salt, iterations = hash_password(
                settings.ADMIN_BOOTSTRAP_PASSWORD, iterations=settings.ADMIN_PBKDF2_ITERATIONS
            )
            db.add(
                AdminUser(
                    username=settings.ADMIN_BOOTSTRAP_USERNAME,
                    display_name="系统管理员",
                    password_hash=password_hash,
                    salt=salt,
                    iterations=iterations,
                    role="admin",
                    status="active",
                )
            )
            print(f"[seed] 创建管理员 {settings.ADMIN_BOOTSTRAP_USERNAME}")
        await db.commit()

        existing_cards = int((await db.execute(select(func.count()).select_from(FaultCard))).scalar_one() or 0)
        if existing_cards == 0:
            db.add_all(
                [
                    _make_card(
                        "惠普", "M706", "59", "59 定影器故障",
                        "代码 59 表示定影器温度异常，请检查定影组件连接器与热敏电阻。",
                        ["断电并等待定影器冷却", "检查定影器连接器是否松动", "清洁热敏电阻后重启测试"],
                    ),
                    _make_card(
                        "佳能", "MF113w", "E001", "E001 定影单元异常",
                        "E001 表示定影单元温度异常，请检查定影组件与供电。",
                        ["断电重启", "检查定影单元连接器", "更换定影组件后测试"],
                    ),
                    _make_card(
                        "兄弟", "7080", "E002", "E002 进纸异常",
                        "E002 多为进纸/搓纸部件异常，请检查搓纸轮与纸路。",
                        ["取出卡纸", "清洁搓纸轮", "检查进纸传感器"],
                    ),
                    _make_card(
                        "爱普生", "L3153", "E-01", "E-01 扫描头错误",
                        "E-01 与扫描头/排线相关，请检查扫描组件连接。",
                        ["断电重启", "检查扫描头排线", "清洁扫描玻璃"],
                    ),
                    _make_card(
                        "惠普", "M1136", "定影拆装", "M1136 定影器拆装",
                        "定影器拆卸与安装步骤，注意高温与螺丝位置。",
                        ["断电冷却", "拆卸左盖与右盖", "断开连接器并取下定影器", "按相反顺序安装"],
                    ),
                ]
            )
            await db.commit()
            print("[seed] 写入 5 条正式故障卡")

        # 待审核 AI 记录
        pending_count = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(AIFallbackRecord)
                    .where(AIFallbackRecord.status == "pending")
                )
            ).scalar_one()
            or 0
        )
        if pending_count == 0:
            for index, (query, brand, model, code) in enumerate(
                [
                    ("惠普 M706 报 59", "惠普", "M706", "59"),
                    ("佳能 MF113w 报 E001", "佳能", "MF113w", "E001"),
                    ("兄弟 7080 卡纸", "兄弟", "7080", ""),
                ]
            ):
                db.add(
                    AIFallbackRecord(
                        request_query=query,
                        normalized_query=query.casefold(),
                        brand=brand,
                        model=model,
                        code=code,
                        model_name="dev-demo-model",
                        provider="openai-compatible",
                        raw_response={"demo": True},
                        payload=AI_PAYLOADS[index],
                        validation_warnings=[],
                        latency_ms=800 + index * 120,
                        prompt_tokens=300,
                        completion_tokens=200,
                        status="pending",
                        source="ai",
                        created_at=utcnow() - timedelta(hours=index + 1),
                    )
                )
            await db.commit()
            print("[seed] 写入 3 条待审核 AI 记录")

        # 搜索日志（监控面板）
        log_count = int((await db.execute(select(func.count()).select_from(SearchLog))).scalar_one() or 0)
        if log_count == 0:
            now = utcnow()
            samples = [
                ("惠普 M706 报 59", "database", "pg_fault", True, 120, False, False),
                ("惠普 M706 报 59", "cache", "pg_fault", True, 8, True, False),
                ("佳能 MF113w 报 E001", "ai_fallback", "ai_primary", True, 1800, False, True),
                ("兄弟 7080 卡纸", "database", "legacy", True, 3200, False, False),
                # 口径：AI 降级「暂无相关资料」属于正常完成，success=True，由 ai_ok/source 表达
                ("爱普生 L3153 报 E-01", "ai_failed", "ai_failed", True, 15000, False, True),
                ("定影拆装步骤", "database", "legacy", True, 900, False, False),
                ("m1136 定影拆装", "cache", "legacy", True, 6, True, False),
            ]
            for day_offset in range(0, 7):
                for index, (query, source, detail, success, elapsed, cached, ai_attempted) in enumerate(samples):
                    if day_offset > 0 and index % 3 != 0:
                        continue
                    db.add(
                        SearchLog(
                            request_id=f"req_seed_{day_offset}_{index}",
                            device_id=f"dev-seed-{index % 4}",
                            username="",
                            query=query,
                            normalized_query=query.casefold(),
                            brand=query.split(" ")[0],
                            model="",
                            code="",
                            source=source,
                            source_detail=detail,
                            success=success,
                            elapsed_ms=elapsed,
                            cached=cached,
                            throttled=False,
                            throttle_reason="",
                            ai_attempted=ai_attempted,
                            ai_ok=source == "ai_fallback",
                            ai_error="AI 请求超时" if source == "ai_failed" else "",
                            app_version="2.0.0",
                            offline_version="",
                            platform="android",
                            client_ip="127.0.0.1",
                            created_at=now - timedelta(days=day_offset, minutes=index * 7),
                        )
                    )
            await db.commit()
            print("[seed] 写入搜索日志样本（近 7 天）")

        # 客户端版本
        client_count = int(
            (await db.execute(select(func.count()).select_from(ClientVersion))).scalar_one() or 0
        )
        if client_count == 0:
            now = utcnow()
            for index in range(6):
                db.add(
                    ClientVersion(
                        device_id=f"dev-seed-{index}",
                        app_version="2.0.0" if index < 4 else "1.7.0",
                        offline_version="" if index == 5 else "pending",
                        platform="android",
                        first_seen=now - timedelta(days=index + 1),
                        last_seen=now - timedelta(minutes=index * 3),
                        report_count=index + 1,
                        last_ip="127.0.0.1",
                    )
                )
            await db.commit()
            print("[seed] 写入客户端版本样本")

        # 离线库版本（已有已发布版本则跳过）
        published = (
            await db.execute(
                select(OfflineLibraryVersion).where(OfflineLibraryVersion.status == "published")
            )
        ).scalar_one_or_none()
        if published is None:
            version = await offline.build(db, notes="dev seed 首版", created_by="dev-seed")
            await db.commit()
            await offline.publish(db, version.id)
            await db.commit()
            # 回填客户端离线版本
            clients = (await db.execute(select(ClientVersion))).scalars().all()
            for client in clients:
                client.offline_version = version.version
            await db.commit()
            print(f"[seed] 构建并发布离线库版本 {version.version}")

    await engine.dispose()
    print("[seed] 完成。管理员账号：%s / 密码见 run_dev.ps1" % settings.ADMIN_BOOTSTRAP_USERNAME)


if __name__ == "__main__":
    asyncio.run(seed())
