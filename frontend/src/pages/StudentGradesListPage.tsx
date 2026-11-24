import { Link } from "react-router-dom";
import { Card, Empty, List, Space, Typography } from "antd";
import { useQuery } from "@tanstack/react-query";
import PageHeader from "@/components/PageHeader";
import RequestState from "@/components/RequestState";
import { listMyGrades } from "@/api/modules/grades";
import { formatDateTime } from "@/features/datetime";

/**
 * 学生成绩列表（#25 动线）：GET /grades/me 的已发布批次一览，点行进单实验反馈详情。
 * 只列真发布过的成绩；未发布实验在「实验任务与报告」页看状态即可，不在此造空行。
 */
export default function StudentGradesListPage() {
  const grades = useQuery({
    queryKey: ["grades", "me"],
    queryFn: ({ signal }) => listMyGrades({ signal }),
  });

  return (
    <>
      <PageHeader
        title="成绩反馈"
        description="只列教师已发布的成绩；未发布的实验在「实验任务与报告」看提交状态即可。"
      />
      <Card className="eelab-panel">
        <RequestState query={grades}>
          {(page) =>
            page.items.length === 0 ? (
              <Empty description="还没有已发布的成绩；教师确认并发布后这里会出现">
                <Link to="/student">
                  <Typography.Link>返回实验任务</Typography.Link>
                </Link>
              </Empty>
            ) : (
              <List
                header={
                  <Typography.Title level={3} style={{ fontSize: 16, marginBottom: 0 }}>
                    已发布成绩（{page.items.length}）
                  </Typography.Title>
                }
                dataSource={page.items}
                renderItem={(item) => (
                  <List.Item
                    key={item.publication_id}
                    actions={[
                      <Link key="open" to={`/student/grades/${item.experiment_id}`}>
                        查看详情
                      </Link>,
                    ]}
                  >
                    <List.Item.Meta
                      title={item.experiment_title}
                      description={
                        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                          发布于 {formatDateTime(item.published_at)}
                        </Typography.Text>
                      }
                    />
                    <Space size={6}>
                      <Typography.Text className="eelab-num" strong style={{ fontSize: 20 }}>
                        {item.total_score}
                      </Typography.Text>
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        / {item.rubric_total_score}
                      </Typography.Text>
                    </Space>
                  </List.Item>
                )}
              />
            )
          }
        </RequestState>
      </Card>
    </>
  );
}
