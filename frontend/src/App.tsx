import { App as AntdApp, ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import { QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "react-router-dom";
import { queryClient } from "@/api/queryClient";
import { router } from "@/router";
import { antdTheme } from "@/theme/antdTheme";

export default function App() {
  return (
    <ConfigProvider locale={zhCN} theme={antdTheme}>
      {/* AntdApp 提供 message/notification 的上下文，静态方法在 React 18 并发渲染下不可靠 */}
      <AntdApp>
        <QueryClientProvider client={queryClient}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </AntdApp>
    </ConfigProvider>
  );
}
