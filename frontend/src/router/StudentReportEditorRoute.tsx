import { lazy, Suspense } from "react";
import { Skeleton } from "antd";

/**
 * 撰写页单独切一个 chunk：Tiptap 连同 ProseMirror 是这一页才有的重量，
 * 三端列表页不该为它买单。路由表本身只认这一个组件，延迟加载的写法留在这里。
 */
const StudentReportEditorPage = lazy(() => import("@/pages/StudentReportEditorPage"));

export default function StudentReportEditorRoute() {
  return (
    <Suspense fallback={<Skeleton active paragraph={{ rows: 6 }} />}>
      <StudentReportEditorPage />
    </Suspense>
  );
}
