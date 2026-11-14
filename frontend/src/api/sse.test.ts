import { describe, expect, it } from "vitest";
import { parseSseFrame, splitSseFrames } from "@/api/sse";

describe("parseSseFrame", () => {
  it("解析带事件名的单帧", () => {
    expect(parseSseFrame('event: progress\ndata: {"id":1,"progress":20}')).toEqual({
      event: "progress",
      data: '{"id":1,"progress":20}',
    });
  });

  it("无 event 字段时事件名默认 message", () => {
    expect(parseSseFrame('data: {"id":2}')).toEqual({ event: "message", data: '{"id":2}' });
  });

  it("心跳注释帧不发事件", () => {
    expect(parseSseFrame(": heartbeat")).toBeNull();
  });

  it("多行 data 以换行拼接", () => {
    expect(parseSseFrame("event: progress\ndata: a\ndata: b")).toEqual({
      event: "progress",
      data: "a\nb",
    });
  });

  it("冒号后的单个前导空格属于分隔符，需剥掉", () => {
    expect(parseSseFrame("data:  x")).toEqual({ event: "message", data: " x" });
  });

  it("只有事件名没有 data 时不发事件", () => {
    expect(parseSseFrame("event: ping")).toBeNull();
  });
});

describe("splitSseFrames", () => {
  it("按空行切完整帧，残段留给下次", () => {
    expect(splitSseFrames("a\n\nb\n\nc")).toEqual({ frames: ["a", "b"], rest: "c" });
  });

  it("统一 \\r\\n 与 \\r 换行后再切", () => {
    expect(splitSseFrames("event: done\r\ndata: {}\r\n\r\nrest")).toEqual({
      frames: ["event: done\ndata: {}"],
      rest: "rest",
    });
  });

  it("注释心跳自成完整帧，解析时不发事件", () => {
    const { frames } = splitSseFrames(": heartbeat\n\nevent: progress\ndata: {}\n\n");
    expect(frames).toEqual([": heartbeat", "event: progress\ndata: {}"]);
    expect(parseSseFrame(frames[0])).toBeNull();
    expect(parseSseFrame(frames[1])).toEqual({ event: "progress", data: "{}" });
  });

  it("未闭合的尾段留在 rest，不提前当完整帧", () => {
    expect(splitSseFrames(": heartbeat\n\nevent: progress\ndata: {}")).toEqual({
      frames: [": heartbeat"],
      rest: "event: progress\ndata: {}",
    });
  });
});
