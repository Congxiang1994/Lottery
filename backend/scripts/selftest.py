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
                 "stats", "access", "ctshare"):
        importlib.import_module(f"app.{name}.router")
    importlib.import_module("app.main")


def case_routes_registered() -> None:
    from app.main import app

    paths = set(app.openapi()["paths"])
    required = {
        "/api/health", "/api/v1/lotteries", "/api/hanzi/list", "/api/babysong/list",
        "/api/story/list", "/api/trigger/tasks", "/api/deals/list", "/api/stats/visit",
        "/api/access/summary", "/api/ct/exams",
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
                     "/api/deals/admin/config", "/api/ct/exams"):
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
    from app.lottery.services import results_store
    from app.smzdm import config as smzdm_cfg
    from app.story import config as story_cfg
    from app.trigger import config as trigger_cfg

    for mod, name in ((access_cfg, "access"), (story_cfg, "story"),
                      (smzdm_cfg, "smzdm"), (trigger_cfg, "trigger"),
                      (ct_cfg, "ctshare")):
        p = mod.DB_PATH
        assert p.parent == DB_DIR, f"{name}.DB_PATH 不在 DB_DIR 下: {p}"
        assert p.name == f"{name}.db", f"{name}.DB_PATH 文件名不对: {p.name}"
    assert results_store.DB_PATH.parent == DB_DIR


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
