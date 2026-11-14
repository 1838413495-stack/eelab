import { Alert, Button, Card, Skeleton, Typography } from "antd";
import type { UseQueryResult } from "@tanstack/react-query";
import { ApiError, apiErrorHint } from "@/api/envelope";

interface Props<T> {
  query: UseQueryResult<T, Error>;
  children: (data: T) => React.ReactNode;
}

/**
 * 加载/错误规范的落地点：请求层只抛 ApiError，界面统一按这里决定"给人看什么"。
 * 排障三要素 code / http_status / request_id 原样展示，request_id 可与后端日志对上。
 */
export default function RequestState<T>({ query, children }: Props<T>) {
  if (query.isPending) {
    return (
      <Card>
        <Skeleton active paragraph={{ rows: 3 }} />
      </Card>
    );
  }

  if (query.isError) {
    const error = query.error;
    const meta =
      error instanceof ApiError
        ? `code=${error.code} · http=${error.httpStatus || "—"} · request_id=${error.requestId ?? "—"}`
        : String(error);
    const waiting =
      error instanceof ApiError && error.retryAfter ? `将在 ${error.retryAfter} 秒后可重试` : null;
    return (
      <Alert
        type="error"
        showIcon
        message={apiErrorHint(error)}
        description={
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {meta}
            {waiting ? ` · ${waiting}` : ""}
          </Typography.Text>
        }
        action={
          <Button size="small" onClick={() => void query.refetch()} loading={query.isFetching}>
            重试
          </Button>
        }
      />
    );
  }

  return <>{children(query.data)}</>;
}
