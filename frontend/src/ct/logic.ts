/**
 * CT 分享页的纯逻辑（无 React 依赖，可在 Node 里直接跑测试）。
 */

/** 从时间串里截取日期（导航条用）。 */
export function shortDate(s: string): string {
  const m = s.match(/^\d{4}-\d{2}-\d{2}/);
  return m ? m[0] : s || "—";
}

/**
 * 时间串 → 可比较的毫秒时间戳；解析不了返回 null。
 *
 * 与后端 ``ctshare/store.py::_time_key`` 同一套格式，两边必须同步改：
 * 前端用它算「按时间排序」的按钮结果，后端用它决定新增记录插到第几位。
 * 空串/「去年体检」这类填法返回 null —— 排序时一律视为「无时间」排最后。
 */
export function timeKey(raw: string | undefined | null): number | null {
  const s = (raw || "").trim().replace("T", " ");
  if (!s) return null;
  const m = s.match(
    /^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[ ]+(\d{1,2}):(\d{1,2})(?::(\d{1,2}))?)?$/,
  );
  if (!m) return null;
  const [, y, mo, d, hh, mm, ss] = m;
  const t = Date.UTC(
    Number(y), Number(mo) - 1, Number(d),
    Number(hh || 0), Number(mm || 0), Number(ss || 0),
  );
  return Number.isFinite(t) ? t : null;
}

/** 列表项只需要这两个字段 —— 不 import CtExam，保证本文件能被 Node 直接加载。 */
export type TimeOrdered = { id: number; exam_time: string };

/**
 * 按检查时间升序排（时间相同的保持原顺序，无时间的排最后）。
 *
 * 用于管理页的「按时间重排」：手动上移/下移会把顺序挪乱，这个函数给出
 * **一次点击就回到时间顺序**的解法（走已有的 /admin/exams/reorder 接口，
 * 不新增后端逻辑）。
 */
export function sortByTime<T extends TimeOrdered>(items: T[]): T[] {
  const keyed = items.map((it, i) => ({ it, i, k: timeKey(it.exam_time) }));
  keyed.sort((a, b) => {
    if (a.k === null && b.k === null) return a.i - b.i;
    if (a.k === null) return 1;
    if (b.k === null) return -1;
    return a.k - b.k || a.i - b.i;
  });
  return keyed.map((x) => x.it);
}

/** 是否已按时间升序（管理页据此决定要不要露出「按时间重排」）。 */
export function isTimeOrdered(items: TimeOrdered[]): boolean {
  const ids = sortByTime(items).map((x) => x.id);
  return items.every((it, i) => it.id === ids[i]);
}

/**
 * 按年份分组（列表很长时给年份小标题，比一长串等宽卡片好找）。
 *
 * `timeOf` 允许调用方传「带附加信息的包装对象」（分享页要同时保住原始下标，
 * 否则分组后「第几次」和滚动跳转会错位）。
 */
export function groupByYear<T>(
  items: T[],
  timeOf: (item: T) => string = (item) => (item as TimeOrdered).exam_time,
): { year: string; items: T[] }[] {
  const out: { year: string; items: T[] }[] = [];
  for (const it of items) {
    const year = yearOf(timeOf(it)) || "未填时间";
    const last = out[out.length - 1];
    if (last && last.year === year) last.items.push(it);
    else out.push({ year, items: [it] });
  }
  return out;
}

/** 「2026-11-10 18:56:38」→「11-10」；非标准格式原样返回。 */
export function monthDay(s: string): string {
  const m = (s || "").match(/^\d{4}-(\d{2})-(\d{2})/);
  return m ? `${m[1]}-${m[2]}` : (s || "—");
}

/** 年份（列表分组用）：取不到返回空串。 */
export function yearOf(s: string): string {
  const m = (s || "").match(/^(\d{4})/);
  return m ? m[1] : "";
}

/**
 * 影像链接能否生成二维码。
 *
 * 判据是「必须是带协议的 http(s) 绝对地址」—— 数据里既有真链接，也有
 * 「暂无」（ct_migrate.py 把没有链接的检查也写成了 link_label=暂无 的行），
 * 直接拿 `new URL()` 抛不抛错来判断会把 `暂无` 之外的怪值放进二维码，
 * 扫出来是死链。所以协议与 hostname 都显式校验。
 *
 * 返回规范化后的绝对地址（URL.toString()），拿不到时返回 null。
 */
export function scannableUrl(raw: string): string | null {
  const s = (raw || "").trim();
  if (!s) return null;
  try {
    const u = new URL(s);
    if (u.protocol !== "http:" && u.protocol !== "https:") return null;
    if (!u.hostname) return null;
    return u.toString();
  } catch {
    return null;
  }
}
