"""Notion「消耗品DB」→ CSV の同期が、欠測を捏造せず・二重に入れないこと"""

import datetime as dt

import pytest

from lib.inventory.notion_consumables import SyncError, push_last_purchase, sync

TODAY = dt.date(2026, 11, 26)
HEADER = 'key,name,category,location,unit,keep,subscription,note,ended_on\n'


def page(page_id, name, key='', category='日用品', unit='個', qty=None, note='',
         edited='2026-11-25T16:30:00.000Z', purchased=None):
    """Notion API の page オブジェクトの形（使う列だけ）"""
    def rich(kind, text):
        return {'type': kind, kind: [{'plain_text': text}] if text else []}
    return {
        'id': page_id, 'object': 'page', 'in_trash': False, 'last_edited_time': edited,
        'properties': {
            '品目': rich('title', name),
            'key': rich('rich_text', key),
            '分類': {'type': 'select', 'select': {'name': category} if category else None},
            '単位': {'type': 'select', 'select': {'name': unit} if unit else None},
            '量': {'type': 'number', 'number': qty},
            'メモ': rich('rich_text', note),
            '更新': {'type': 'last_edited_time', 'last_edited_time': edited},
            '最終購入日': {'type': 'date', 'date': {'start': purchased, 'end': None} if purchased else None},
        },
    }


class FakeNotion:
    def __init__(self, pages):
        self.pages = pages
        self.updates = []

    def query_data_source(self, data_source_id):
        return self.pages

    def set_rich_text(self, page_id, prop, text):
        self.updates.append((page_id, prop, text))

    def set_date(self, page_id, prop, date):
        self.updates.append((page_id, prop, date))


@pytest.fixture
def csvs(tmp_path):
    c = tmp_path / 'consumables.csv'
    c.write_text(HEADER
                 + 'protein,プロテイン,食料品,その他,kg,2,定期,古いメモ,\n'
                 + 'eggs,卵,食料品,冷蔵庫,個,,,,\n'
                 + 'old,昔の品,日用品,棚,個,,,,2026-01-01\n', encoding='utf-8')
    s = tmp_path / 'stocktake.csv'
    s.write_text('date,key,quantity,note\n2026-11-13,protein,1.5,半分くらい\n', encoding='utf-8')
    return c, s


def run(fake, csvs):
    sync(fake, 'ds', csvs[0], csvs[1], TODAY, log=lambda m: None)


def rows(path):
    import csv
    with path.open(encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def base_pages():
    return [page('11111111-aaaa-bbbb-cccc-000000000001', 'プロテイン', key='protein',
                 category='食料品', unit='kg', qty=1.5, note='新しいメモ'),
            page('22222222-aaaa-bbbb-cccc-000000000002', '卵', key='eggs', category='食料品')]


def test_empty_key_gets_page_id_key_and_one_writeback(csvs):
    fake = FakeNotion(base_pages() + [page('abcd1234-ef56-7890-0000-000000000003', 'トランクス')])
    run(fake, csvs)
    assert fake.updates == [('abcd1234-ef56-7890-0000-000000000003', 'key', 'n_abcd1234ef5678900000000000000003')]
    new = rows(csvs[0])[-1]
    assert new['key'] == 'n_abcd1234ef5678900000000000000003' and new['name'] == 'トランクス'
    assert new['location'] == '' and new['ended_on'] == ''


def test_pages_created_the_same_day_get_distinct_keys(csvs):
    # Notion page IDs share their leading hex for pages created close together
    fake = FakeNotion(base_pages() + [page('417532ef-3c42-8100-b83e-c83f9a221254', 'トランクス'),
                                      page('417532ef-3c42-80d7-80cb-e4fd9dd3876c', 'Tシャツ')])
    run(fake, csvs)
    keys = [r['key'] for r in rows(csvs[0])[-2:]]
    assert len(set(keys)) == 2 and len(fake.updates) == 2


def test_duplicate_key_writes_nothing(csvs):
    before = (csvs[0].read_bytes(), csvs[1].read_bytes())
    fake = FakeNotion(base_pages() + [page('33333333-0000-0000-0000-000000000000', '単3電池', key='battery'),
                                      page('44444444-0000-0000-0000-000000000000', '単4電池', key='battery'),
                                      page('55555555-0000-0000-0000-000000000000', 'Tシャツ')])
    with pytest.raises(SyncError, match='単3電池'):
        run(fake, csvs)
    assert (csvs[0].read_bytes(), csvs[1].read_bytes()) == before
    assert fake.updates == []


def test_zero_pages_writes_nothing(csvs):
    before = (csvs[0].read_bytes(), csvs[1].read_bytes())
    with pytest.raises(SyncError):
        run(FakeNotion([]), csvs)
    assert (csvs[0].read_bytes(), csvs[1].read_bytes()) == before


def test_notion_columns_overwrite_and_local_columns_kept(csvs):
    run(FakeNotion(base_pages()), csvs)
    protein = rows(csvs[0])[0]
    assert protein['note'] == '新しいメモ'
    assert (protein['location'], protein['keep'], protein['subscription']) == ('その他', '2', '定期')
    assert protein['ended_on'] == ''


def test_vanished_key_kept_with_ended_on_and_existing_date_untouched(csvs):
    run(FakeNotion(base_pages()[:1]), csvs)
    by_key = {r['key']: r for r in rows(csvs[0])}
    assert by_key['eggs']['ended_on'] == '2026-11-26'
    assert by_key['old']['ended_on'] == '2026-01-01'


def test_stocktake_idempotent(csvs):
    pages = base_pages()
    pages[1] = page('22222222-aaaa-bbbb-cccc-000000000002', '卵', key='eggs', qty=6)
    run(FakeNotion(pages), csvs)
    n = len(rows(csvs[1]))
    run(FakeNotion(pages), csvs)
    assert len(rows(csvs[1])) == n


def test_stocktake_only_changed_quantity_with_jst_date(csvs):
    pages = base_pages()  # protein は前回と同じ 1.5
    # 2026-11-25T16:30Z は JST で 11-26
    pages[1] = page('22222222-aaaa-bbbb-cccc-000000000002', '卵', key='eggs', qty=6)
    run(FakeNotion(pages), csvs)
    st = rows(csvs[1])
    assert len(st) == 2
    assert st[-1] == {'date': '2026-11-26', 'key': 'eggs', 'quantity': '6', 'note': ''}

    pages[0] = page('11111111-aaaa-bbbb-cccc-000000000001', 'プロテイン', key='protein', qty=0.8,
                    edited='2026-11-27T01:00:00.000Z')
    run(FakeNotion(pages), csvs)
    st = rows(csvs[1])
    assert len(st) == 3
    assert st[-1] == {'date': '2026-11-27', 'key': 'protein', 'quantity': '0.8', 'note': ''}


def test_stocktake_newer_manual_record_is_not_overridden(csvs):
    """agent が Notion の 更新 より後の日付で別の量を書いていたら、同期は足さない（足すと毎回増える）"""
    with csvs[1].open('a', encoding='utf-8') as f:
        f.write('2026-11-28,protein,0.3,本人が言った残量\n')
    for _ in range(2):
        run(FakeNotion(base_pages()), csvs)  # protein は 1.5、更新は JST 11-26
    st = rows(csvs[1])
    assert len(st) == 2
    assert st[-1]['quantity'] == '0.3'


PURCHASES = ('date,key,name,shop,product,quantity,unit,yen,yen_per_unit\n'
             '2026-08-08,protein,プロテイン,マイプロテイン,a,2.5,kg,11947,4779\n'
             '2026-11-26,protein,プロテイン,Amazon,b,1,kg,2480,2480\n'
             '2026-01-31,protein,プロテイン,マイプロテイン,c,1,kg,4580,4580\n'
             '2026-06-28,eggs,卵,store,d,10,個,300,30\n')


def push(fake, csvs):
    p = csvs[0].parent / 'consumable_purchases.csv'
    p.write_text(PURCHASES, encoding='utf-8')
    push_last_purchase(fake, 'ds', p, csvs[1], log=lambda m: None)


def test_last_purchase_writes_latest_date_only_when_changed(csvs):
    fake = FakeNotion([page('p1', 'プロテイン', key='protein', purchased='2026-08-08'),
                       page('p2', '卵', key='eggs', purchased='2026-06-28'),
                       page('p3', '米', key='rice')])
    push(fake, csvs)
    assert fake.updates == [('p1', '最終購入日', '2026-11-26')]


def test_last_purchase_skips_page_with_unsynced_quantity(csvs):
    """書くと `更新` が今日になり、まだ写していない量の棚卸し日がずれる"""
    fake = FakeNotion([page('p1', 'プロテイン', key='protein', qty=2)])
    push(fake, csvs)
    assert fake.updates == []
