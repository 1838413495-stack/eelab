import { Typography } from "antd";
import type { ReactNode } from "react";
import "./page-header.css";

/**
 * 页头：标题 + 状态徽标 + 一句说明 + 右侧操作。
 *
 * 页面标题原先挂在 Card 的头部，卡片同时承担"标题栏"和"内容容器"两件事，
 * 浅底内容区里就只剩一圈边框线。这里把标题提到页面上层，Card 只负责承载内容（`.eelab-panel`）。
 * 可见标题用 h2：h1 由外壳给出（角色工作台），未接入页头的页面仍保留同一个层级。
 * `status` 放在 h2 之外而不是标题里——标题读作"实验五 · 已下发"会把状态塞进语义标题。
 */
export default function PageHeader({
  title,
  status,
  description,
  extra,
}: {
  title: ReactNode;
  status?: ReactNode;
  description?: ReactNode;
  extra?: ReactNode;
}) {
  return (
    <div className="eelab-page-head">
      <div className="eelab-page-head-text">
        <div className="eelab-page-head-title-row">
          <h2 className="eelab-page-head-title">{title}</h2>
          {status ? <span className="eelab-page-head-status">{status}</span> : null}
        </div>
        {description ? (
          <Typography.Text className="eelab-page-head-desc" style={{ display: "block" }}>
            {description}
          </Typography.Text>
        ) : null}
      </div>
      {extra ? <div className="eelab-page-head-extra">{extra}</div> : null}
    </div>
  );
}
