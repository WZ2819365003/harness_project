import sys
from pathlib import Path

# 让 lib/scripts 下的模块可作为顶层模块导入（import check_draft_scope 等）。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
