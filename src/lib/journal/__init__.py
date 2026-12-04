"""ジャーナルの骨組み・STATE.md・metrics_daily.csv を作る部品。CLI は scripts/journal_skeleton.py

モジュールをまたぐ参照は `paths.BASE_DIR` / `sources.SPARSE_SOURCES` / `metrics.collect_metrics` のように
モジュール経由で書く。テストはモジュールの属性を差し替えるので、`from ... import 名前` で写すと差し替えが効かない。
"""
