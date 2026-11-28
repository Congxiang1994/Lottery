/**
 * CT 分享页的纯逻辑（无 React 依赖，可在 Node 里直接跑测试）。
 */

/** 从时间串里截取日期（导航条用）。 */
export function shortDate(s: string): string {
  const m = s.match(/^\d{4}-\d{2}-\d{2}/);
  return m ? m[0] : s || "—";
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
