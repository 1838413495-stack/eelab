import { useQuery } from "@tanstack/react-query";
import { Card, Typography } from "antd";
import { listCourses } from "@/api/modules/teaching";
import RequestState from "@/components/RequestState";
import PlaceholderRows, { PlaceholderRow } from "@/components/PlaceholderRows";

/** 管理员端首页占位：用户与教学组织管理归 #31，本页只验证管理端能取到数据。 */
export default function AdminHome() {
  const courses = useQuery({ queryKey: ["teaching", "courses"], queryFn: () => listCourses() });

  return (
    <Card title="管理员端 · 课程">
      <RequestState query={courses}>
        {(page) => (
          <>
            <Typography.Text strong>课程（{page.total}）</Typography.Text>
            <PlaceholderRows
              empty="还没有课程"
              rows={page.items.map((item) => (
                <PlaceholderRow key={item.course_id}>
                  <Typography.Text>
                    {item.code} {item.name}
                  </Typography.Text>
                  <Typography.Text type="secondary">{item.credit ?? "—"} 学分</Typography.Text>
                </PlaceholderRow>
              ))}
            />
          </>
        )}
      </RequestState>
    </Card>
  );
}
