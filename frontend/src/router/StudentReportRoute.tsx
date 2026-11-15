import { lazy, Suspense } from "react";
import { Skeleton } from "antd";

/**
 * 报告详情页与撰写页合住一个懒加载边界：KaTeX 走校验路径（必要项完成度要判公式能不能解析），
 * 两页都会用到；切成独立 chunk 后，三端列表页与登录页不必为首屏下载公式渲染库。
 */
const StudentReportPage = lazy(() => import("@/pages/StudentReportPage"));

export default function StudentReportRoute() {
  return (
    <Suspense fallback={<Skeleton active paragraph={{ rows: 8 }} />}>
      <StudentReportPage />
    </Suspense>
  );
}
