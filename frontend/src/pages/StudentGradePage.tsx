import { Link, useParams } from "react-router-dom";
import { Card, Empty, Progress, Space, Typography } from "antd";
import { useQuery } from "@tanstack/react-query";
import PageHeader from "@/components/PageHeader";
import RequestState from "@/components/RequestState";
import { listMyGrades } from "@/api/modules/grades";
import { formatDateTime } from "@/features/datetime";

/**
 * 学生成绩反馈页（#25）。数据来自真端点 GET /grades/me 的发布快照，按 experiment_id 过滤。
 * 展示维度得分、总分、教师评语；AI 建议分与置信度不出现（#41 §4.1）。
 */
export default function StudentGradePage() {
  const { experimentId } = useParams();
  const target = Number(experimentId);

  const grades = useQuery({
    queryKey: ["grades", "me"],
    queryFn: ({ signal }) => listMyGrades({ signal }),
    enabled: Number.isInteger(target) && target > 0,
  });

  return (
    <div style={{ width: "100%", maxWidth: 720, margin: "0 auto" }}>
      <PageHeader
        title="成绩反馈"
        description="成绩来自教师确认后的发布快照；AI 建议分与置信度不向学生展示（#41 §4.1）。"
        extra={
          <Link to="/student">
            <Typography.Link>返回实验任务</Typography.Link>
          </Link>
        }
      />
      <RequestState query={grades}>
        {(page) => {
          const data = page.items.find((item) => item.experiment_id === target);
          if (!data) {
            return (
              <Card className="eelab-panel">
                <Empty description="该实验还没有已发布的成绩；成绩发布后这里会自动更新" />
              </Card>
            );
          }
          const dimensions = data.dimensions ?? [];
          const comments = data.comments ?? [];
          return (
            <Space orientation="vertical" size={16} style={{ width: "100%" }}>
              <Card className="eelab-panel">
                <Typography.Text type="secondary">
                  {data.experiment_title}（实验 {data.experiment_id}）· 发布于{" "}
                  {formatDateTime(data.published_at)}
                </Typography.Text>
                <div
                  className="eelab-num"
                  style={{ fontSize: 32, fontWeight: 600, color: "var(--eelab-color-brand-primary)" }}
                >
                  {data.total_score}{" "}
                  <Typography.Text type="secondary" style={{ fontSize: 16 }}>
                    / {data.rubric_total_score}
                  </Typography.Text>
                </div>
              </Card>

              <Card className="eelab-panel" title="维度得分">
                {dimensions.length === 0 ? (
                  <Typography.Text type="secondary">本次发布未附维度明细，总分以发布快照为准。</Typography.Text>
                ) : (
                  <Space orientation="vertical" size={12} style={{ width: "100%" }}>
                    {dimensions.map((d) => (
                      <div key={d.key}>
                        <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 4 }}>
                          <Typography.Text strong>{d.name}</Typography.Text>
                          <Typography.Text type="secondary">权重 {d.weight_percent}%</Typography.Text>
                        </div>
                        {/* 快照缺 max_score 时不猜满分：只给文字分，不画可能错误的进度条。 */}
                        {d.max_score !== null && Number(d.max_score) > 0 ? (
                          <Progress
                            aria-label={`${d.name} 得分率`}
                            percent={Math.round((Number(d.score) / Number(d.max_score)) * 100)}
                            steps={10}
                            strokeColor="var(--eelab-color-brand-primary)"
                          />
                        ) : null}
                        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                          {d.score} / {d.max_score ?? "满分未记录"}
                        </Typography.Text>
                      </div>
                    ))}
                  </Space>
                )}
              </Card>

              <Card className="eelab-panel" title="教师评语">
                {comments.length === 0 ? (
                  <Typography.Text type="secondary">教师本次未写可见评语。</Typography.Text>
                ) : (
                  <Space orientation="vertical" size={8}>
                    {comments.map((c, i) => (
                      <Typography.Text key={i}>{c.content}</Typography.Text>
                    ))}
                  </Space>
                )}
              </Card>
            </Space>
          );
        }}
      </RequestState>
    </div>
  );
}
