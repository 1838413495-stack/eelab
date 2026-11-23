#!/bin/sh
# 备份恢复演练（deploy/README「恢复演练是手工的」一节的脚本化）。
#
# 链路：种探针（MySQL 标记表 + S3 确定性对象）→ backup.sh → 销毁两者 →
#       restore.sh → 核验（表数、探针值、对象 sha、/healthz 与 /meta 经网关 200）。
# 结论只有一行：DRILL PASS / DRILL FAIL，适合挂 cron 后只盯告警。
#
# 用法（compose 项目名与卷必须成对显式给出——机器上可能有多个同 compose 文件起过的栈，
# backup/restore 的卷自动发现用 head -1，多栈共存时不保证选中你要的那套）：
#   COMPOSE_PROJECT_NAME=eelab-p0 sh deploy/scripts/drill.sh
set -eu

DEPLOY_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
PROBE_TABLE=eelab_drill_probe
PROBE_NOTE="drill-$STAMP"

cd "$DEPLOY_DIR"
[ -f .env ] && { set -a; . ./.env; set +a; }
PYTHON=${PYTHON:-}
if [ -z "$PYTHON" ]; then
  # Windows 的 python3 常是商店占位 stub（command -v 找得到、跑不了），必须实跑一次探活。
  for cand in python3 python; do
    if command -v "$cand" >/dev/null 2>&1 && "$cand" -c "import sys" >/dev/null 2>&1; then
      PYTHON=$cand
      break
    fi
  done
fi
[ -n "$PYTHON" ] || { echo "DRILL FAIL: 找不到可用的 python3/python（可用 PYTHON=<路径> 指定）" >&2; exit 1; }
[ -n "${COMPOSE_PROJECT_NAME:-}" ] || { echo "DRILL FAIL: 必须显式给 COMPOSE_PROJECT_NAME（防多栈串台）" >&2; exit 1; }
: "${SEAWEED_VOLUME:=${COMPOSE_PROJECT_NAME}_seaweed-data}"
export SEAWEED_VOLUME
API=http://127.0.0.1:${API_PORT:-8000}
GATEWAY=http://127.0.0.1:${NGINX_PORT:-8080}

fail() { echo "DRILL FAIL: $1" >&2; exit 1; }

mysql_admin() { docker compose exec -T mysql sh -c "mysql -u root -p\"\$MYSQL_ROOT_PASSWORD\" \"\$MYSQL_DATABASE\" -N -B -e \"$1\""; }

echo "==> 0 前置：栈健康"
curl -fsS "$API/healthz" >/dev/null || fail "$API/healthz 不可达"
curl -fsS "$GATEWAY/healthz" >/dev/null || fail "网关 $GATEWAY/healthz 不可达（compose 先 up -d）"

echo "==> 1 种探针"
# Windows 控制台默认 cp1252，探针打印中文会直接 UnicodeEncodeError；强制 UTF-8 模式。
export PYTHONUTF8=1
"$PYTHON" scripts/s3_check.py --action write || fail "S3 探针写入失败"
mysql_admin "CREATE TABLE IF NOT EXISTS $PROBE_TABLE (note VARCHAR(64) NOT NULL);
             DELETE FROM $PROBE_TABLE; INSERT INTO $PROBE_TABLE VALUES ('$PROBE_NOTE');" || fail "MySQL 探针写入失败"
BEFORE_TABLES=$(mysql_admin "SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA = '\$MYSQL_DATABASE'" | tr -d '[:space:]')

echo "==> 2 备份"
BACKUP_DIR=$(OUT="backups/drill-$STAMP" sh scripts/backup.sh | sed -n 's/^备份完成：//p')
[ -n "$BACKUP_DIR" ] || fail "backup.sh 未报出备份目录"

echo "==> 3 销毁（只毁探针，备份链路才有痛感）"
mysql_admin "DROP TABLE $PROBE_TABLE" || fail "销毁 MySQL 探针失败（演练前提不成立）"
"$PYTHON" scripts/s3_check.py --action wipe || fail "销毁 S3 探针失败"
mysql_admin "SHOW TABLES LIKE '$PROBE_TABLE'" | grep -q . && fail "探针表没有被真正删掉"

echo "==> 4 恢复"
sh scripts/restore.sh "$BACKUP_DIR" >/dev/null || fail "restore.sh 失败"

echo "==> 5 核验"
RESTORED_NOTE=$(mysql_admin "SELECT note FROM $PROBE_TABLE LIMIT 1" | tr -d '[:space:]')
[ "$RESTORED_NOTE" = "$PROBE_NOTE" ] || fail "MySQL 探针值不符：期望 $PROBE_NOTE，实际 ${RESTORED_NOTE:-无}"
AFTER_TABLES=$(mysql_admin "SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA = '\$MYSQL_DATABASE'" | tr -d '[:space:]')
[ "$AFTER_TABLES" = "$BEFORE_TABLES" ] || fail "表数量不符：备份前 $BEFORE_TABLES，恢复后 $AFTER_TABLES"
"$PYTHON" scripts/s3_check.py --action verify || fail "S3 探针 sha 核验失败"
curl -fsS "$GATEWAY/healthz" >/dev/null || fail "恢复后网关 /healthz 不可达"
curl -fsS "$GATEWAY/api/v1/meta" >/dev/null || fail "恢复后网关 /api/v1/meta 不可达"

# 探针表留在库里会干扰 alembic 漂移检查，验完拆掉；备份目录保留作证据。
mysql_admin "DROP TABLE $PROBE_TABLE"
echo "DRILL PASS：备份 $BACKUP_DIR，表数 $AFTER_TABLES，S3 探针 sha 一致，网关链路 200"
