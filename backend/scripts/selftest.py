"""后端自检：不依赖网络、不依赖 pytest，直接跑关键回归，失败非 0 退出。

为什么要有它
------------
历史上出过两类「跑得起来但结果是错的」故障，都靠人工发现：

1. **重构漏删变量** → 线上每轮抓取抛 NameError（`"notes": notes`，2026-11-06）。
   pyflakes 查不出来（它不跟踪局部作用域的运行时可达性），只有真跑一轮才炸。
2. **鉴权改造后行为漂移** → 5 个域的 cookie 名/状态码各不相同。

用法::

    cd backend
    LOTTERY_DB_DIR=/tmp/lottery_selftest .venv/bin/python scripts/selftest.py

退出码：0 全过；1 有失败（**每项失败都会打印原因**，不做"测不到就跳过"）。
"""
from __future__ import annotations

import asyncio
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

# 允许 `python scripts/selftest.py` 直接跑（把 backend/ 放进 sys.path）
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# 🔴 强制隔离到**每次运行都全新**的临时库目录：绝不碰 /data/lottery。
# 旧实现用 setdefault —— 若环境里已有 LOTTERY_DB_DIR=/data/lottery，就不覆盖，
# selftest 会直接改生产口令/写生产库，是致命误操作。
# 这里无条件覆盖，并注册 atexit 清理，保证「每次进程运行 = 全新空库 + 跑完即删」，
# 从根本上解决连跑两次状态残留导致的不幂等。
_SELFTEST_DB_DIR = tempfile.mkdtemp(prefix="lottery-selftest-")
os.environ["LOTTERY_DB_DIR"] = _SELFTEST_DB_DIR
atexit.register(lambda: shutil.rmtree(_SELFTEST_DB_DIR, ignore_errors=True))

FAILED: list[str] = []
PASSED: list[str] = []


def check(name: str, fn) -> None:
    try:
        fn()
    except Exception as e:  # noqa: BLE001 —— 自检就该把所有异常都当成失败
        FAILED.append(f"{name}: {type(e).__name__}: {e}")
        print(f"  ✗ {name} —— {type(e).__name__}: {e}")
    else:
        PASSED.append(name)
        print(f"  ✓ {name}")


# ---------------------------------------------------------------- 用例


def case_imports() -> None:
    """所有域都能 import（语法/循环依赖/模块级 NameError 一次暴露）。"""
    import importlib

    for name in ("lottery", "hanzi", "babysong", "story", "trigger", "smzdm",
                 "stats", "access", "ctshare", "dsh", "dsh_qa_mode"):
        importlib.import_module(f"app.{name}.router")
    importlib.import_module("app.main")


def case_routes_registered() -> None:
    from app.main import app

    paths = set(app.openapi()["paths"])
    required = {
        "/api/health", "/api/v1/lotteries", "/api/hanzi/list", "/api/babysong/list",
        "/api/story/list", "/api/trigger/tasks", "/api/deals/list", "/api/stats/visit",
        "/api/access/summary", "/api/ct/exams",
        "/api/dsh/releases",
        "/api/dsh-qa-mode/overview",
    }
    missing = required - paths
    assert not missing, f"路由丢失: {sorted(missing)}"


def case_guard_401() -> None:
    """私有接口在无 cookie 时必须 401（不是 200/500）。"""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        for path in ("/api/trigger/tasks", "/api/story/admin/stories",
                     "/api/babysong/admin/downloads", "/api/access/summary",
                     "/api/deals/admin/config", "/api/ct/exams",
                     "/api/dsh/admin/config"):
            r = c.get(path)
            assert r.status_code == 401, f"{path} 应 401，实际 {r.status_code}"


def case_auth_roundtrip() -> None:
    """密码门：错密码 401 / 对密码 200 + cookie / session 有效 / logout 失效。"""
    from fastapi.testclient import TestClient

    from app.common import password, security
    from app.main import app

    pw = "selftest-pass"
    password.set_password(pw)
    security.reset_failures()

    with TestClient(app, base_url="https://selftest") as c:
        assert c.post("/api/trigger/auth", json={"password": "wrong"}).status_code == 401
        security.reset_failures()
        r = c.post("/api/trigger/auth", json={"password": pw})
        assert r.status_code == 200, r.text
        assert c.get("/api/trigger/session").json()["valid"] is True
        assert c.post("/api/trigger/logout").status_code == 200
        assert c.get("/api/trigger/session").json()["valid"] is False


def case_smzdm_round() -> None:
    """smzdm 单轮抓取跑得通（2026-11-06 `"notes": notes` 事故的回归守卫）。"""
    from app.smzdm import scheduler, store
    from app.smzdm.crawler import Deal

    async def fake_fetch_round(**kwargs):
        return [
            Deal(
                id=990001, title="[自检] 罗技 MX Master 3S 鼠标 历史低价",
                url="https://www.smzdm.com/p/990001/", price="399", mall="京东",
                cate1="电脑数码", cate2="鼠标", tags="34天新低",
                worth=120, unworth=3, fav=88, cmt=12, hhmm="10:05",
                discount=43, reporter="selftest", feed_tags="历史低价", source="tag",
            )
        ], []

    store.init()
    scheduler.crawler.fetch_round = fake_fetch_round
    res = asyncio.run(scheduler.run_round(manual=True))
    assert isinstance(res, dict), res
    assert res.get("parsed") == 1, f"parsed 应为 1，实际 {res.get('parsed')}"
    for k in ("pages", "added", "picked", "banned", "errors", "elapsed_ms", "at"):
        assert k in res, f"返回体缺字段 {k}"
    assert "notes" not in res, "notes 字段已废弃，不该再出现"


def case_stats_visit() -> None:
    """访问统计：同一访客重复上报只加人次，不重复加人数。"""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        a = c.post("/api/stats/visit", params={"visitor_id": "selftest-a"}).json()
        b = c.post("/api/stats/visit", params={"visitor_id": "selftest-a"}).json()
        d = c.post("/api/stats/visit", params={"visitor_id": "selftest-b"}).json()
    assert b["total"] == a["total"] + 1, f"人次未递增: {a} -> {b}"
    assert b["visitors"] == a["visitors"], f"同一访客被计了两次人数: {a} -> {b}"
    assert d["visitors"] == a["visitors"] + 1, f"新访客未计人数: {a} -> {d}"


def case_password_lockout() -> None:
    """连续失败到阈值后必须进入 429 锁定，成功后解锁。"""
    from app.common import password, security

    password.set_password("selftest-lock")
    security.reset_failures()
    for _ in range(security.FAIL_THRESHOLD + 1):
        ok, _msg, status = security.verify_password("bad")
        assert not ok
    assert status == 429, f"连续失败后应 429，实际 {status}"
    security.reset_failures()
    ok, _msg, status = security.verify_password("selftest-lock")
    assert ok and status == 200, f"解锁后正确密码应通过，实际 {status}"


def case_ct_share_roundtrip() -> None:
    """CT 分享：独立口令 + 结构化记录只读 + 未登录 401 + 登录后可取 + 管理通道隔离。"""
    from fastapi.testclient import TestClient

    from app.common import admin, password as password_store, security
    from app.ctshare import config as ct_config
    from app.ctshare import store as ct_store
    from app.main import app

    share_pw = "ct-selftest-share"
    site_pw = "ct-selftest-site"
    ct_store.init()
    password_store.set_password_in(ct_config.DB_PATH, share_pw)
    password_store.set_password(site_pw)
    ct_store.reset_failures()
    security.reset_failures()

    exam = ct_store.create_exam({
        "exam_time": "2026-11-13 10:00:00", "project": "自检 CT",
        "link_label": "自检影像", "link_url": "https://example.com/x",
        "link_text": "", "note": "自检备注",
    })
    photo_bytes = b"\xff\xd8\xff\xe0" + b"SELFTEST-JPEG"  # 假 JPEG 头，只测链路
    photo = ct_store.add_photo(exam["id"], photo_bytes, ".jpg", "自检照片")

    with TestClient(app, base_url="https://selftest") as c:
        # 未登录：读取接口必须 401（照片也不能裸取）
        for path in ("/api/ct/exams", f"/api/ct/photo/{photo['filename']}",
                     "/api/ct/admin/exams"):
            r = c.get(path)
            assert r.status_code == 401, f"{path} 应 401，实际 {r.status_code}"

        # 错分享口令 401
        r = c.post("/api/ct/auth", json={"password": "wrong"})
        assert r.status_code == 401, f"错口令应 401，实际 {r.status_code}"
        ct_store.reset_failures()
        # 对口令 200 + 会话有效
        r = c.post("/api/ct/auth", json={"password": share_pw})
        assert r.status_code == 200, r.text
        assert c.get("/api/ct/session").json()["valid"] is True

        # 只读：能取记录与照片
        data = c.get("/api/ct/exams").json()
        assert data["total"] == 1, data
        item = data["items"][0]
        assert item["project"] == "自检 CT" and item["note"] == "自检备注", item
        assert item["link_url"] == "https://example.com/x", item
        assert item["photos"][0]["caption"] == "自检照片", item
        # ⚠️ 照片归属必须显式带 exam_id：曾经清理脚本拿不到归属、按数组位置删，
        #    误删了另一次检查的真实照片。有这个字段才能精确按归属操作。
        assert item["photos"][0]["exam_id"] == exam["id"], \
            f"照片 exam_id 丢失或错配：{item['photos'][0]}"
        pr = c.get(item["photos"][0]["url"])
        assert pr.status_code == 200 and pr.content == photo_bytes, "照片字节不一致"

        # ⚠️ 关键：分享会话**不能**写（管理接口仍 401）
        assert c.post("/api/ct/admin/exams", json={"project": "越权写入"}).status_code == 401
        assert c.delete(f"/api/ct/admin/exams/{exam['id']}").status_code == 401

        # 退出后会话失效
        assert c.post("/api/ct/logout").status_code == 200
        assert c.get("/api/ct/session").json()["valid"] is False

        # 管理通道：全站操作密码 → 可增删改查
        r = c.post("/api/ct/admin/auth", json={"password": site_pw})
        assert r.status_code == 200, r.text
        assert c.get("/api/ct/admin/session").json()["valid"] is True
        created = c.post("/api/ct/admin/exams", json={"exam_time": "2027-01-01", "project": "新增"})
        assert created.status_code == 200, created.text
        new_id = created.json()["id"]
        assert c.get("/api/ct/admin/exams").json()["total"] == 2
        assert c.put(f"/api/ct/admin/exams/{new_id}", json={"project": "改过"}).json()["project"] == "改过"
        assert c.delete(f"/api/ct/admin/exams/{new_id}").json()["removed"] is True
        assert c.post("/api/ct/admin/exams/reorder", json={"ids": [exam["id"]]}).status_code == 200
        assert c.post("/api/ct/admin/logout").status_code == 200
        assert c.get("/api/ct/admin/session").json()["valid"] is False


def case_ct_insert_by_time() -> None:
    """新增检查按 exam_time 插到对应位置（不是一律追加到末尾），手动调序仍有效。"""
    from app.ctshare import store as ct_store

    ct_store.init()
    # 清空本用例自己的数据（selftest 用全新临时库，这里只防同进程用例互相干扰）
    for e in ct_store.list_exams():
        ct_store.delete_exam(e["id"])

    made = {p: ct_store.create_exam({"exam_time": t, "project": p})["id"] for t, p in (
        ("2023-05-27 10:15:26", "中年"),
        ("2026-11-10 18:56:38", "最新"),
        ("2020-06-24 15:46:54", "最早"),
    )}
    order = [e["project"] for e in ct_store.list_exams()]
    assert order == ["最早", "中年", "最新"], f"首次插入顺序错: {order}"

    # 补录一份 2024 的：必须插到「中年」和「最新」之间
    ct_store.create_exam({"exam_time": "2024-03-21 08:23:18", "project": "补录"})
    order = [e["project"] for e in ct_store.list_exams()]
    assert order == ["最早", "中年", "补录", "最新"], f"补录未按时间插位: {order}"

    # 空时间：排末尾；同日不同时刻：时刻晚的排后面
    ct_store.create_exam({"exam_time": "", "project": "无时间"})
    ct_store.create_exam({"exam_time": "2024-03-21", "project": "同日早些"})
    order = [e["project"] for e in ct_store.list_exams()]
    assert order == ["最早", "中年", "同日早些", "补录", "最新", "无时间"], f"边界排序错: {order}"

    # 手动上移/下移（reorder）仍能覆盖时间顺序
    ids = [e["id"] for e in ct_store.list_exams()]
    ct_store.reorder_exams([ids[-1]] + ids[:-1])  # 无时间那条挪到最前
    order = [e["project"] for e in ct_store.list_exams()]
    assert order[0] == "无时间", f"手动调序失效: {order}"

    # sort_order 必须是 1..N 连续整数（前端「第 N 次」直接按下标显示）
    orders = [e["sort_order"] for e in ct_store.list_exams()]
    assert orders == list(range(1, len(orders) + 1)), f"sort_order 不连续: {orders}"

    # 删掉中间一条后，剩下的也必须压回 1..N —— 否则线上库会留空洞，
    # 且「MAX+1」越滚越大（2026-11-29 在真实库上验证时踩到）
    middle = [e for e in ct_store.list_exams()][2]
    ct_store.delete_exam(middle["id"])
    orders = [e["sort_order"] for e in ct_store.list_exams()]
    assert orders == list(range(1, len(orders) + 1)), f"删后 sort_order 有空洞: {orders}"

    for e in ct_store.list_exams():
        ct_store.delete_exam(e["id"])


def case_ct_password_isolated() -> None:
    """CT 分享口令必须与全站操作密码**互相独立**（改一个不影响另一个）。"""
    from app.common import password as password_store
    from app.ctshare import config as ct_config

    site_pw = "selftest-site-pw"
    ct_pw = "selftest-ct-pw"
    password_store.set_password(site_pw)
    password_store.set_password_in(ct_config.DB_PATH, ct_pw)

    assert password_store.verify(site_pw), "全站口令应校验通过"
    assert password_store.verify_in(ct_config.DB_PATH, ct_pw), "分享口令应校验通过"
    assert not password_store.verify_in(ct_config.DB_PATH, site_pw), \
        "分享口令库不应接受全站操作密码"
    assert not password_store.verify(ct_pw), "全站口令库不应接受分享口令"


def case_ct_photo_upload() -> None:
    """照片上传：MIME 白名单 / 体积上限 / raw body 落盘 / 路径穿越防护 / 归属不错位。"""
    from fastapi.testclient import TestClient

    from app.common import password as password_store, security
    from app.ctshare import config as ct_config
    from app.ctshare import store as ct_store
    from app.main import app

    site_pw = "ct-photo-pw"
    password_store.set_password(site_pw)
    security.reset_failures()
    ct_store.init()
    ex = ct_store.create_exam({"exam_time": "2026-01-01", "project": "上传自检"})
    body = b"\x89PNG\r\n\x1a\n" + b"FAKE-PNG-DATA"

    with TestClient(app, base_url="https://selftest") as c:
        assert c.post("/api/ct/admin/auth", json={"password": site_pw}).status_code == 200
        r = c.post(f"/api/ct/admin/photo?exam_id={ex['id']}&caption=测试图",
                   content=body, headers={"Content-Type": "image/png"})
        assert r.status_code == 200, r.text
        url = r.json()["url"]
        got = c.get(url)
        assert got.status_code == 200 and got.content == body, "上传后取回字节不一致"
        assert got.headers["content-type"].startswith("image/png")
        # 非法 MIME → 415
        bad = c.post(f"/api/ct/admin/photo?exam_id={ex['id']}",
                     content=body, headers={"Content-Type": "text/plain"})
        assert bad.status_code == 415, f"非法 MIME 应 415，实际 {bad.status_code}"
        # 路径穿越 → 404（且不能读到库文件）
        traversal = c.get("/api/ct/photo/..%2F..%2Fctshare.db")
        assert traversal.status_code in (404, 422), traversal.status_code
        # 删除照片：文件也跟着删
        pid = r.json()["id"]
        assert c.delete(f"/api/ct/admin/photo/{pid}").json()["removed"] is True
        assert c.get(url).status_code == 404, "删后仍能取到照片"

        # ⚠️ 归属不错位：新建第 2 次检查并传一张图，删掉它不能碰到第 1 次检查的图
        ex2 = ct_store.create_exam({"exam_time": "2026-02-02", "project": "归属自检"})
        r2 = c.post(f"/api/ct/admin/photo?exam_id={ex2['id']}",
                    content=body, headers={"Content-Type": "image/png"})
        assert r2.status_code == 200, r2.text
        listed = c.get("/api/ct/admin/photos").json()["items"]
        by_exam = {}
        for p in listed:
            by_exam.setdefault(p["exam_id"], []).append(p)
        assert len(by_exam.get(ex2["id"], [])) == 1, f"第 2 次检查照片归属错：{listed}"
        assert r2.json()["exam_id"] == ex2["id"], "上传响应缺 exam_id"
        assert c.delete(f"/api/ct/admin/photo/{r2.json()['id']}").json()["removed"] is True
        after = c.get("/api/ct/admin/photos").json()["items"]
        assert all(p["exam_id"] != ex2["id"] for p in after), "删第 2 次的图影响了其他记录"


def case_paths_single_source() -> None:
    """所有域库路径必须同源于 app.common.paths（LOTTERY_DB_DIR 覆盖生效）。"""
    from app.access import config as access_cfg
    from app.common.paths import DB_DIR
    from app.ctshare import config as ct_cfg
    from app.dsh import config as dsh_cfg
    from app.dsh_qa_mode import config as dsh_qa_cfg
    from app.lottery.services import results_store
    from app.smzdm import config as smzdm_cfg
    from app.story import config as story_cfg
    from app.trigger import config as trigger_cfg

    for mod, name in ((access_cfg, "access"), (story_cfg, "story"),
                      (smzdm_cfg, "smzdm"), (trigger_cfg, "trigger"),
                      (ct_cfg, "ctshare"), (dsh_cfg, "dsh"),
                      (dsh_qa_cfg, "dsh_qa_mode")):
        p = mod.DB_PATH
        assert p.parent == DB_DIR, f"{name}.DB_PATH 不在 DB_DIR 下: {p}"
        assert p.name == f"{name}.db", f"{name}.DB_PATH 文件名不对: {p.name}"
    assert results_store.DB_PATH.parent == DB_DIR


def case_dsh_crawler_roundtrip() -> None:
    """DSH 版本巡检：离线 payload 解析 + 真跑两轮调度 + 新版本判定 + 公开接口。"""
    from fastapi.testclient import TestClient

    from app.dsh import crawler, scheduler, store
    from app.main import app

    store.init()
    assert crawler.parse_version("dsh-v0.4.0-alpha.1") == "0.4.0-alpha.1"
    assert crawler.parse_harness_page("DeepSeek Harness github.com/deepseek-ai/deepseek-harness") == {
        "official_page_ok": True, "repo_linked": True,
    }
    fixture = [
        {
            "tag_name": "dsh-v0.4.0-alpha.1",
            "name": "v0.4.0-alpha.1",
            "published_at": "2026-12-23T13:50:08Z",
            "html_url": "https://github.com/deepseek-ai/DeepSeek-Harness/releases/tag/dsh-v0.4.0-alpha.1",
            "prerelease": True,
            "body": '<h3 id="cn-v0.4.0-alpha.1">新增功能</h3>- 新增辅助模型配置。<br>- 工作区支持多个本地目录。<h3 id="en-v0.4.0-alpha.1">Features</h3>',
        }
    ]
    releases = crawler.parse_releases(fixture)
    assert len(releases) == 1 and releases[0].version == "0.4.0-alpha.1"
    assert "辅助模型配置" in releases[0].notes and "Features" not in releases[0].notes

    original = crawler.fetch_releases
    try:
        crawler.fetch_releases = lambda: _fake_fetch(releases, "")
        first = asyncio.run(scheduler.run_round(manual=True))
        assert first["ok"] and first["latest_version"] == "0.4.0-alpha.1" and not first["is_new"]

        newer = crawler.parse_releases([{**fixture[0], "tag_name": "dsh-v0.4.0-alpha.2",
                                         "name": "v0.4.0-alpha.2",
                                         "published_at": "2026-12-24T08:00:00Z"}])
        crawler.fetch_releases = lambda: _fake_fetch(newer, "")
        second = asyncio.run(scheduler.run_round(manual=True))
        assert second["ok"] and second["is_new"] and second["previous_version"] == "0.4.0-alpha.1"
        assert store.latest_release()["version"] == "0.4.0-alpha.2"
        with TestClient(app) as c:
            r = c.get("/api/dsh/releases")
            assert r.status_code == 200
            body = r.json()
            assert body["latest"]["version"] == "0.4.0-alpha.2"
            assert body["new_detected"] is True
            assert len(body["checks"]) >= 2
    finally:
        crawler.fetch_releases = original


def case_dsh_mail_notifications() -> None:
    """DSH 私密邮件通知：密码门 + 脱敏配置 + 新版发信 + 去重 + 测试发信。"""
    from fastapi.testclient import TestClient

    from app.common import password, security
    from app.dsh import crawler, mailer, scheduler, store
    from app.main import app

    store.init()
    pw = "selftest-pass"
    password.set_password(pw)
    security.reset_failures()

    sent: list[tuple[str, str, str]] = []
    real_send = mailer.send_mail
    real_fetch = crawler.fetch_releases

    def fake_send(sender, to_addr, subject, body):
        sent.append((to_addr, subject, body))
        return True, ""

    # TestClient 进入 lifespan 会立刻跑首轮巡检，因此先给旧版本，
    # 配好发件人与收件人后再切到新版本，才能真实触发「新版发信」。
    current_tag = ["dsh-v0.4.0-alpha.1"]

    async def fake_fetch():
        rel = crawler.parse_releases([{
            "tag_name": current_tag[0],
            "published_at": "2026-12-24T10:00:00Z" if "alpha.3" in current_tag[0] else "2026-12-23T10:00:00Z",
            "html_url": f"https://github.com/deepseek-ai/DeepSeek-Harness/releases/tag/{current_tag[0]}",
            "body": "- 测试更新摘要",
        }])
        return rel, {"official_site_ok": True, "repo_linked": True, "site_error": "", "source": "fixture"}

    mailer.send_mail = fake_send
    crawler.fetch_releases = fake_fetch
    try:
        with TestClient(app, base_url="https://selftest") as c:
            assert c.get("/api/dsh/admin/config").status_code == 401
            assert c.post("/api/dsh/admin/auth", json={"password": "wrong"}).status_code == 401
            security.reset_failures()
            assert c.post("/api/dsh/admin/auth", json={"password": pw}).status_code == 200
            assert c.get("/api/dsh/admin/session").json()["valid"] is True

            r = c.put("/api/dsh/admin/sender", json={
                "host": "smtp.qq.com", "port": 465, "user": "sender@qq.com",
                "password": "secret-auth-code", "use_ssl": True, "enabled": True,
            })
            assert r.status_code == 200, r.text
            assert "secret-auth-code" not in r.text and r.json()["sender"]["password_set"] is True

            r = c.put("/api/dsh/admin/recipients", json={"items": [
                {"email": "a@example.com", "enabled": True},
                {"email": "b@example.com", "enabled": False},
            ]})
            assert r.status_code == 200, r.text
            assert c.get("/api/dsh/releases").json()["mail_enabled"] is True

            r = c.post("/api/dsh/admin/test", json={})
            assert r.status_code == 200 and r.json()["ok"] is True
            assert [x[0] for x in sent] == ["a@example.com"]
            assert "测试" in sent[0][1]

            sent.clear()
            current_tag[0] = "dsh-v0.4.0-alpha.3"
            res = asyncio.run(scheduler.run_round(manual=True))
            assert res["ok"] and res["is_new"] and res["mail_sent"] == 1
            assert len(sent) == 1 and sent[0][0] == "a@example.com"
            assert "0.4.0-alpha.3" in sent[0][1] and "测试更新摘要" in sent[0][2]

            # 同一版本再次巡检不重复发信
            res2 = asyncio.run(scheduler.run_round(manual=True))
            assert res2["ok"] and not res2["is_new"] and res2["mail_sent"] == 0
            assert len(sent) == 1

            logs = c.get("/api/dsh/admin/config").json()["logs"]
            assert any(l["kind"] == "release" and l["status"] == "ok" and l["version"] == "0.4.0-alpha.3"
                       for l in logs)

            # 手动发送最新版本：全部启用收件人 + 单个指定收件人（不受去重限制）
            sent.clear()
            r = c.post("/api/dsh/admin/notify", json={})
            assert r.status_code == 200 and r.json()["ok"] and r.json()["version"] == "0.4.0-alpha.3"
            assert [x[0] for x in sent] == ["a@example.com"]
            assert "0.4.0-alpha.3" in sent[0][1]

            sent.clear()
            r = c.post("/api/dsh/admin/notify", json={"to": "single@example.com"})
            assert r.status_code == 200 and r.json()["ok"]
            assert [x[0] for x in sent] == ["single@example.com"]
            assert c.post("/api/dsh/admin/notify", json={"to": "bad-email"}).status_code == 422
            logs = c.get("/api/dsh/admin/config").json()["logs"]
            assert sum(1 for l in logs if l["kind"] == "manual") == 2

            assert c.post("/api/dsh/admin/logout").status_code == 200
            assert c.get("/api/dsh/admin/session").json()["valid"] is False
    finally:
        mailer.send_mail = real_send
        crawler.fetch_releases = real_fetch


async def _fake_fetch(releases, site_error=""):
    return releases, {"official_site_ok": True, "repo_linked": True,
                      "site_error": site_error, "source": "fixture"}


def case_dsh_qa_mode_roundtrip() -> None:
    """dsh-qa-mode 索引源巡检：版本解析 + 下载量提取 + 两轮调度 + 公开接口。"""
    from fastapi.testclient import TestClient

    from app.dsh_qa_mode import crawler, scheduler, store
    from app.dsh_qa_mode.config import SOURCES
    from app.main import app

    store.init()
    # 上游 2026-12-28 全量核查后的清单口径（17 源 / 6 optional / 逐源根因）
    assert len(SOURCES) == 17
    assert {s[0] for s in SOURCES if s[4]} == {10, 12, 14, 15, 16, 17}
    assert SOURCES[3][3] == "manual-review" and SOURCES[4][3] == "topic-auto"
    assert SOURCES[5][3] == "manual-pr" and SOURCES[11][3] == "mirror-0.2only"
    assert SOURCES[13][3] == "top120-auto" and all(s[5] for s in SOURCES)
    # 无序 versions[] 必须取最高 SemVer；feed 的 install 命令也要能提取版本
    entry = {"versions": [{"version": "2.1.0"}, {"version": "2.2.1"}]}
    assert crawler.version_of(entry) == "2.2.1"
    assert crawler.version_of({"install": "dsh plugin add dsh-qa-mode@2.2.1"}) == "2.2.1"
    assert crawler.find_entry({"plugins": [{"name": "other"}, {"name": "dsh-qa-mode"}]}) == {"name": "dsh-qa-mode"}
    assert crawler.classify(None, "2.2.1")[0] == "absent"
    assert crawler.classify({"versions": [{"version": "2.1.0"}]}, "2.2.1")[0] == "outdated"
    dl_entry = {
        "metadata": {"sortKeys": {"downloads_30d": 4948, "github_stars": 2}},
    }
    assert crawler.extract_downloads(dl_entry) == (4948, "")
    assert crawler.extract_stars(dl_entry) == 2
    assert crawler.extract_downloads({"npmDownloads": {"month": 5246}}) == (5246, "")
    assert crawler.parse_npm_registry({"dist-tags": {"latest": "2.2.1"}, "time": {"2.2.1": "2026-12-25T03:52:14Z"}, "versions": {}})["latest"] == "2.2.1"
    assert crawler.parse_npm_downloads({"downloads": 5020, "start": "2026-11-24", "end": "2026-12-23"})["downloads"] == 5020

    npm = {
        "latest": "2.2.1", "published_at": "2026-12-25T03:52:14Z", "versions_count": 24,
        "downloads_week": 1101, "downloads_month": 5020,
        "downloads_month_start": "2026-11-24", "downloads_month_end": "2026-12-23",
    }
    results = []
    for idx, (sid, name, url, kind, optional, note) in enumerate(SOURCES):
        if idx == 0:
            status, version, downloads, label, stars = "listed", "2.2.1", 5100, "", 3
        elif idx == 1:
            status, version, downloads, label, stars = "outdated", "2.1.0", 4948, "", 2
        elif idx == 2:
            status, version, downloads, label, stars = "unreachable", None, None, "", None
        else:
            status, version, downloads, label, stars = "absent", None, None, "", None
        results.append({
            "source_id": sid, "name": name, "url": url, "kind": kind, "optional": int(optional),
            "note": note,
            "status": status, "version": version, "downloads": downloads,
            "downloads_label": label, "stars": stars, "error": "timeout" if status == "unreachable" else "",
        })

    async def fake_fetch(cache=None):
        return npm, results, []

    original = crawler.fetch_round
    try:
        crawler.fetch_round = fake_fetch
        first = asyncio.run(scheduler.run_round(manual=True))
        assert first["ok"] and first["npm_latest"] == "2.2.1"
        assert first["listed_count"] == 1 and first["outdated_count"] == 1
        assert first["unreachable_count"] == 1 and first["absent_count"] == len(SOURCES) - 3

        newer = {**npm, "latest": "2.2.2"}
        async def fake_fetch_newer(cache=None):
            return newer, results, []
        crawler.fetch_round = fake_fetch_newer
        second = asyncio.run(scheduler.run_round(manual=True))
        assert second["ok"] and second["is_new"] and second["previous_version"] == "2.2.1"

        with TestClient(app) as c:
            r = c.get("/api/dsh-qa-mode/overview")
            assert r.status_code == 200
            body = r.json()
            assert body["last_round"]["npm_latest"] == "2.2.2"
            assert body["last_round"]["npm_downloads_month"] == 5020
            assert len(body["sources"]) == len(SOURCES)
            assert len(body["rounds"]) >= 2
            assert body["scheduler"]["interval_seconds"] >= 60
    finally:
        crawler.fetch_round = original

    # 条件请求缓存 + 单轮不可达时的上次成功快照兜底
    cache_row = {
        "url": SOURCES[0][2], "etag": '"abc"', "last_modified": "",
        "entry_json": '{"versions": [{"version": "2.2.2"}], "downloads": 777}',
        "checked_at": "2026-12-28 10:00:00",
    }
    store.record_round(
        checked_at="2026-12-28 10:00:00", status="ok", npm=npm,
        results=[{**results[0], "status": "listed", "version": "2.2.2", "downloads": 777}],
        cache_updates=[cache_row], source="manual",
    )
    assert store.http_cache_map()[SOURCES[0][2]]["etag"] == '"abc"'
    failed_results = [{**results[0], "status": "unreachable", "version": None, "downloads": None,
                       "error": "ReadTimeout"}]
    broken_round = store.record_round(
        checked_at="2026-12-28 11:00:00", status="ok", npm=npm,
        results=failed_results, source="manual",
    )
    first = store.latest_sources(broken_round["id"])[0]
    assert first["status"] == "unreachable" and first["stale"] is True
    assert first["version"] == "2.2.2" and first["downloads"] == 777
    assert first["last_ok_at"] == "2026-12-28 10:00:00"


def case_dsh_qa_mode_retry() -> None:
    """超时与 5xx 会重试，4xx 不重试；304 命中复用缓存条目。"""
    import asyncio
    import httpx

    from app.dsh_qa_mode import crawler

    calls = []

    async def fake_request(client, url, extra_headers=None):
        calls.append(extra_headers)
        if len(calls) < 3:
            raise httpx.ReadTimeout("slow")
        return 200, {"plugins": [{"name": "dsh-qa-mode", "version": "2.3.0"}]}, {}

    original = crawler._request
    original_backoff = crawler.RETRY_BACKOFF_SECONDS
    try:
        crawler.RETRY_BACKOFF_SECONDS = (0, 0)
        crawler._request = fake_request
        code, payload, _ = asyncio.run(crawler._get_json(None, "https://example.com/index.json"))
        assert code == 200 and len(calls) == 3
    finally:
        crawler._request = original
        crawler.RETRY_BACKOFF_SECONDS = original_backoff

    calls.clear()

    async def fake_404(client, url, extra_headers=None):
        calls.append(1)
        raise crawler._FatalHttpError("HTTP 404")

    try:
        crawler._request = fake_404
        try:
            asyncio.run(crawler._get_json(None, "https://example.com/index.json"))
        except crawler._FatalHttpError:
            pass
        assert len(calls) == 1, "4xx 不应重试"
    finally:
        crawler._request = original

    # 304 命中时直接按缓存条目与最新 npm 版本重新判定
    cached_entry = {"versions": [{"version": "2.2.4"}]}
    assert crawler.classify(cached_entry, "2.3.0")[0] == "outdated"
    assert crawler.classify(cached_entry, "2.2.4")[0] == "listed"
    assert crawler.classify(None, "2.3.0")[0] == "absent"


def case_scheduler_watchdog() -> None:
    """两个巡检看门狗跑满一轮重启分支，不因闭包变量声明缺失而炸。"""
    import asyncio
    import time
    import types

    from app.dsh import scheduler as dsh_sched
    from app.dsh_qa_mode import scheduler as qa_sched

    class _AliveTask:
        def done(self) -> bool:
            return False

        def add_done_callback(self, _fn) -> None:
            pass

    class _FakeLoop:
        def create_task(self, coro) -> _AliveTask:
            coro.close()
            return _AliveTask()

    for name, mod in (("dsh", dsh_sched), ("dsh_qa_mode", qa_sched)):
        orig_asyncio = mod.asyncio
        orig_loop = mod._loop_task
        orig_hb = mod._last_heartbeat_mono
        orig_restarts = mod._round_restarts

        calls = 0

        async def fake_sleep(_seconds):
            nonlocal calls
            calls += 1
            if calls >= 2:
                raise asyncio.CancelledError

        try:
            mod.asyncio = types.SimpleNamespace(
                sleep=fake_sleep,
                CancelledError=asyncio.CancelledError,
                get_running_loop=lambda: _FakeLoop(),
            )
            mod._last_heartbeat_mono = time.monotonic()
            mod._loop_task = None  # 模拟循环失活，进入重启分支并写入 _last_heartbeat_mono
            try:
                asyncio.run(mod._watchdog())
            except asyncio.CancelledError:
                pass
            assert mod._round_restarts == orig_restarts + 1, f"{name} 看门狗未重启"
            assert mod._last_heartbeat_mono == 0.0, f"{name} 心跳未重置"
        finally:
            mod.asyncio = orig_asyncio
            mod._loop_task = orig_loop
            mod._last_heartbeat_mono = orig_hb
            mod._round_restarts = orig_restarts


CASES = [
    ("模块可导入", case_imports),
    ("路由已注册", case_routes_registered),
    ("私有接口未登录 401", case_guard_401),
    ("密码门往返", case_auth_roundtrip),
    ("smzdm 单轮抓取", case_smzdm_round),
    ("访问统计口径", case_stats_visit),
    ("密码失败锁定", case_password_lockout),
    ("CT 分享只读 / 管理 CRUD / 通道隔离", case_ct_share_roundtrip),
    ("CT 新增按时间插位", case_ct_insert_by_time),
    ("CT 分享口令与全站口令隔离", case_ct_password_isolated),
    ("CT 照片上传与路径防护", case_ct_photo_upload),
    ("库路径单一真源", case_paths_single_source),
    ("DSH 版本巡检与新旧版本判定", case_dsh_crawler_roundtrip),
    ("DSH 私密邮件通知与新版发信", case_dsh_mail_notifications),
    ("dsh-qa-mode 索引源巡检与版本/下载量判定", case_dsh_qa_mode_roundtrip),
    ("dsh-qa-mode 抓取重试与 304 缓存判定", case_dsh_qa_mode_retry),
    ("巡检看门狗无 UnboundLocalError", case_scheduler_watchdog),
]


def main() -> int:
    print(f"库目录: {os.environ['LOTTERY_DB_DIR']}")
    for name, fn in CASES:
        check(name, fn)
    total = len(CASES)
    print(f"\n{len(PASSED)}/{total} 通过")
    if FAILED:
        print("\n失败明细：")
        for f in FAILED:
            print(" -", f)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
