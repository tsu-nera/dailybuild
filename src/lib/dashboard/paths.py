"""画面の表が読む CSV の場所（リポジトリ直下からの相対）"""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]

SLEEP_CSV = REPO_ROOT / 'data/wearable/sleep.csv'
STEPS_CSV = REPO_ROOT / 'data/wearable/steps_intraday.csv'
WORKOUTS_CSV = REPO_ROOT / 'data/hevy/workouts.csv'
SPO2_CSV = REPO_ROOT / 'data/wearable/spo2.csv'
NUTRITION_CSV = REPO_ROOT / 'data/wearable/nutrition.csv'
EXERCISE_CSV = REPO_ROOT / 'data/googlehealth/exercise.csv'
GRIP_CSV = REPO_ROOT / 'data/grip.csv'
NUTRITION_LOGGING_YAML = REPO_ROOT / 'config/nutrition_logging.yaml'  # 公開側の設定
CSV_DIR = REPO_ROOT / 'reports/dashboard'
TOGGL_FOCUS_CSV = REPO_ROOT / 'data/toggl/focus_entries.csv'
METRICS_DAILY_CSV = REPO_ROOT / 'reports/metrics_daily.csv'  # journal_skeleton.py が日次で全上書き
CONSUMABLES_CSV = REPO_ROOT / 'data/inventory/consumables.csv'
PURCHASE_RULES_CSV = REPO_ROOT / 'data/inventory/purchase_rules.csv'
STOCKTAKE_CSV = REPO_ROOT / 'data/inventory/stocktake.csv'
MF_ASSETS_CSV = REPO_ROOT / 'data/mf/資産推移.csv'
MF_BALANCES_CSV = REPO_ROOT / 'data/mf/balances.csv'
ITEMS_CSV = REPO_ROOT / 'data/inventory/items.csv'
MARKET_CSV = REPO_ROOT / 'data/inventory/market.csv'
PURCHASE_CSVS = {'amazon': REPO_ROOT / 'data/purchases/amazon.csv',
                 'myprotein': REPO_ROOT / 'data/purchases/myprotein.csv',
                 'rakuten': REPO_ROOT / 'data/purchases/rakuten.csv',
                 'store': REPO_ROOT / 'data/purchases/store.csv'}
