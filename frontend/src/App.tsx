import { Suspense, lazy, useEffect, useState } from "react";
import { Routes, Route, useLocation } from "react-router-dom";
import Nav from "./common/Nav";
import Footer from "./common/Footer";
import Portal from "./portal/Portal";
import Deals from "./deals/Deals";
import { RouteFallback } from "./common/State";
import { api } from "./lottery/api";
import { LotteryInfo } from "./lottery/types";
import { LotteryCtx } from "./lottery/context";
import { ThemeCtx, useThemeState } from "./common/useTheme";
import { usePageTrack } from "./common/usePageTrack";

/**
 * 路由级代码分割。
 *
 * ⚠️ 新增产品时：本文件的 `<Route>` + `common/apps.ts` 的 `APPS` 两处即可，
 * 导航组由 `Nav` 从注册表推导，不需要再改 Nav。
 *
 * 为什么必须拆（2026-10-29 实测，改回单个 import 前先复读）：
 *   改造前 15 个路由全是静态 import → 一个 1.24 MB 的 bundle（gzip 362 KB），
 *   而 recharts（/access 图表、/lottery 走势）和 react-markdown + remark/rehype
 *   （/tools 排版）两坨几乎占了六成。**任何一页都要先把它们下完**，实测
 *   首屏 JS 下载 4.16 s，占 /deals 7.3 s 总耗时的 57%。
 *   → 除门户首页（Portal，首屏必看）外全部改按需加载，未访问的页面一条字节不下。
 *
 * ⚠️ 别把 Portal / Deals 也改成 lazy：
 *   - Portal 是 `/` 的落地页，多一次 chunk 往返等于把首屏最关键的渲染往后推一个 RTT
 *     （当前链路 RTT 244 ms）。
 *   - Deals 是本站最高频页，实测懒加载时它还要额外拉 2 个 lucide 图标碎片 chunk
 *     （flame / clock，各不到 1 kB），三个请求排队把出列表拖到 2.7 s。它本身只有
 *     4.2 kB gzip，并进入口更划算 —— 代价是首页多下 4 kB，换来少三个 RTT。
 */
const Home = lazy(() => import("./lottery/pages/Home"));
const History = lazy(() => import("./lottery/pages/History"));
const Predict = lazy(() => import("./lottery/pages/Predict"));
const Algorithms = lazy(() => import("./lottery/pages/Algorithms"));
const HanziPlayer = lazy(() => import("./hanzi/HanziPlayer"));
const PinziPlayer = lazy(() => import("./pinzi/PinziPlayer"));
const Trigger = lazy(() => import("./trigger/Trigger"));
const BabySong = lazy(() => import("./babysong/BabySong"));
const BabySongAdmin = lazy(() => import("./babysong/BabySongAdmin"));
const StoryPage = lazy(() => import("./story/Story"));
const StoryAdmin = lazy(() => import("./story/StoryAdmin"));
const Access = lazy(() => import("./access/Access"));
const Tools = lazy(() => import("./tools/Tools"));
const DealsAdmin = lazy(() => import("./deals/DealsAdmin"));
const CT = lazy(() => import("./ct/CT"));
const CTAdmin = lazy(() => import("./ct/CTAdmin"));
const WorkBuddy = lazy(() => import("./workbuddy/WorkBuddy"));
const DshReleases = lazy(() => import("./dsh/Releases"));
const DshAdmin = lazy(() => import("./dsh/DshAdmin"));
const QaModeIndexes = lazy(() => import("./dsh_qa_mode/QaModeIndexes"));

export default function App() {
  const [lotteries, setLotteries] = useState<LotteryInfo[]>([]);
  const [key, setKey] = useState("ssq");
  const theme = useThemeState();
  // 路由切换时 key 变化 → 内容容器重挂载，统一播放页面入场动画
  const location = useLocation();
  const pageKey = location.pathname;
  // 页面级访问埋点（访问管理 /access 的数据来源之一；自动化环境自动跳过）
  usePageTrack();

  useEffect(() => {
    api.lotteries().then(setLotteries).catch(() => {
      setLotteries([
        { key: "ssq", name: "双色球", org: "中国福利彩票", red_label: "红球", blue_label: "蓝球" },
        { key: "dlt", name: "大乐透", org: "中国体育彩票", red_label: "前区", blue_label: "后区" },
      ]);
    });
  }, []);

  // 注：不再做「空闲时预取某个页面的 chunk」。Deals 已并进入口（见文件顶部注释），
  // 其余页面都是低频入口，无条件预取等于给每个访问者白送一次请求。

  return (
    <ThemeCtx.Provider value={theme}>
      <LotteryCtx.Provider value={{ lotteries, key, setKey }}>
        <div className="bg-aurora min-h-screen">
          <Nav />
          <main className="mx-auto max-w-6xl px-5 pb-10">
            <div key={pageKey} className="anim-page-in">
              {/* Suspense 放在 key 容器内：路由切换时容器重挂载，fallback 才会跟着重新走一遍，
                  否则从 A 页切到慢 chunk 的 B 页时，A 的内容会一直挂着不消失。 */}
              <Suspense fallback={<RouteFallback />}>
                <Routes>
                  <Route path="/" element={<Portal />} />
                  <Route path="/lottery" element={<Home />} />
                  <Route path="/history" element={<History />} />
                  <Route path="/predict" element={<Predict />} />
                  <Route path="/algorithms" element={<Algorithms />} />
                  <Route path="/hanzi" element={<HanziPlayer />} />
                  <Route path="/pinzi" element={<PinziPlayer />} />
                  <Route path="/trigger" element={<Trigger />} />
                  <Route path="/babysong" element={<BabySong />} />
                  <Route path="/babysong-admin" element={<BabySongAdmin />} />
                  <Route path="/story" element={<StoryPage />} />
                  <Route path="/story-admin" element={<StoryAdmin />} />
                  <Route path="/access" element={<Access />} />
                  <Route path="/tools" element={<Tools />} />
                  <Route path="/deals" element={<Deals />} />
                  <Route path="/deals-admin" element={<DealsAdmin />} />
                  <Route path="/ct" element={<CT />} />
                  <Route path="/ct-admin" element={<CTAdmin />} />
                  <Route path="/workbuddy" element={<WorkBuddy />} />
                  <Route path="/dsh" element={<DshReleases />} />
                  <Route path="/dsh-admin" element={<DshAdmin />} />
                  <Route path="/dsh-qa-mode" element={<QaModeIndexes />} />
                  {/* 兼容旧链接：/ 原为彩票首页，现统一指向聚合门户 */}
                  <Route path="*" element={<Portal />} />
                </Routes>
              </Suspense>
            </div>
          </main>
          <Footer />
        </div>
      </LotteryCtx.Provider>
    </ThemeCtx.Provider>
  );
}
