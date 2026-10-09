"""全家匯入工具的固定路徑：原始資料、人工規則、產出各一個資料夾，所有指令都以此為預設值。"""

from pathlib import Path

ROOT = Path(__file__).parent
SOURCE_DIR = ROOT / "source"
RULES_DIR = ROOT / "rules"
OUT_DIR = ROOT / "out"  # 可重新產生的中間檔（不進版控）

FOODS_FILE = SOURCE_DIR / "foods-details.json"
CMNOS_FILE = SOURCE_DIR / "cmnos.json"
FIXES_FILE = RULES_DIR / "fixes.csv"
RENAMES_FILE = RULES_DIR / "renames.csv"
BRANDS_FILE = RULES_DIR / "brands.csv"

LINKS_FILE = RULES_DIR / "links.csv"
IMPORT_DIR = ROOT / "import"
REPORTS_DIR = OUT_DIR / "reports"
