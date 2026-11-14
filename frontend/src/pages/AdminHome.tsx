import { useQuery } from "@tanstack/react-query";
import { Card, List, Typography } from "antd";
import { listCourses } from "@/api/modules/teaching";
import RequestState from "@/components/RequestState";

/** 管理员端首页占位：用户与教学组织管理归 #31，本页只验证管理端能取到数据。 */
export default function AdminHome() {
  const courses = useQuery({ queryKey: ["teaching", "courses"], queryFn: () => listCourses() });

  return (
    <Card title="管理员端 · 课程">
      <RequestState query={courses}>
        {(page) => (
          <List
            header={<Typography.Text strong>课程（{page.total}）</Typography.Text>}
            dataSource={page.items}
            locale={{ emptyText: "还没有课程" }}
            renderItem={(item) => (
              <List.Item>
                <Typography.Text>
                  {item.code} {item.name}
                </Typography.Text>
                <Typography.Text type="secondary">
                  {item.credit ?? "—"} 学分
                </Typography.Text>
              </List.Item>
            )}
          />
        )}
      </RequestState>
    </Card>
  );
}
