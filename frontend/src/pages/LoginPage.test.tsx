// @vitest-environment jsdom
import { App } from "antd";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import LoginPage from "@/pages/LoginPage";

vi.mock("@/api/modules/auth", () => ({ login: vi.fn() }));

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <App>
        <MemoryRouter>
          <LoginPage />
        </MemoryRouter>
      </App>
    </QueryClientProvider>,
  );
}

beforeAll(() => {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    value: (query: string) =>
      ({
        matches: false,
        media: query,
        onchange: null,
        addListener: () => {},
        removeListener: () => {},
        addEventListener: () => {},
        removeEventListener: () => {},
        dispatchEvent: () => false,
      }) as unknown as MediaQueryList,
  });
  class Observer {
    observe(): void {}

    unobserve(): void {}

    disconnect(): void {}
  }
  vi.stubGlobal("ResizeObserver", Observer);
});

afterEach(cleanup);

describe("登录页凭据口径（#20）", () => {
  it("只说明登录方式，不展示任何演示账号或口令", async () => {
    const { container } = renderPage();

    expect(await screen.findByText("统一身份认证登录")).toBeTruthy();
    expect(screen.getByText(/账号开通与演示凭据请查阅部署说明/)).toBeTruthy();

    const text = container.textContent ?? "";
    expect(text).not.toContain("演示账号");
    expect(text).not.toContain("口令任意");
    expect(text).not.toContain("2024001");
    // UX 收口：无端点/无处理器的装饰性交互不留存。
    expect(text).not.toContain("手机验证码");
    expect(text).not.toContain("记住密码");
    expect(text).not.toContain("忘记密码");
  });
});
