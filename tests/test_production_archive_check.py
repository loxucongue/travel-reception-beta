import json
import zipfile
from scripts.production_archive_check import load_archive, audit, check_tape, check_node


def event(text, role='AI', **extra):
    return dict(dict(content=text, role=role, created_at='1', conversation_id=1,
                     status='read', inbox=1, private=False), **extra)


def test_primary_jsonl_only_and_real_adjacency(tmp_path):
    source=tmp_path/'x.zip'
    rows=[event('',files='image'),event('',files='image'),event('這是絨布旅館的住宿環境'),
          event('朋友','客户'),event('同行的朋友中是否有65歲以上長輩或是孩童',private=True),
          event('第3晚',status='failed'),event('a\u2028b')]
    with zipfile.ZipFile(source,'w') as archive:
        content='\n'.join(json.dumps(x,ensure_ascii=False) for x in rows)
        archive.writestr('原始记录.jsonl',content.encode('utf-8-sig'))
        archive.writestr('全部会话.txt',content)
    groups=load_archive(source)
    assert groups[1]==rows
    stats=audit(groups)
    assert stats['two_images_before_caption']==1 and stats['explicit_stay_hits']==0
    assert stats['friend']==1 and not stats.get('friend_immediate_ai')


def test_exact_order_role_attachment_and_turn_boundary():
    rows=[event('Hi'),event('A','客户'),event('B','客户',created_at='2')]
    case=dict(turns=['A\nB'],turn_times=['2'])
    assert check_tape(rows,case)
    assert not check_tape(rows,dict(case,turn_times=['1']))
    assert not check_tape(rows+[event('','客户',files='image')],case)
    node=dict(clock='1',input='A',prior=[dict(content='Hi',role='assistant',occurred_at='1')])
    assert check_node(rows,node,1)
    assert not check_node([event('Hi','客户'),*rows[1:]],node,1)
