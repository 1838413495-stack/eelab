import { useQuery } from "@tanstack/react-query";
import { Card, Tag, Typography } from "antd";
import { listReviewQueue } from "@/api/modules/reviews";
import RequestState from "@/components/RequestState";
import PlaceholderRows, { PlaceholderRow } from "@/components/PlaceholderRows";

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
          <>
            <Typography.Text strong>待复核（{page.total}）</Typography.Text>
            <PlaceholderRows
              empty="队列是空的"
              rows={page.items.map((item) => (
                <PlaceholderRow key={item.report_id}>
                  <Typography.Text>
                    报告 #{item.report_id} · {item.student_name}
                  </Typography.Text>
                  <Typography.Text type="secondary">
                    <Tag variant="filled">{item.status}</Tag>AI 进度 {item.ai_progress}%
                  </Typography.Text>
                </PlaceholderRow>
              ))}
            />
          </>
        )}
      </RequestState>
    </Card>
  );
}
