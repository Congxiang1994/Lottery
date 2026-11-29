#!/usr/bin/env node
/**
 * CT 结构化数据前端逻辑自测。
 *
 * 用法：`cd frontend && node scripts/test-ct.mjs`
 * 退出码：0 = 全通过；1 = 有用例失败。
 *
 * ⚠️ 注入式验证：INJECT_FAIL=1 时故意注入必失败断言，证明断言有效。
 */
import {
  groupByYear,
  isTimeOrdered,
  monthDay,
  scannableUrl,
  shortDate,
  sortByTime,
  timeKey,
  yearOf,
} from "../src/ct/logic.ts";
import {
  DOUBLE_TAP_SCALE,
  IDENTITY,
  MAX_SCALE,
  MIN_SCALE,
  clampPan,
  clampScale,
  distance,
  midpoint,
  pinchScale,
  toggleZoom,
  transformOf,
  zoomAtPoint,
} from "../src/ct/zoom.ts";

let failed = 0;
let passed = 0;
function eq(name, actual, expected) {
  if (Object.is(actual, expected)) { passed += 1; return; }
  failed += 1;
  console.error(`❌ ${name}`);
  console.error(`   实际: ${JSON.stringify(actual)}`);
  console.error(`   期望: ${JSON.stringify(expected)}`);
}
function ok(name, cond, detail = "") {
  if (cond) { passed += 1; return; }
  failed += 1;
  console.error(`❌ ${name}${detail ? " — " + detail : ""}`);
}

/* ========================= 1. shortDate ========================= */
eq("shortDate·完整时间", shortDate("2023-05-27 10:15:26"), "2023-05-27");
eq("shortDate·只有日期", shortDate("2026-11-10"), "2026-11-10");
eq("shortDate·空串", shortDate(""), "—");
eq("shortDate·非标准格式原样", shortDate("去年体检"), "去年体检");

/* ========================= 1.5 scannableUrl（影像链接能否出码） ========================= */
eq("qr·https 正常", scannableUrl("https://app.ftimage.cn/dimage/index.html?key=D04C2C19FE514F8"),
   "https://app.ftimage.cn/dimage/index.html?key=D04C2C19FE514F8");
eq("qr·http 正常", scannableUrl("http://a.cn/x"), "http://a.cn/x");
eq("qr·剥首尾空白", scannableUrl("  https://a.cn  "), "https://a.cn/");
eq("qr·占位文字「暂无」", scannableUrl("暂无"), null);
eq("qr·空串", scannableUrl(""), null);
eq("qr·只有空格", scannableUrl("   "), null);
eq("qr·无协议域名不猜", scannableUrl("a.cn/x"), null);
eq("qr·非 http 协议拒绝", scannableUrl("javascript:alert(1)"), null);
eq("qr·file 协议拒绝", scannableUrl("file:///etc/passwd"), null);
eq("qr·不规范残缺链接", scannableUrl("https://"), null);
eq("qr·undefined 输入", scannableUrl(undefined), null);

/* ========================= 1.6 时间解析 / 排序 / 分组 ========================= */
eq("timeKey·完整", timeKey("2026-11-10 18:56:38"), Date.UTC(2026, 10, 10, 18, 56, 38));
eq("timeKey·只有日期", timeKey("2026-11-10"), Date.UTC(2026, 10, 10));
eq("timeKey·斜杠分隔", timeKey("2026/11/10"), Date.UTC(2026, 10, 10));
eq("timeKey·T 分隔", timeKey("2026-11-10T08:00"), Date.UTC(2026, 10, 10, 8, 0));
eq("timeKey·空串", timeKey(""), null);
eq("timeKey·中文填法", timeKey("去年体检"), null);
eq("timeKey·undefined", timeKey(undefined), null);

// 先后比较：短串不能因为「更短」就被排到前面
ok("timeKey·同日带时间 >= 同日",
  timeKey("2026-11-10 18:56:38") > timeKey("2026-11-10"));

const rows = [
  { id: 1, exam_time: "2026-11-10 18:56:38" },
  { id: 2, exam_time: "2020-06-24 15:46:54" },
  { id: 3, exam_time: "" },
  { id: 4, exam_time: "2023-05-27 10:15:26" },
  { id: 5, exam_time: "2026-11-10" },
];
eq("sortByTime·按时间升序、无时间排最后",
  sortByTime(rows).map((r) => r.id).join(","), "2,4,5,1,3");
// 时间相同的保持原相对顺序（稳定排序）
eq("sortByTime·稳定", sortByTime([
  { id: 9, exam_time: "2024-01-01" },
  { id: 8, exam_time: "2024-01-01" },
]).map((r) => r.id).join(","), "9,8");
eq("isTimeOrdered·已有序", isTimeOrdered(sortByTime(rows)), true);
eq("isTimeOrdered·乱序", isTimeOrdered(rows), false);

eq("monthDay", monthDay("2026-11-10 18:56:38"), "11-10");
eq("monthDay·非标准原样", monthDay("去年体检"), "去年体检");
eq("yearOf", yearOf("2026-11-10"), "2026");
eq("yearOf·空", yearOf(""), "");

const grouped = groupByYear([
  { id: 1, exam_time: "2020-06-24" },
  { id: 2, exam_time: "2020-07-10" },
  { id: 3, exam_time: "2026-01-21" },
  { id: 4, exam_time: "" },
]);
eq("groupByYear·年份数与分组",
  grouped.map((g) => `${g.year}:${g.items.length}`).join("|"), "2020:2|2026:1|未填时间:1");
// 包装对象（分享页要同时保住原始下标）
const wrapped = groupByYear(
  [{ exam: { exam_time: "2026-01-01" }, index: 7 }],
  (it) => it.exam.exam_time,
);
eq("groupByYear·自定义取值函数", wrapped[0]?.items[0]?.index, 7);

/* ========================= 2. 缩放逻辑 ========================= */
eq("distance·勾股", distance({ x: 0, y: 0 }, { x: 3, y: 4 }), 5);
eq("midpoint", JSON.stringify(midpoint({ x: 0, y: 10 }, { x: 10, y: 20 })),
   JSON.stringify({ x: 5, y: 15 }));
eq("clampScale·正常", clampScale(2.5), 2.5);
eq("clampScale·低于下限", clampScale(0.2), MIN_SCALE);
eq("clampScale·高于上限", clampScale(99), MAX_SCALE);
eq("clampScale·NaN 回落", clampScale(NaN), MIN_SCALE);
eq("pinch·距离翻倍", pinchScale(1, 100, 200), 2);
eq("pinch·起始距离 0 不炸", pinchScale(1, 0, 100), MIN_SCALE);

// pan 钳制：容器 400x300、内容 200x150
const c1 = clampPan(500, -500, 3, 400, 300, 200, 150);
eq("clampPan·右边界", c1.panX, 100);
eq("clampPan·左边界", c1.panY, -75);
const c3 = clampPan(99, 99, 1, 400, 300, 200, 150);
eq("clampPan·未放大归零 X", c3.panX, 0);
eq("clampPan·未放大归零 Y", c3.panY, 0);

// 锚点缩放：回到 1x 必须完全归零
const back = zoomAtPoint({ scale: 2, panX: 40, panY: -30 }, 1, 0, 0, 400, 300, 200, 150);
eq("zoomAt·回到 1x 归零", `${back.scale}/${back.panX}/${back.panY}`, "1/0/0");
// 来回缩放归零
let z = IDENTITY;
z = zoomAtPoint(z, 3, 60, 40, 400, 300, 400, 300);
z = zoomAtPoint(z, 1, 60, 40, 400, 300, 400, 300);
eq("zoomAt·来回缩放 panX 归零", z.panX, 0);

// 双击切换
const d1 = toggleZoom(IDENTITY, 0, 0, 400, 300, 200, 150);
eq("toggleZoom·1x → 2.5x", d1.scale, DOUBLE_TAP_SCALE);
const d2 = toggleZoom({ scale: 3, panX: 20, panY: 10 }, 0, 0, 400, 300, 200, 150);
eq("toggleZoom·已放大 → 1x", d2.scale, 1);
eq("toggleZoom·pan 归零", d2.panX, 0);

eq("transform·identity", transformOf(IDENTITY), "translate3d(0px, 0px, 0) scale(1)");
eq("transform·放大", transformOf({ scale: 2, panX: 10, panY: -5 }),
   "translate3d(10px, -5px, 0) scale(2)");

/* ========================= 3. 注入式验证 ========================= */
if (process.env.INJECT_FAIL === "1") {
  eq("【注入】故意失败", clampScale(2.5), 99);
}

/* 注入：证明「只认 http(s)」这条断言真的有效 ——
   一个只 catch 异常的朴素实现会放过 file:///etc/passwd，必须被检出。
   （实测 `new URL("暂无")` 本身就会抛，所以不能用它当反例。） */
{
  const naive = (x) => { try { return new URL(x).toString(); } catch { return null; } };
  eq("注入·朴素实现放过 file: 协议", naive("file:///etc/passwd") !== null, true);
  eq("注入·本实现拦下 file: 协议", scannableUrl("file:///etc/passwd") === null, true);
}

console.log(
  failed === 0
    ? `✅ CT 逻辑自测通过（${passed} 条用例，0 失败）`
    : `❌ CT 逻辑自测失败：${failed} 条失败（共 ${passed + failed} 条）`,
);
process.exit(failed === 0 ? 0 : 1);
