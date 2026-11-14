import { useQuery } from "@tanstack/react-query";
import { Card, List, Tag, Typography } from "antd";
import { listReviewQueue } from "@/api/modules/reviews";
import RequestState from "@/components/RequestState";

/** 教师端首页占位：批阅工作台归 #29，本页只把复核队列拉通到请求层。 */
export default function TeacherHome() {
  const queue = useQuery({
    queryKey: ["reviews", "queue"],
    queryFn: () => listReviewQueue(),
  });

  return (
    <Card title="教师端 · 复核队列">
      <RequestState query={queue}>
        {(page) => (
          <List
            header={<Typography.Text strong>待复核（{page.total}）</Typography.Text>}
            dataSource={page.items}
            locale={{ emptyText: "队列是空的" }}
            renderItem={(item) => (
              <List.Item>
                <Typography.Text>
                  报告 #{item.report_id} · {item.student_name}
                </Typography.Text>
                <Typography.Text type="secondary">
                  <Tag bordered={false}>{item.status}</Tag>AI 进度 {item.ai_progress}%
                </Typography.Text>
              </List.Item>
            )}
          />
        )}
      </RequestState>
    </Card>
  );
}
