import { useQuery } from "@tanstack/react-query";
import { Alert, Divider, Typography } from "antd";
import { MOCK_MODULES } from "@/api/config";
import { fetchMeta } from "@/api/modules/meta";
import RequestState from "@/components/RequestState";

/**
 * 后端在线情况与"哪些接口还是假的"——这两件事在骨架期必须由界面自己说清楚，
 * 否则评审很容易把 mock 数据当成已实现功能验收。
 */
export default function ServiceStrip() {
  const meta = useQuery({ queryKey: ["meta"], queryFn: fetchMeta, retry: false });

  return (
    <div style={{ marginTop: 24 }}>
      <Divider style={{ marginBlock: 12 }} />
      <RequestState query={meta}>
        {(info) => (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            后端 {info.app} {info.version}（{info.env} @ {info.commit.slice(0, 7)}）· 已挂载模块：
            {info.modules.map((module) => module.name).join("、") || "无"}
          </Typography.Text>
        )}
      </RequestState>
      {MOCK_MODULES.length > 0 ? (
        <Alert
          style={{ marginTop: 8 }}
          type="warning"
          showIcon
          message={`本地 mock 接管模块：${MOCK_MODULES.join("、")}`}
          description="默认只列 main 的 openapi 快照里还没有端点的模块；把 auth、meta 也加进来是为了脱离后端跑演示。假数据在 src/mocks/handlers。"
        />
      ) : null}
    </div>
  );
}
