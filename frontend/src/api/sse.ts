/**
 * 基于 fetch 的 SSE 读取器。后端事件流带 Bearer 鉴权，EventSource 发不出自定义头，
 * 因此这里用 fetch + ReadableStream 手搓帧解析。事件契约见 docs/api-conventions.md 第 9 节：
 * 事件名固定 progress/done/failed，`: heartbeat` 是保活注释帧，终局帧后服务端收线。
 */

export interface SseEvent {
  event: string;
  data: string;
}

export interface SseCallbacks {
  /** 每解析出一个完整事件帧回调一次；`event` 缺省为 "message"。 */
  onEvent: (event: SseEvent) => void;
  /** 流正常结束（服务端收线）。终局帧之后到这里属预期；非终局到此说明断流。 */
  onClose: () => void;
  /** 连接建立失败或读取中断（非主动 abort）。重连策略由调用方决定。 */
  onError: (error: unknown) => void;
}

/** 把累积缓冲切成完整帧：以空行分隔，返回已完整帧与待缓冲的残段。统一换行后再切。 */
export function splitSseFrames(buffer: string): { frames: string[]; rest: string } {
  const normalized = buffer.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  const parts = normalized.split("\n\n");
  const rest = parts.pop() ?? "";
  return { frames: parts, rest };
}

/**
 * 解析单帧文本为 {event, data}。忽略 `:` 开头的注释/心跳行；多行 data 以 \n 拼接；
 * 只有注释或空内容时返回 null（不发事件）。
 */
export function parseSseFrame(frame: string): SseEvent | null {
  let event = "message";
  const dataLines: string[] = [];
  for (const line of frame.split("\n")) {
    if (!line || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    // 规范：冒号后的单个前导空格属于值，需剥掉；无冒号则值为空串。
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "data") dataLines.push(value);
    // id / retry 字段本读取器不消费：重连由调用方的退避策略统一处理。
  }
  if (dataLines.length === 0) return null;
  return { event, data: dataLines.join("\n") };
}

/**
 * 打开一次 SSE 连接。返回的 promise 在流结束或出错后落定；用 signal 主动中止。
 * 不在这里做重连——是否重连取决于"是否收到终局帧"，那是调用方的状态机。
 */
export async function openSse(
  url: string,
  headers: Record<string, string>,
  callbacks: SseCallbacks,
  signal: AbortSignal,
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(url, { headers, signal });
  } catch (error) {
    if (signal.aborted) return;
    callbacks.onError(error);
    return;
  }

  if (!response.ok || !response.body) {
    callbacks.onError(new Error(`SSE 连接失败：HTTP ${response.status}`));
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const { frames, rest } = splitSseFrames(buffer);
      buffer = rest;
      for (const frame of frames) {
        const parsed = parseSseFrame(frame);
        if (parsed) callbacks.onEvent(parsed);
      }
    }
    // 收尾：残段里若还有未以空行结束的完整帧（服务端最后一帧没补空行），也解析出来。
    const tail = parseSseFrame(buffer);
    if (tail) callbacks.onEvent(tail);
    callbacks.onClose();
  } catch (error) {
    if (signal.aborted) return;
    callbacks.onError(error);
  }
}
