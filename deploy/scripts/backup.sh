#!/bin/sh
# 备份业务状态：MySQL 逻辑备份 + SeaweedFS 数据目录快照。
#
# 设计约束：
# - 口令只在容器内展开（mysqldump 读容器自己的 MYSQL_* 环境变量），脚本与日志都不落明文。
# - 备份流式写入宿主机目录，宿主机不需要安装 mysql/client 与 tar 之外的工具。
# - Redis（缓存/Celery broker/result）与表结构可由重放恢复，不入备份。
#
# 用法：sh deploy/scripts/backup.sh [--keep N]
#   --keep N  备份完成后只保留最近 N 份（也可用 KEEP=N）。不设或设 0 就什么都不删——
#             还没配 cron 的机器上，"先攒着"比"被误删"好。
set -eu

DEPLOY_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
BACKUP_ROOT=${BACKUP_ROOT:-$DEPLOY_DIR/backups}
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
OUT=${OUT:-$BACKUP_ROOT/$STAMP}
KEEP=${KEEP:-0}

while [ $# -gt 0 ]; do
  case "$1" in
    --keep)
      KEEP=${2:?--keep 后面要跟一个整数}
      shift 2
      ;;
    --keep=*)
      KEEP=${1#--keep=}
      shift
      ;;
    *)
      echo "未知参数：$1（用法：backup.sh [--keep N]）" >&2
      exit 1
      ;;
  esac
done
case "$KEEP" in
  '' | *[!0-9]*)
    echo "--keep 必须是非负整数，收到：$KEEP" >&2
    exit 1
    ;;
esac

prune_old_backups() {
  [ "$KEEP" -ge 1 ] || return 0
  echo "==> 保留最近 $KEEP 份备份"
  # 只认 backup.sh 自己写出的 UTC 时间戳目录名，其余一律不动：备份根目录常常和别人的归档
  # 挤在同一块盘上，"删掉 newest N 以外的目录"这种粗暴规则会连别人的东西一起删。
  count=0
  find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -type d -name '[0-9]*T*Z' 2>/dev/null |
    sort -r |
    while IFS= read -r dir; do
      count=$((count + 1))
      [ "$count" -le "$KEEP" ] && continue
      # 路径必须仍落在 BACKUP_ROOT 之内：目录被换成符号链接时宁可什么都不删。
      case $dir in
        "$BACKUP_ROOT"/*[0-9]Z)
          echo "  删除 $(basename "$dir")"
          rm -rf -- "$dir"
          ;;
      esac
    done
}

checksum() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$@"; else shasum -a 256 "$@"; fi
}

cd "$DEPLOY_DIR"
mkdir -p "$OUT"
# 统一成绝对路径：manifest 里的 restore 命令与外层脚本拿到的目录都能直接使用。
OUT=$(CDPATH= cd -- "$OUT" && pwd)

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
# 不把宿主备份目录挂进容器：Windows 宿主上 -v 的盘符路径与含空格目录转换不可靠，
# tar 写到 stdout、宿主重定向落盘，跨平台行为一致。
# MSYS_NO_PATHCONV：Git Bash 会把 /seaweed 这类容器内路径改写成宿主路径；在 Linux/macOS 上该变量无副作用。
MSYS_NO_PATHCONV=1 docker run --rm \
  -v "$SEAWEED_VOLUME":/seaweed:ro \
  --entrypoint tar \
  chrislusf/seaweedfs:4.53 czf - -C /seaweed . \
  >"$OUT/seaweed-data.tar.gz"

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

prune_old_backups

du -h "$OUT"/* | sed "s|$OUT/||"
echo "备份完成：$OUT"
