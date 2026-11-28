/**
 * 二维码工具的「输入 → 真正编码内容」归一化。
 *
 * 为什么要单独抽成纯函数：用户粘进来的链接几乎不会是干净的
 * ——微信转发带全角标点、复制自文档带首尾引号/尖括号、省略 https://、
 * 协议相对 //host、带零宽字符。这些都要在「生成二维码之前」处理掉，
 * 否则生成的码扫出来是死链；而这部分逻辑靠手点页面测不完，所以抽出来跑脚本自测。
 *
 * 规则（顺序即优先级）：
 *  1. 去掉首尾空白、零宽字符、外层成对引号 / 尖括号
 *  2. 带协议（http/https/tel/mailto/weixin…）：原样保留，http(s) 校验能否解析
 *  3. `//host/path`：补 https:
 *  4. 无协议的域名（含 IP / localhost / 端口）：补 https://
 *  5. 其余：当普通文本编码（扫码后显示文字，不是跳转）
 */

/** 编码类别：网页链接 / 其它协议 / 纯文本 / 空 */
export type QrKind = "url" | "custom" | "text" | "empty";

export interface QrNormalized {
  /** 真正写进二维码的字符串（空输入为空串） */
  value: string;
  kind: QrKind;
  /** 是否自动补了 https://（要在界面上告诉用户） */
  autoPrefix: boolean;
  /** 致命问题：有值时不要生成二维码 */
  error: string;
}

/** 零宽字符与 BOM：从聊天/文档复制时常见，肉眼不可见但会毁掉链接 */
const INVISIBLE = /[\u200b-\u200d\u2060\ufeff\u00ad]/g;

/** 形如 example.com / sub.example.com:8080 / 1.2.3.4 / localhost:5173 */
function looksLikeHost(part: string): boolean {
  if (!part) return false;
  if (/^localhost(:\d{1,5})?$/i.test(part)) return true;
  // IPv4（不校验 0-255，只做形态识别；真访问不通是用户的事）
  if (/^\d{1,3}(\.\d{1,3}){3}(:\d{1,5})?$/.test(part)) return true;
  // 域名：至少一级点 + 字母 TLD（≥2 位），允许端口
  return /^(?:[\w-]+\.)+[a-z]{2,}(:\d{1,5})?$/i.test(part);
}

/** 去掉外层成对引号 / 尖括号（只剥一层，且必须成对） */
function stripWrappers(s: string): string {
  const pairs: [string, string][] = [
    ['"', '"'],
    ["'", "'"],
    ["“", "”"],
    ["‘", "’"],
    ["<", ">"],
    ["《", "》"],
  ];
  for (const [l, r] of pairs) {
    if (s.length < 2 || !s.startsWith(l) || !s.endsWith(r)) continue;
    const inner = s.slice(l.length, -r.length);
    // 内部还有同类引号 → 这是正文里的双引号对话，不是包裹层，不能剥
    if (inner.includes(l) || inner.includes(r)) continue;
    return inner.trim();
  }
  return s;
}

export function normalizeQrInput(raw: string): QrNormalized {
  let s = (raw ?? "").replace(INVISIBLE, "").trim();
  s = stripWrappers(s);

  if (!s) return { value: "", kind: "empty", autoPrefix: false, error: "" };

  // 链接中间有空格 / 换行：极可能是两行粘在一起，直接拒掉，别生成一个坏码
  if (/\s/.test(s)) {
    return {
      value: s,
      kind: "url",
      autoPrefix: false,
      error: "链接里不能有空格或换行，请检查是否粘了两行",
    };
  }

  // 协议相对地址
  if (s.startsWith("//")) {
    const v = `https:${s}`;
    try {
      new URL(v);
      return { value: v, kind: "url", autoPrefix: true, error: "" };
    } catch {
      return { value: v, kind: "url", autoPrefix: true, error: "链接格式不正确，无法解析域名" };
    }
  }

  // 只把「://」或已知非层级协议当 scheme —— 否则 `localhost:5173/x` 会被误判成 scheme，
  // 补不了 https://（真机扫码必死链）
  const KNOWN_SCHEMES = new Set([
    "tel", "mailto", "sms", "geo", "weixin", "alipays", "alipay", "taobao",
    "bitcoin", "magnet", "ftp", "ftps", "ws", "wss", "spotify", "intent",
  ]);
  const schemeM = s.match(/^([a-z][a-z0-9+.-]*):(?:\/\/)?/i);
  if (schemeM && (schemeM[0].endsWith("//") || KNOWN_SCHEMES.has(schemeM[1].toLowerCase()))) {
    const scheme = schemeM[1].toLowerCase();
    if (scheme === "http" || scheme === "https") {
      try {
        new URL(s);
        return { value: s, kind: "url", autoPrefix: false, error: "" };
      } catch {
        return { value: s, kind: "url", autoPrefix: false, error: "链接格式不正确，请检查域名与路径" };
      }
    }
    // tel: / mailto: / weixin:// 等：合法 URI，允许编码，但标注不是网页
    return { value: s, kind: "custom", autoPrefix: false, error: "" };
  }

  // 无协议：第一段像域名才补 https://，否则当文本（避免把「你好」拼成 https://你好）
  const head = s.split(/[/?#]/, 1)[0];
  if (looksLikeHost(head)) {
    const v = `https://${s}`;
    try {
      new URL(v);
      return { value: v, kind: "url", autoPrefix: true, error: "" };
    } catch {
      return { value: v, kind: "url", autoPrefix: true, error: "链接格式不正确，无法解析域名" };
    }
  }

  return { value: s, kind: "text", autoPrefix: false, error: "" };
}

/** 下载文件名：优先用域名，退化到 qrcode + 时间戳 */
export function qrFileName(value: string): string {
  try {
    const host = new URL(value).hostname.replace(/^www\./, "");
    if (host) return `qrcode-${host.replace(/[^\w.-]/g, "_")}`;
  } catch {
    /* 非 URL，走兜底 */
  }
  return `qrcode-${Date.now()}`;
}
