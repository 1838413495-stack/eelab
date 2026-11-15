/**
 * 401 的一次性提示码：请求层清令牌后，会话失效的出口有两个（AuthBoundary 的处理器
 * 与 RequireRole 的 !token 分支），二者都会把人送回登录页，谁先落地不确定。
 * 因此把原因暂存到这里，两条出口都读同一个值，URL 就不会因为竞争而丢掉 reason。
 * 读取非破坏式（StrictMode 会双调用 render），只在登录成功时清，避免下次正常登出误显示"会话已失效"。
 */
let code: string | null = null;

export function rememberUnauthenticatedReason(value: string) {
  code = value;
}

export function currentUnauthenticatedReason(): string | null {
  return code;
}

export function clearUnauthenticatedReason() {
  code = null;
}
