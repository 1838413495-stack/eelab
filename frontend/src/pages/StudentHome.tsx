import { useQuery } from "@tanstack/react-query";
import { Card, Typography } from "antd";
import { listExperiments } from "@/api/modules/experiments";
import { fetchMyGrades } from "@/api/modules/grades";
import RequestState from "@/components/RequestState";
import PlaceholderRows, { PlaceholderRow } from "@/components/PlaceholderRows";

/** 学生端首页占位：真页归 #21，本页只证明请求层与三端布局跑通。 */
export default function StudentHome() {
  const experiments = useQuery({
    queryKey: ["experiments", "list"],
    queryFn: () => listExperiments(),
  });
  const grades = useQuery({ queryKey: ["grades", "me"], queryFn: fetchMyGrades });

  return (
    <Card title="学生端 · 实验任务与成绩">
      <RequestState query={experiments}>
        {(page) => (
          <>
            <Typography.Text strong>实验任务（{page.total}）</Typography.Text>
            <PlaceholderRows
              empty="暂无下发的实验任务"
              rows={page.items.map((item) => (
                <PlaceholderRow key={item.experiment_id}>
                  <Typography.Text>{item.title}</Typography.Text>
                  <Typography.Text type="secondary">
                    {item.status} · 截止 {item.due_at ?? "未设置"}
                  </Typography.Text>
                </PlaceholderRow>
              ))}
            />
          </>
        )}
      </RequestState>
      <RequestState query={grades}>
        {(rows) => (
          <>
            <Typography.Text strong>成绩反馈（{rows.length}）</Typography.Text>
            <PlaceholderRows
              empty="还没有已发布的成绩"
              rows={rows.map((row) => (
                <PlaceholderRow key={row.experiment_id}>
                  <Typography.Text>{row.title}</Typography.Text>
                  <Typography.Text type="secondary">
                    {row.state === "PUBLISHED" ? `${row.score ?? "—"} 分` : "未发布"}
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
