"""ジャーナルが読み書きするファイルの場所。テストが差し替えるので、使う側は `paths.X` で引く"""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[3]
JOURNAL_DIR = BASE_DIR / 'reports' / 'journal'
INDEX_FILE = JOURNAL_DIR / 'JOURNAL.md'
STATE_FILE = JOURNAL_DIR / 'STATE.md'
METRICS_FILE = BASE_DIR / 'reports' / 'metrics_daily.csv'
WEIGHT_FILE = BASE_DIR / 'reports' / 'weight_daily.csv'
ACTIONS_FILE = JOURNAL_DIR / 'ACTIONS.md'
