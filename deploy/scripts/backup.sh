#!/bin/sh
# 备份业务状态：MySQL 逻辑备份 + SeaweedFS 数据目录快照。
#
# 设计约束：
# - 口令只在容器内展开（mysqldump 读容器自己的 MYSQL_* 环境变量），脚本与日志都不落明文。
# - 备份流式写入宿主机目录，宿主机不需要安装 mysql/client 与 tar 之外的工具。
# - Redis（缓存/Celery broker/result）与表结构可由重放恢复，不入备份。
set -eu

DEPLOY_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
BACKUP_ROOT=${BACKUP_ROOT:-$DEPLOY_DIR/backups}
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
OUT=${OUT:-$BACKUP_ROOT/$STAMP}

checksum() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$@"; else shasum -a 256 "$@"; fi
}

cd "$DEPLOY_DIR"
mkdir -p "$OUT"

# 存储卷是 compose 创建的命名卷，名字带项目前缀，按卷名后缀查而不是猜规范化规则。
if [ -z "${SEAWEED_VOLUME:-}" ]; then
  SEAWEED_VOLUME=$(docker volume ls --filter name=seaweed-data --format '{{.Name}}' | head -1)
fi
[ -n "$SEAWEED_VOLUME" ] || { echo "找不到 SeaweedFS 数据卷（先 docker compose up -d storage）" >&2; exit 1; }

echo "==> MySQL 逻辑备份 $OUT/mysql.sql.gz"
docker compose exec -T mysql sh -c \
  'exec mysqldump -h 127.0.0.1 -u root -p"$MYSQL_ROOT_PASSWORD" \
     --single-transaction --routines --triggers --events \
     --no-tablespaces --set-gtid-purged=OFF --databases "$MYSQL_DATABASE"' \
  | gzip -6 >"$OUT/mysql.sql.gz"

echo "==> 表与行数"
docker compose exec -T mysql sh -c \
  'mysql -u root -p"$MYSQL_ROOT_PASSWORD" -N -B -e \
     "SELECT TABLE_NAME, TABLE_ROWS FROM information_schema.TABLES WHERE TABLE_SCHEMA = \""$MYSQL_DATABASE"\" ORDER BY TABLE_NAME"' \
  >"$OUT/mysql-tables.txt"

echo "==> SeaweedFS 数据目录快照 $OUT/seaweed-data.tar.gz"
docker run --rm \
  -v "$SEAWEED_VOLUME":/seaweed:ro \
  -v "$OUT":/backup \
  --entrypoint tar \
  chrislusf/seaweedfs:4.53 czf /backup/seaweed-data.tar.gz -C /seaweed .

echo "==> 清单与校验和"
{
  echo "created_utc=$STAMP"
  echo "seaweed_volume=$SEAWEED_VOLUME"
  echo "git_sha=$(git -C "$DEPLOY_DIR/.." rev-parse --short HEAD 2>/dev/null || echo unknown)"
  echo "restore=sh deploy/scripts/restore.sh $OUT"
  echo "--- mysql-tables.txt"
  cat "$OUT/mysql-tables.txt"
} >"$OUT/manifest.txt"

# 校验和不把自身算进去：先写临时文件再改名。
: >"$OUT/.sums.tmp"
for entry in "$OUT"/*; do
  [ "$entry" = "$OUT/.sums.tmp" ] && continue
  (cd "$OUT" && checksum "$(basename "$entry")") >>"$OUT/.sums.tmp"
done
mv "$OUT/.sums.tmp" "$OUT/SHA256SUMS"

du -h "$OUT"/* | sed "s|$OUT/||"
echo "备份完成：$OUT"
