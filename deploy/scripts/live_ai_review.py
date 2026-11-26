#!/usr/bin/env python3
"""真实模型供应商端到端联调与实测（issue #72）。

前置（与 seed 演示同一套环境，但 `AI_*_API_KEY` 必须是真密钥）：

    cd deploy && cp .env.example .env   # 填 AI_OPENAI_API_KEY 或 AI_ANTHROPIC_API_KEY
    docker compose up -d --build
    sh scripts/seed.sh

用法：

    python3 deploy/scripts/live_ai_review.py --dir ./real-reports

脚本走的是与前端完全相同的 HTTP 链路：教师登录 → 上传真实报告原件 → 导入 →
等解析 → POST /ai-reviews/jobs → 轮询进度（--sse 改走事件流）→ 教师复核（采纳
AI 建议分，缺分按 --missing-score-ratio 补）→ 确认 → 建批 → 发布。
结束后从 ai_model_call_logs 汇总耗时/token/成本/失败分类，并统计需人工比例，
打印可直接贴进 issue 的结论块。

口令与密钥一律来自环境变量或 deploy/.env，脚本里不写死任何生产凭证；
默认的 demo-teacher1 是 seed 的演示账号，只活在这个可丢弃的编排卷里。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

DEPLOY_DIR = Path(__file__).resolve().parents[1]
API = "/api/v1"
MIME_BY_SUFFIX = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
}


def compose(*args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            ["docker", "compose", *args],
            cwd=DEPLOY_DIR,
            capture_output=True,
            text=True,
            env={**os.environ},
        )
    except FileNotFoundError:
        # CLI 缺失（Docker Desktop 未装/被裁）时返回非零而非抛异常，调用方走各自的兜底路径。
        return subprocess.CompletedProcess(
            ["docker", "compose", *args], 127, "", "docker 不可用"
        )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"docker compose {' '.join(args)} 失败：{result.stdout}{result.stderr}"
        )
    return result


def load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def base_url(explicit: str | None) -> str:
    if explicit:
        return explicit.rstrip("/")
    # 优先走 nginx：SSE 与签名地址都经过和生产一致的转发路径，联调结论才对生产成立。
    result = compose("port", "nginx", "80")
    line = result.stdout.strip().splitlines()
    if result.returncode == 0 and line:
        host, _, port = line[0].rpartition(":")
        return f"http://{host or '127.0.0.1'}:{port}"
    return "http://127.0.0.1:8080"


class Api:
    def __init__(self, root: str, timeout: float = 30.0) -> None:
        self.root = root
        self.timeout = timeout
        self.token: str | None = None

    def call(
        self,
        method: str,
        path: str,
        body: dict[str, object] | None = None,
        *,
        absolute: bool = False,
        headers: dict[str, str] | None = None,
        raw: bytes | None = None,
        timeout: float | None = None,
    ) -> tuple[int, object, str]:
        url = path if absolute else f"{self.root}{API}{path}"
        request = urllib.request.Request(
            url,
            data=raw
            if raw is not None
            else (json.dumps(body).encode() if body is not None else None),
            method=method,
        )
        if raw is None and body is not None:
            request.add_header("Content-Type", "application/json")
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(
                request, timeout=timeout or self.timeout
            ) as response:
                text = response.read().decode("utf-8", "replace")
                status = response.status
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8", "replace")
            status = exc.code
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise SystemExit(f"请求失败 {url}: {exc}") from exc
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            payload = None
        return status, payload, text

    def data(
        self,
        method: str,
        path: str,
        body: dict[str, object] | None = None,
        **kw: object,
    ):
        status, payload, text = self.call(method, path, body, **kw)  # type: ignore[arg-type]
        if status >= 400 or not isinstance(payload, dict) or "data" not in payload:
            raise SystemExit(f"{method} {path} → HTTP {status}: {text[:300]}")
        return payload["data"]


def login(api: Api, email: str, password: str) -> None:
    api.token = str(
        api.data("POST", "/auth/login", {"login": email, "password": password})["token"]
    )
    print(f"登录成功：{email}", flush=True)


def pick_experiment(api: Api, explicit: int | None) -> int:
    if explicit:
        return explicit
    page = api.data("GET", "/experiments?page=1&pageSize=50")
    rows = page.get("items") or []
    if not rows:
        raise SystemExit("教师名下没有实验任务：先跑 sh deploy/scripts/seed.sh")
    # 导入鉴权要求"实验班级 ∩ 教师班级"非空（reports/service.py），列表可见不等于可导入：
    # 直接取 rows[0] 会撞上无班级或未下发到本教师班级的实验，POST /reports/import 必然 403。
    me = api.data("GET", "/auth/me")
    actor_classes = set(me.get("class_ids") or [])
    is_admin = str(me.get("role", "")).upper() == "ADMIN"
    importable = [
        e
        for e in rows
        if is_admin or actor_classes & {int(c) for c in (e.get("class_ids") or [])}
    ]
    if not importable:
        raise SystemExit(
            f"可见实验都不在教师 {sorted(actor_classes)} 的可导入班级范围内：先下发实验到班级或跑 seed"
        )
    # PUBLISHED 优先：已下发才有学生提交，未分班的 DRAFT 留作最后兜底。
    importable.sort(key=lambda e: (str(e.get("status")) != "PUBLISHED", int(e["id"])))
    chosen = importable[0]
    print(f"自动选择实验任务 #{chosen['id']} {chosen.get('title')}", flush=True)
    return int(chosen["id"])


def upload_report_file(api: Api, path: Path) -> int:
    content_type = MIME_BY_SUFFIX.get(path.suffix.lower())
    if content_type is None:
        raise SystemExit(f"不支持的报告文件格式：{path}（仅 docx/pdf）")
    plan = api.data(
        "POST",
        "/files/uploads",
        {
            "name": path.name,
            "content_type": content_type,
            "size_bytes": path.stat().st_size,
            "category": "REPORT",
            "visibility": "PRIVATE",
        },
    )
    body = path.read_bytes()
    headers = dict(plan["headers"])
    upload_id = int(plan["file"]["file_id"])
    if plan["mode"] == "DIRECT":
        status, _, text = api.call(
            "PUT",
            str(plan["url"]),
            raw=body,
            headers=headers,
            absolute=True,
            timeout=180,
        )
        if status >= 400:
            raise SystemExit(f"直传 {path.name} 失败 HTTP {status}: {text[:200]}")
        api.data("POST", f"/files/uploads/{upload_id}/complete")
    else:
        status, _, text = api.call(
            "PUT", f"/files/uploads/{upload_id}", raw=body, headers=headers, timeout=180
        )
        if status >= 400:
            raise SystemExit(f"代理上传 {path.name} 失败 HTTP {status}: {text[:200]}")
    print(f"上传完成：{path.name} → file_id={upload_id}", flush=True)
    return upload_id


def wait_reports_parsed(api: Api, report_ids: list[int], timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    pending = set(report_ids)
    while pending and time.monotonic() < deadline:
        for report_id in sorted(pending):
            row = api.data("GET", f"/reports/{report_id}")
            status = str(row.get("status"))
            if status == "PARSE_FAILED":
                raise SystemExit(f"报告 {report_id} 解析失败，先查 /reports/anomalies")
            if status != "PARSING":
                pending.discard(report_id)
        if pending:
            time.sleep(3)
    if pending:
        raise SystemExit(f"等待解析超时，仍有：{sorted(pending)}")
    print(f"{len(report_ids)} 份报告解析到位", flush=True)


def run_review_job(
    api: Api, report_ids: list[int], use_sse: bool, timeout_s: float
) -> float:
    started = time.monotonic()
    job = api.data("POST", "/ai-reviews/jobs", {"report_ids": report_ids})
    job_id = int(job["id"])
    print(f"评阅作业 #{job_id} 已受理（{len(report_ids)} 份）", flush=True)
    deadline = started + timeout_s
    last_line = ""
    while time.monotonic() < deadline:
        if use_sse:
            snapshot = stream_once(api, job_id, min(30.0, deadline - time.monotonic()))
        else:
            snapshot = api.data("GET", f"/ai-reviews/jobs/{job_id}")
        if snapshot is None:
            continue
        line = (
            f"作业 #{job_id}: status={snapshot['status']} stage={snapshot['stage']} "
            f"进度={snapshot['succeeded'] + snapshot['failed']}/{snapshot['total']} "
            f"成功={snapshot['succeeded']} 失败={snapshot['failed']}"
        )
        if line != last_line:
            print(f"  [{time.monotonic() - started:7.1f}s] {line}", flush=True)
            last_line = line
        if str(snapshot["status"]) in {
            "COMPLETED",
            "PARTIAL_FAILED",
            "FAILED",
            "CANCELLED",
        }:
            return time.monotonic() - started
        time.sleep(2)
    raise SystemExit(
        f"作业 #{job_id} 超时未终局，用 --resume 或 /jobs/{job_id}/resume 排查"
    )


def stream_once(api: Api, job_id: int, seconds: float):
    """读一段 SSE：只取最后一个 progress 事件快照，轮询语义下丢中间帧不影响终局判定。"""
    request = urllib.request.Request(f"{api.root}{API}/ai-reviews/jobs/{job_id}/events")
    request.add_header("Authorization", f"Bearer {api.token}")
    snapshot = None
    try:
        with urllib.request.urlopen(request, timeout=seconds) as response:
            deadline = time.monotonic() + seconds
            for raw_line in response:
                line = raw_line.decode("utf-8", "replace").strip()
                if line.startswith("data:"):
                    try:
                        event = json.loads(line[5:].strip())
                    except json.JSONDecodeError:
                        continue
                    if isinstance(event, dict) and "status" in event:
                        snapshot = event
                if time.monotonic() > deadline:
                    break
    except (urllib.error.URLError, TimeoutError, OSError):
        return None
    return snapshot


def teacher_confirm(api: Api, report_ids: list[int], ratio: float) -> dict[str, int]:
    stats = {"needs_human": 0, "dimensions": 0, "uncertainties": 0}
    for report_id in report_ids:
        api.data("POST", f"/reviews/reports/{report_id}/start", {})
        detail = api.data("GET", f"/reviews/reports/{report_id}")
        scores = []
        for row in detail["teacher_scores"]:
            stats["dimensions"] += 1
            if row.get("ai_score") is None:
                stats["needs_human"] += 1
                max_score = float(row.get("max_score") or 100)
                value = round(max_score * ratio, 2)
            else:
                value = float(row["ai_score"])
            scores.append(
                {
                    "dimension_id": int(row["dimension_id"]),
                    "score": f"{value:.2f}",
                    "reason": "真实供应商联调：按脚本策略落分",
                }
            )
        api.data(
            "PUT", f"/reviews/reports/{report_id}/dimension-scores", {"scores": scores}
        )
        for unc in detail["ai_result"].get("uncertainties", []):
            if unc.get("severity") == "HIGH" and unc.get("status") == "UNRESOLVED":
                api.data(
                    "POST",
                    f"/reviews/reports/{report_id}/uncertainties/{unc['id']}/resolve",
                    {"status": "ACCEPTED", "note": "真实供应商联调：教师确认接受"},
                )
                stats["uncertainties"] += 1
        api.data(
            "POST", f"/reviews/reports/{report_id}/confirm", {"note": "#72 联调确认"}
        )
        print(
            f"报告 {report_id} 复核完成：{stats['dimensions']} 个维度，"
            f"其中本份前累计需人工补分 {stats['needs_human']}",
            flush=True,
        )
    return stats


def publish(api: Api, experiment_id: int, report_ids: list[int]) -> None:
    batch = api.data(
        "POST",
        "/reviews/batches",
        {
            "experiment_id": experiment_id,
            "report_ids": report_ids,
            "note": "#72 联调批次",
        },
    )
    batch_id = int(batch["id"])
    api.data("POST", f"/reviews/batches/{batch_id}/publish")
    print(f"批次 #{batch_id} 已发布", flush=True)


def needs_human_ratio(api: Api, report_ids: list[int]) -> tuple[int, int]:
    human = total = 0
    for report_id in report_ids:
        result = api.data("GET", f"/ai-reviews/reports/{report_id}/result")
        for score in result.get("scores", []):
            total += 1
            if score.get("verdict") == "NEEDS_HUMAN_REVIEW":
                human += 1
    return human, total


def _direct_sql_summary(
    env: dict[str, str], database: str, password: str, query: str
) -> bool:
    """docker compose 不可用时直连宿主映射口的 MySQL，指标口径与容器内执行一致。"""
    try:
        import pymysql
        from pymysql.constants import CLIENT
    except ImportError:
        return False
    host = env.get("MYSQL_HOST", "127.0.0.1")
    port = int(env.get("MYSQL_PORT", "3306"))
    try:
        conn = pymysql.connect(
            host=host,
            port=port,
            user="root",
            password=password,
            database=database,
            client_flag=CLIENT.MULTI_STATEMENTS,
            connect_timeout=8,
        )
    except Exception as exc:
        print(f"直连 MySQL {host}:{port} 失败：{repr(exc)[:200]}", flush=True)
        return False
    print(f"\n==== ai_model_call_logs 汇总（直连 {host}:{port}）====", flush=True)
    try:
        cur = conn.cursor()
        cur.execute(query)
        while True:
            if cur.description:
                print(" | ".join(c[0] for c in cur.description))
                for row in cur.fetchall():
                    print(" | ".join("NULL" if v is None else str(v) for v in row))
                print()
            if not cur.nextset():
                break
        cur.close()
    finally:
        conn.close()
    return True


def audit_summary(env: dict[str, str], since: str) -> None:
    # created_at 用本轮起点过滤：ai_model_call_logs 是全历史表，不过滤会把昨天（甚至旧密钥期
    # "API_KEY not configured"）的记录混进本轮指标，"多跑几次"的每轮数字就失真了。
    scope = f"created_at >= '{since}'"
    print(f"\n本轮调用窗口：created_at >= {since} (UTC)", flush=True)
    query = (
        "SELECT operation, status, COUNT(*) AS n,"
        " ROUND(AVG(latency_ms)) AS avg_ms, MIN(latency_ms) AS min_ms, MAX(latency_ms) AS max_ms,"
        " SUM(input_tokens) AS in_tok, SUM(output_tokens) AS out_tok,"
        " ROUND(SUM(estimated_cost), 6) AS cost_usd"
        f" FROM ai_model_call_logs WHERE {scope} GROUP BY operation, status"
        " ORDER BY operation, status;"
        " SELECT provider, COUNT(*) AS calls,"
        " ROUND(AVG(CASE WHEN latency_ms > 0 THEN latency_ms END)) AS avg_ms,"
        " SUBSTRING_INDEX(GROUP_CONCAT(latency_ms ORDER BY latency_ms), ',', "
        f"  GREATEST(1, ROUND(COUNT(*)*0.95))) AS p95_ms FROM ai_model_call_logs"
        f" WHERE status='SUCCESS' AND {scope} GROUP BY provider;"
        " SELECT error_code_side, COUNT(*) FROM ("
        "  SELECT SUBSTRING_INDEX(SUBSTRING_INDEX(error_message, ':', 2), ' ', -1)"
        f"   AS error_code_side FROM ai_model_call_logs WHERE status='FAILED' AND {scope}"
        " ) t GROUP BY error_code_side;"
    )
    database = env.get("MYSQL_DATABASE", "eelab")
    password = env.get("MYSQL_ROOT_PASSWORD", "")
    result = compose(
        "exec", "-T", "mysql", "mysql", "-uroot", f"-p{password}", database, "-e", query
    )
    if result.returncode == 0:
        print("\n==== ai_model_call_logs 汇总 ====", flush=True)
        print(result.stdout)
        return
    if _direct_sql_summary(env, database, password, query):
        return
    print(
        "ai_model_call_logs 汇总失败（docker compose 不可用且直连失败）：",
        result.stderr[-300:],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--dir", required=True, type=Path, help="真实报告文件目录（docx/pdf）"
    )
    parser.add_argument("--count", type=int, default=5, help="取前 N 份，默认 5")
    parser.add_argument("--experiment-id", type=int, default=None)
    parser.add_argument(
        "--student-start",
        type=int,
        default=1,
        help="seed 学生编号起点：2026XXXX，默认从 20260001 起",
    )
    parser.add_argument(
        "--email",
        default=os.environ.get("LIVE_TEACHER_EMAIL", "demo-teacher1@eelab.test"),
    )
    parser.add_argument(
        "--password", default=os.environ.get("LIVE_TEACHER_PASSWORD", "Demo-2026!")
    )
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--sse", action="store_true", help="进度改走 SSE 事件流")
    parser.add_argument(
        "--missing-score-ratio",
        type=float,
        default=0.75,
        help="AI 未给分的维度按 max_score×该比例补分，默认 0.75",
    )
    parser.add_argument("--job-timeout", type=float, default=3600.0)
    parser.add_argument("--parse-timeout", type=float, default=600.0)
    parser.add_argument(
        "--skip-upload",
        action="store_true",
        help="报告已在库里，只做批阅+复核+发布与测量",
    )
    parser.add_argument(
        "--skip-job",
        action="store_true",
        help="批阅作业已跑过，直接进入复核/发布阶段（省真实 token）",
    )
    parser.add_argument(
        "--report-ids", default=None, help="逗号分隔的既有报告 ID（配合 --skip-upload）"
    )
    args = parser.parse_args()

    env = load_env_file(DEPLOY_DIR / ".env")
    run_started_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    api = Api(base_url(args.base_url))
    login(api, args.email, args.password)

    if args.skip_upload:
        report_ids = [int(x) for x in (args.report_ids or "").split(",") if x.strip()]
        if not report_ids:
            raise SystemExit("--skip-upload 需要 --report-ids")
        if args.experiment_id:
            experiment_id = args.experiment_id
        else:
            first = api.data("GET", f"/reports/{report_ids[0]}")
            experiment_id = int(first["experiment_id"])
            print(f"从报告 {report_ids[0]} 反查实验 #{experiment_id}", flush=True)
    else:
        files = sorted(
            p for p in args.dir.iterdir() if p.suffix.lower() in MIME_BY_SUFFIX
        )[: args.count]
        if len(files) < 5:
            print(
                f"注意：目录里只有 {len(files)} 份可导入报告，issue 判据要求 ≥5 份真实报告"
            )
        experiment_id = pick_experiment(api, args.experiment_id)
        file_ids = [upload_report_file(api, path) for path in files]
        items = [
            {"student_no": f"2026{args.student_start + i:04d}", "file_id": file_id}
            for i, file_id in enumerate(file_ids)
        ]
        imported = api.data(
            "POST", "/reports/import", {"experiment_id": experiment_id, "items": items}
        )
        print(
            f"导入批次 #{imported['batch_id']}：成功 {imported['created']}/{imported['total']}",
            flush=True,
        )
        batch = api.data("GET", f"/reports/import/batches/{imported['batch_id']}")
        report_ids = [
            int(item["report_id"]) for item in batch["items"] if item.get("report_id")
        ]
        if not report_ids:
            raise SystemExit(
                f"导入没有产出任何报告：{json.dumps(imported, ensure_ascii=False)[:400]}"
            )
        wait_reports_parsed(api, report_ids, args.parse_timeout)

    # --skip-upload 复用已确认/已发布报告时，跳过 AI 作业与教师复核，避免 409 和浪费调用
    skip_review = False
    if args.skip_upload:
        first_status = api.data("GET", f"/reports/{report_ids[0]}").get("status", "")
        if first_status in ("CONFIRMED", "PUBLISHED"):
            skip_review = True
            print(
                f"报告已处于 {first_status}，跳过 AI 作业与教师复核（--skip-upload 复用模式）",
                flush=True,
            )

    if args.skip_job or skip_review:
        job_seconds = 0.0
        if not skip_review:
            print("跳过批阅作业（--skip-job）：直接复用已落库的 AI 结果", flush=True)
    else:
        job_seconds = run_review_job(api, report_ids, args.sse, args.job_timeout)
        print(
            f"\n批阅作业整体耗时 {job_seconds:.1f}s / {len(report_ids)} 份", flush=True
        )

    human, total = needs_human_ratio(api, report_ids)
    if total:
        print(
            f"AI_SCORE_MIN_CONFIDENCE 需人工比例：{human}/{total} 维度"
            f"（{human / total * 100:.1f}%）",
            flush=True,
        )
    else:
        print("AI 未产出任何维度分，先查作业失败原因", flush=True)

    if skip_review:
        stats = {"needs_human": 0, "dimensions": total, "uncertainties": 0}
        if first_status == "PUBLISHED":
            print("报告已发布，无需再建批次（复用模式完成）", flush=True)
        else:
            print("教师复核已完成（复用），尝试建发布批次", flush=True)
            publish(api, experiment_id, report_ids)
    else:
        stats = teacher_confirm(api, report_ids, args.missing_score_ratio)
        publish(api, experiment_id, report_ids)

    print("\n==== 联调完成，结论块 ====")
    print(
        json.dumps(
            {
                "reports": len(report_ids),
                "job_seconds": round(job_seconds, 1),
                "needs_human_dimensions": f"{human}/{total}",
                "teacher_overridden_missing": stats["needs_human"],
                "high_uncertainties_resolved": stats["uncertainties"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    audit_summary(env, run_started_at)
    return 0


if __name__ == "__main__":
    sys.exit(main())
