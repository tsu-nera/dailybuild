"""消耗品の Amazon の注文が、開示データと注文確認メールで二重に数えられないこと"""

from lib.consumables import _amazon

DISCLOSURE = ('order_date,order_id,asin,item,quantity,unit_price,unit_tax,price,status,condition,department\n'
              '2026-08-08T08:48:32+09:00,250-1,B001,シュー,2,860,86,1694,Closed,New,Sports\n'
              '2026-09-01T00:00:00+09:00,250-2,B002,取消,1,100,10,110,Cancelled,New,Sports\n')
MAIL = ('order_date,shop,order_id,asin,item,quantity,price,message_id\n'
        '2026-08-08T08:48:32+09:00,Amazon.co.jp,250-1,B001,シュー,2,1694,a\n'
        '2026-11-26T17:30:19+09:00,Amazon.co.jp,249-9,B003,ソイ,1,2480,b\n'
        '2026-11-27T00:00:00+09:00,楽天市場,r-1,,楽天の品,1,500,c\n')


def test_mail_adds_only_orders_missing_from_disclosure(tmp_path):
    (tmp_path / 'amazon.csv').write_text(DISCLOSURE, encoding='utf-8')
    (tmp_path / 'gmail.csv').write_text(MAIL, encoding='utf-8')
    df = _amazon(tmp_path / 'amazon.csv')
    assert sorted(zip(df['order_id'], df['yen'])) == [('249-9', 2480.0), ('250-1', 1694.0)]


def test_without_mail_reads_disclosure_only(tmp_path):
    (tmp_path / 'amazon.csv').write_text(DISCLOSURE, encoding='utf-8')
    assert list(_amazon(tmp_path / 'amazon.csv')['order_id']) == ['250-1']
