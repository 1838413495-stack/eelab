import { Card, Tabs } from "antd";
import PageHeader from "@/components/PageHeader";
import ClassesPanel from "@/pages/admin/ClassesPanel";
import CoursesPanel from "@/pages/admin/CoursesPanel";
import OperationLogsPanel from "@/pages/admin/OperationLogsPanel";
import UsersPanel from "@/pages/admin/UsersPanel";

/**
 * #31 管理员工作区：账号与角色、课程、教学班、跨账号操作记录四个页签共用一套管理端布局。
 * 每个页签各自取数与失效缓存，切换页签不丢筛选；写操作完成后只失效对应模块前缀。
 */
export default function AdminHome() {
  return (
    <>
      <PageHeader
        title="用户与教学组织"
        description="角色与账号状态改动即时生效；所有写操作都进操作记录。"
      />
      <Card className="eelab-panel">
        {/* 不写 destroyOnHidden：面板切走只隐藏不卸载，页签内筛选与未提交的弹窗输入得以保留，兑现注释承诺。 */}
        <Tabs
          items={[
            { key: "users", label: "用户与角色", children: <UsersPanel /> },
            { key: "courses", label: "课程", children: <CoursesPanel /> },
            { key: "classes", label: "教学班", children: <ClassesPanel /> },
            { key: "logs", label: "操作记录", children: <OperationLogsPanel /> },
          ]}
        />
      </Card>
    </>
  );
}
