/**
 * 二维码图片渲染（全站唯一入口）。
 *
 * 为什么抽出来：`/tools` 的二维码 tab 与 `/ct` 检查结果的「影像链接」都要出码，
 * 两处各写一遍 `QRCode.toDataURL({...})` 就等着参数漂移 —— 一边 margin 1、
 * 一边暗色主题下反了色，扫码成功率就会不一样。
 *
 * 固定项（**不要调用方覆盖**）：
 * - 浅色底 `#ffffff` / 深色 `#000000`：夜间模式下也必须白底黑码，反色识别率明显下降；
 * - `margin: 2`：二维码四周至少留 2 个模块宽静区，微信扫一扫靠它定位。
 */
import QRCode from "qrcode";

export type QrLevel = "L" | "M" | "Q" | "H";

export interface QrImageOptions {
  /** 输出图片边长（px），默认 512 */
  size?: number;
  /** 容错级别，默认 M（15%） */
  level?: QrLevel;
}

/** 生成二维码 PNG 的 dataURL；内容超容量时 reject。 */
export function qrDataUrl(text: string, opts: QrImageOptions = {}): Promise<string> {
  return QRCode.toDataURL(text, {
    width: opts.size ?? 512,
    margin: 2,
    errorCorrectionLevel: opts.level ?? "M",
    color: { dark: "#000000", light: "#ffffff" },
  });
}
