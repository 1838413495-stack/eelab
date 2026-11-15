import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AutoComplete, InputNumber, Select, Space, Table, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { listOperationLogs } from "@/api/modules/operationLogs";
import type { OperationLogOut } from "@/api/modules/operationLogs";
import { listAllUsers } from "@/api/modules/users";
import RequestState from "@/components/RequestState";
import {
  actionLabel,
  ACTION_OPTIONS,
  describeTarget,
  formatDateTime,
  roleLabel,
  TARGET_TYPE_OPTIONS,
} from "@/features/admin";

export default function OperationLogsPanel() {
  const [actorUserId, setActorUserId] = useState<number | undefined>();
  const [action, setAction] = useState<string | undefined>();
  const [targetType, setTargetType] = useState<string | undefined>();
  const [targetId, setTargetId] = useState<number | null>(null);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);

  const users = useQuery({
    queryKey: ["users", "all", "ALL"],
    queryFn: ({ signal }) => listAllUsers({}, { signal }),
  });
  const logs = useQuery({
    queryKey: [
      "operation-logs",
      { actorUserId, action, targetType, targetId, page, pageSize },
    ],
    queryFn: ({ signal }) =>
      listOperationLogs(
        {
          actor_user_id: actorUserId,
          action,
          target_type: targetType,
          target_id: targetId && targetId > 0 ? targetId : undefined,
        },
        page,
        pageSize,
        signal,
      ),
  });

  /** 筛选变化必须回到第 1 页：沿用旧页码会落在空页上，看起来像“没有记录”。 */
  const reset = <T,>(setter: (value: T) => void) => (value: T) => {
    setter(value);
    setPage(1);
  };

  const columns: ColumnsType<OperationLogOut> = [
    {
      title: "时间",
      dataIndex: "created_at",
      width: 150,
      render: (value: string) => formatDateTime(value),
    },
    {
      title: "操作人",
      key: "actor",
      width: 170,
      render: (_, row) => (
        <Space orientation="vertical" size={0}>
          <Typography.Text>{row.actor_name ?? `账号 #${row.actor_user_id ?? "—"}`}</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {row.actor_role ? roleLabel(row.actor_role) : "无角色"} · #{row.actor_user_id ?? "—"}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: "动作",
      dataIndex: "action",
      width: 160,
      render: (value: string) => (
        <Space orientation="vertical" size={0}>
          <Typography.Text>{actionLabel(value)}</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {value}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: "对象",
      key: "target",
      width: 140,
      render: (_, row) => describeTarget(row),
    },
    {
      title: "请求",
      dataIndex: "request_id",
      width: 160,
      render: (value: string | null) => (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {value ?? "—"}
        </Typography.Text>
      ),
    },
  ];

  return (
    <Space orientation="vertical" size={12} style={{ width: "100%" }}>
      <Space wrap>
        <Select
          allowClear
          showSearch
          optionFilterProp="label"
          placeholder="全部操作人"
          style={{ width: 180 }}
          value={actorUserId}
          loading={users.isPending}
          options={(users.data?.items ?? []).map((user) => ({
            value: user.id,
            label: `${user.name}（${roleLabel(user.role)}）`,
          }))}
          onChange={reset(setActorUserId)}
        />
        <AutoComplete
          allowClear
          placeholder="动作，如 user.role_change"
          style={{ width: 220 }}
          value={action}
          options={ACTION_OPTIONS}
          onChange={reset(setAction)}
        />
        <Select
          allowClear
          placeholder="对象类型"
          style={{ width: 140 }}
          value={targetType}
          options={TARGET_TYPE_OPTIONS}
          onChange={reset(setTargetType)}
        />
        <InputNumber
          min={1}
          placeholder="对象 ID"
          style={{ width: 120 }}
          value={targetId}
          onChange={reset(setTargetId)}
        />
      </Space>

      <RequestState query={logs}>
        {(data) => (
          <>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              共 {data.total} 条，按时间倒序；审计记录只读，不能删除或改写。
            </Typography.Text>
            <Table<OperationLogOut>
              size="small"
              rowKey="id"
              dataSource={data.items}
              columns={columns}
              scroll={{ x: 860 }}
              pagination={{
                current: data.page,
                pageSize: data.page_size,
                total: data.total,
                showSizeChanger: true,
                showTotal: (total) => `共 ${total} 条`,
                onChange: (nextPage, nextSize) => {
                  setPage(nextPage);
                  setPageSize(nextSize);
                },
              }}
              expandable={{
                expandedRowRender: (row) => (
                  <pre
                    style={{
                      margin: 0,
                      fontSize: 12,
                      whiteSpace: "pre-wrap",
                      wordBreak: "break-all",
                    }}
                  >
                    {row.detail ? JSON.stringify(row.detail, null, 2) : "无附加载荷"}
                  </pre>
                ),
              }}
              locale={{ emptyText: "没有符合条件的操作记录" }}
            />
          </>
        )}
      </RequestState>
    </Space>
  );
}
