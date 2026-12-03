#!/usr/bin/env bash
# 备份"输出"目录（生成 docx 前留存）。配置驱动：从 config/项目配置.json 读 输出目录。
# 用法: bash scripts/backup.sh "描述文字"
#   例: bash scripts/backup.sh "组装前"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DESC="${1:-手动备份}"
DATE=$(date +%Y%m%d-%H%M)

# 从配置取输出目录名（取不到则默认"输出"）
OUT_DIR=$(python3 - "$ROOT" <<'PY' 2>/dev/null || echo "输出"
import json,sys
from pathlib import Path
try:
    cfg=json.loads((Path(sys.argv[1])/"config"/"项目配置.json").read_text(encoding="utf-8"))
    print(cfg.get("输出目录","输出"))
except Exception:
    print("输出")
PY
)

BACKUP_DIR="$ROOT/备份/${DATE}-${DESC}"
mkdir -p "$BACKUP_DIR"
if [ -d "$ROOT/$OUT_DIR" ]; then
  cp -r "$ROOT/$OUT_DIR/" "$BACKUP_DIR/$OUT_DIR/"
  echo "✅ 已备份到: 备份/${DATE}-${DESC}/${OUT_DIR}/"
  echo "   包含文件数: $(ls "$BACKUP_DIR/$OUT_DIR/" 2>/dev/null | wc -l | tr -d ' ')"
else
  echo "（输出目录 $OUT_DIR 尚不存在，跳过备份）"
fi
