"""Reviewed development import. Keep full sources private, project only named facts."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from zipfile import ZipFile

from bs4 import BeautifulSoup
from PIL import Image
from beta.catalog_release import compile_catalog_release
from scripts.advisor_flash_20261213 import BASE, ROOT, read, write

WORK = BASE.parent / 'winter-advisor-20261213'
PRODUCT = 'winter-harbin-9'
BOOKS = {
    'cn': ('哈爾濱簡體', '079c4a0223cf09743a10e2de4822cc645e79809bbf5fe398a312c0c5a2792006', 21, 888),
    'en': ('哈爾濱英文', '40a9f0ab8b09e48a60dbafcc973493b505b6071059609743cab1647b5f1da798', 81, 906),
    'tw': ('繁體中文哈爾', '73529f4de4a6f6700572d7283e7a0d56de7104aab9ddb8f041f9cb2ec5634a11', 20, 809),
}
ZIP_SHA='12fa81412d144e225584101de990a9d6e16e96cc8bdadb71d240b398640c02e9'
DAYS = [
    ('哈尔滨','哈尔滨','哈尔滨四钻','哈尔滨接机或接火车，自由活动。', [7,50]),
    ('哈尔滨','哈尔滨','哈尔滨四钻','冰雪大世界、索菲亚大教堂、中央大街。', [1,40,41]),
    ('哈尔滨','雪乡','雪乡农家小院，独立卫浴炕房','亚雪公路、马拉爬犁、雪乡夜景。', [10,12,14,38]),
    ('雪乡','牡丹江','牡丹江四钻','泼水成冰、雪地摩托、横道河子油画村。', [16,17,42]),
    ('牡丹江','延吉','延吉四钻','镜泊湖冰瀑、冬捕视天气而定，延吉网红墙。', [21,23,52]),
    ('延吉','二道白河','二道白河四钻','海兰台、驯鹿园、冰封玫瑰、温泉。', [27,49,28]),
    ('二道白河','二道白河','二道白河四钻','长白山天池视天气及开放情况，长白瀑布、聚龙温泉、小孔冰钓。', [29,43,46]),
    ('二道白河','吉林','吉林四钻','雾凇漂流、松花湖滑雪三小时。雾凇看天气。', [33,34]),
    ('吉林',None,None,'雾凇长廊，长春或哈尔滨送机或送站，散团地点和可接航班先确认。', [35])
]
# Every entry has a scope and an independently locatable document span.
FACTS = [
 ('service_scope','23–44, 79, 238, 251–253, 393–394, 416–417','冬季九日参考，2人起独立微包团，专车不拼团，整套服务含行程所列住宿，不单售包车。普通话司机兼向导，另有行程管家文字协助，英文导游须按日期另查。全程不进购物店。'),
 ('route_outline','79–85, 97–137','哈尔滨 → 雪乡 → 横道河子 → 牡丹江 → 镜泊湖 → 延吉 → 二道白河（长白山）→ 松花湖 → 吉林。'),
 ('season','153–192','冰雪季约12月中下旬至2月底，12月上旬冰雪大世界可能未开。2026年底至1月2日及2027年1月29日到2月12日属旺季需另核。3至11月另排风景游，不套冬季九日。天池、雾凇、冬捕、冰瀑不能保证。'),
 ('service','195–230, 241','参考车型按人数：2–3位5座SUV HB57；4–5位7座商务 HB58；6位9座 HB56；7–8位豪华大9座 HB55；9–14位14座中巴 HB54。车型以实际安排为准，15位及以上另核。'),
 ('accommodation_spec','107, 242–247','第3晚雪乡农家小院，一家一间炕房，独立卫浴。其他7晚城市四钻参考，二道白河两晚。哈尔滨伯爵公馆仅参考或同级。具体酒店与房型另核。'),
 ('included','132, 249–250, 259–269, 278–280, 445–446','含早餐，午晚餐自理，报名时告知每位饮食需求。行程列明的马拉爬犁、雪地摩托、小孔冰钓、松花湖滑雪3小时、滑雪靴（ski boots）、滑雪板（skis）、雪杖（poles）、雪圈2小时包含。滑雪服、手套、雪镜不含。滑雪教练费用另询。计价依据、金额和现场租借条件均待核。'),
 ('arrival_departure','39–44, 98, 136, 293–294','哈尔滨可接机或接火车，仅在已选九日方案时，吉林市是游览最后一站。第九天送机或送站二选一是长春、哈尔滨。出发前先核散团点和时间再订回程票。缩短行程不继承九日送机点。'),
 ('planning_scope','329–353','按客户实际可玩天数分别选一个草案，先分清是否包含飞机。冬天每天最多一段长途，雪乡住一晚。\n4天｜哈尔滨市区＋雪乡，D4回哈尔滨送机。\n5天｜D4雪乡经横道河子到牡丹江，D5牡丹江送机或返哈尔滨。没有长白山。\n6天｜D5经镜泊湖至延吉，D6延吉送机。\n7天想去长白山｜D6延吉到二道白河、D7游长白山，隔天送机实际需要8天。七天可讨论删减镜泊湖重新排，二道白河仍需两晚。送机地、交通与可行性未定。\n9天｜长白山推荐，游览至吉林市，长春或哈尔滨送机需先核实。\n10天以上｜可考虑多留哈尔滨或接北京江南，衔接另核。'),
 ('transport','354–370','冬季车程仅供参考，视路况。哈尔滨到雪乡约5–6小时，雪乡经横道河子至牡丹江约4小时，牡丹江经镜泊湖至延吉约4–5小时，延吉至二道白河约3小时，二道白河经松花湖至吉林约4–5小时，吉林至长春机场约1.5小时。'),
 ('service','233–236, 254–255, 270–275','出行可准备防风羽绒外套、保暖内衣、防滑雪靴、手套帽子等，有暖气，缺衣物可自行到普通商场补充。儿童活动按年龄核实，长辈需考虑雪地步行和节奏。'),
 ('service','387–400, 410–426','J旅自排行程偏长白山、延吉，我们协助车和司机，有合作。客人是自己一团，不与J旅同团。九日为首次到东北推荐，并非博主同款。'),
 ('fan_offer','401–403, 422–428','报「J旅冰雪团」可核对粉丝专属2%优惠，期限、是否适用和最终金额均待核实。当前没有已核准的折后金额。'),
 ('service','290–292, 319–324','团费按出发日期和同行人数逐团核实，金额待确认。'),
]
def evidence(key, pointer):
    return dict(source_id=key+'.html',pointer='main lines '+pointer,sha256=BOOKS[key][1],source_kind='business_document')


def claim(value, refs):
    return dict(state='known',value=value,evidence=refs)


def sources(directory, archive):
    docs,manifest={},{}
    WORK.mkdir(exist_ok=True)
    for key,(prefix,expected,start,end) in BOOKS.items():
        file,=directory.glob(prefix+'*.html')
        raw=file.read_bytes()
        if sha256(raw).hexdigest()!=expected: raise ValueError('Re-review changed '+key)
        lines=['']+BeautifulSoup(raw.decode('utf8'),'html.parser').main.get_text('\n',strip=True).splitlines()
        if lines[end+1]!='推薦行程': raise ValueError('Unexpected article boundary')
        docs[key]=lines
        refs=sorted(set(re.findall(r'HB\d{2}', '\n'.join(lines[start:end+1]))))
        manifest[key]=dict(file=str(file),sha256=expected,lines=[start,end],references=refs)
        write(WORK/(key+'.json'),{i:lines[i] for i in range(start,end+1)})
    if sha256(archive.read_bytes()).hexdigest()!=ZIP_SHA: raise ValueError('Review changed ZIP')
    manifest['archive']=dict(file=str(archive),sha256=ZIP_SHA)
    media={}
    with ZipFile(archive) as z:
        for f in z.infolist():
            if not f.filename.lower().endswith('.jpg'):continue
            key=Path(f.filename).name[:4]
            if key in media: raise ValueError('duplicate '+key)
            raw=z.read(f)
            with Image.open(BytesIO(raw)) as img:
                if img.format!='JPEG':raise ValueError(key)
                img.load()
            digest=sha256(raw).hexdigest()
            blob=ROOT/'data/blobs'/digest
            if not blob.exists():blob.write_bytes(raw)
            if sha256(blob.read_bytes()).hexdigest()!=digest:raise ValueError('blob drift')
            idx=docs['cn'].index(key,639)
            media[key]=dict(name=f.filename,sha256=digest,caption=docs['cn'][idx+1],
                            locator=idx,usage=docs['cn'][idx+2])
    if len(media)!=66 or any(sorted(media)!=manifest[k]['references'] for k in BOOKS):
        raise ValueError('Reconcile referenced assets')
    manifest['media']=media
    write(WORK/'sources.json',manifest)
    return docs,media

def candidate():
    parent=BASE/'opening-candidates'/'c2fbe68520f4d60b64868bb9611e6327f3406da07e18342ef70fba9046cc848c'
    for name,digest in [('catalog','68aa1767ae22a0dd4dfa668b7b3f6ad4b25ba5dab670906ce3458583f12d75ac'),
                        ('configuration','77416a3fc63d0ebc7248b616dca3c0397979651fad1c911a9232f82261e0bbe3')]:
        if sha256((parent/(name+'.json')).read_bytes()).hexdigest()!=digest:
            raise ValueError('Parent content changed')
    cfg,graph=read(parent/'configuration.json'),read(parent/'catalog.json')
    bundle=read(WORK/'sources.json')
    # Read only the pinned source files, including on a later local rebuild.
    for name,entry in bundle.items():
        if name=='media':
            continue
        expected=ZIP_SHA if name=='archive' else BOOKS[name][1]
        if sha256(Path(entry['file']).read_bytes()).hexdigest()!=expected:
            raise ValueError('Changed article or archive: '+name)
    docs,media=sources(Path(bundle['cn']['file']).parent,Path(bundle['archive']['file']))
    text={str(i):line for i,line in enumerate(docs['cn'])}
    base=[evidence('cn','21–45'),evidence('en','81–101')]
    rid=PRODUCT
    common=dict(status='approved',source_version='winter-20261213',destination_ids=['northeast-cn'])
    route=dict(id=rid,kind='route',names={'zh':'哈尔滨雪乡长白山吉林9日','en':'Harbin Snow Town Changbai Jilin 9 days'},
        aliases=['哈尔滨','哈爾濱','雪鄉','雪乡','长白山','Harbin','Xuexiang','Snow Town','Changbai','J旅','Just Travel','J Travel','J旅冰雪团','东北冰雪'],
        summary='冬季9日私家包团，2人起，普通话司机兼向导。Winter private tour, Mandarin driver-guide. No published fare.',
        supplier_id='china2go',duration_days=claim(9,base),module_ids=[],experience_ids=[],material_ids=[],facts=[],evidence=base,**common)
    dest_index=len(graph['entities'])
    graph['entities'] += [dict(id='northeast-cn',kind='destination',names={'zh':'中国东北','en':'Northeast China'},
        aliases=['東北','东北','黑龙江','吉林'],evidence=base,status='approved',source_version=common['source_version']),route]
    def add(key,value,refs):
        fid=rid+'-f'+str(len(route['facts'])+1)
        route['facts'].append(dict(id=fid,key=key,value=value,status='approved',audience='customer',evidence=refs))
        return fid
    for key,span,value in FACTS:
        refs=[evidence('cn',span)]
        if key=='included':refs.append(evidence('en','365–368'))
        if key=='service_scope':refs.append(evidence('en','355–359'))
        if 'WhatsApp' in value:refs.append(evidence('en','91–94'))
        add(key,value,refs)
    def link(entity,key):
        mid='winter-'+key
        entity['material_ids'].append(mid)
        by_id[mid]['entity_ids'].append(entity['id'])
    by_id={}
    for key,entry in media.items():
        mid='winter-'+key
        refs=[evidence('cn',str(entry['locator'])+'–'+str(entry['locator']+2)),
              dict(source_id=entry['name'],sha256=entry['sha256'],pointer=key,source_kind='business_document')]
        enabled=key!='HB67'
        m=dict(id=mid,sha256=entry['sha256'],blob_path='data/blobs/'+entry['sha256'],mime_type='image/jpeg',
            entity_ids=[],caption=key+' '+entry['caption']+'（示意，非包含凭据）',evidence=refs,
            status='approved' if enabled else 'imported')
        if enabled:m['usage_permission']=claim(True,refs)
        graph['materials'].append(m)
        by_id[mid]=m
        if key in ['HB01','HB10','HB37','HB38','HB39','HB54','HB55','HB56','HB57','HB58','HB65','HB66']:
            link(route,key)
    for n,(start,end,hotel,activities,images) in enumerate(DAYS,1):
        refs=[dict(source_id=k,sha256=media[k]['sha256'],pointer='Day '+str(n),source_kind='business_document') for k in ('HB66','HB65')]
        mid=rid+'-d'+str(n)
        module=dict(id=mid,kind='module',names={'zh':'东北第'+str(n)+'天 '+start},summary=activities,evidence=refs,
            duration_days=claim(1,refs),start_place=claim(start,refs),material_ids=[],independent_sale='not_allowed',**common)
        if end:module['end_place']=claim(end,refs)
        if hotel:module['overnight']=claim(hotel,refs)
        for image in images:link(module,f'HB{image:02}')
        graph['entities'].append(module)
        route['module_ids'].append(mid)
    extra=[576,581,585,589,593,597,601,606]
    for i in [*range(508,576,4),*extra]:
        name=text[str(i)]
        included=i<576
        scope='九日参考，开放及观景按当日条件。' if included else '不列为九日已含，加点需另核。'
        refs=[evidence('cn',f'{i}–{i+2}')]
        info=scope+(text[str(i+2)] if included else '')
        eid=rid+'-poi'+str(i)
        place=dict(id=eid,kind='experience',names={'zh':name},summary=info,evidence=refs,material_ids=[],**common)
        if included:route['experience_ids'].append(eid)
        graph['entities'].append(place)
    for m in by_id.values():
        if not m['entity_ids'] and m['status']=='approved':
            # Searchable photo library is separate from itinerary inclusions.
            m['entity_ids'].append('northeast-cn')
            graph['entities'][dest_index].setdefault('material_ids',[]).append(m['id'])
    items=[]
    for n,(zh,en,images,cn,en_span) in enumerate([
        ('这趟从哈尔滨玩到吉林，2位起就能自己一团。有专车和普通话司机兼向导，先给您看看冰雪大世界的夜景和整条路线～',
         'This private winter trip takes you from Harbin to Jilin, with your own vehicle and a Mandarin-speaking driver-guide for two or more guests. Here’s the route and a glimpse of Ice and Snow World at night.',
         ['HB66','HB01'],'73–82','119–129'),
        ('雪乡那晚住农家小院，一家一间东北炕房，有独立卫浴。后面还能到长白山和松花湖，天池能不能看到要看当天的天气和开放情况。',
         'In Snow Town your family has its own farmhouse room with a heated kang bed and private bathroom. The route also takes in Changbai Mountain and Songhua Lake. Access to Heaven Lake depends on the weather and opening conditions.',
         ['HB38'],'83–84, 127, 132','130–133')],1):
        fid=add('introduction_copy',{'zh':zh,'en':en},[evidence('cn',cn),evidence('en',en_span),evidence('en','355–359')])
        items.append(dict(id='winter-text'+str(n),kind='fact',reference_id=fid))
        for key in images:
            items.append(dict(id='winter-photo'+key,kind='material',reference_id='winter-'+key,
                image_role='overview' if key=='HB66' else 'scene',
                material_by_language={'en':'winter-HB65'} if key=='HB66' else {}))
    graph['introductions'].append(dict(id=rid+'-intro',product_id=rid,version='winter-'+ZIP_SHA[:12],items=items,status='approved',evidence=base))
    cfg['modes']['sales']['value_followup_minutes']=15
    cfg['skills']['introduction']['instructions']=(
        '先看產品對應的介紹方式。明確要看或已選產品，用 read_catalog 確認，再用 present(kind=introduction, ids=[產品], display_language=客人要求的資料語言) 展示編排好的介紹。'
        '客人主動選定完整產品並補人數，先當作要看這條線，還沒要求報價；重複點選同一項只介紹一次。單純廣告曝光、模糊興趣不代表選定。只問價或局部問題直接回答；既選線又詢價則介紹後回答費用。已展示不重發，插話或改線優先處理新需求。'
        '看回執接話，選一個客人未說過、容易回應的問題。顧慮先解決，再談下一步。')
    cfg['skills']['reengagement']['instructions']=(
        '沉默到期，找一個客人真正在意而還沒解決的點。可以補一個有依據的新亮點，或留一個很容易回答的小選擇。'
        '已問過、已邀請未回、沒有新價值時可直接 wait。尊重拒絕，回來先答新問題。先前僅提出幫忙不代表已辦妥。')
    cfg['scoped_methods']['winter_consultation']=dict(
        status='approved',entity_ids=[rid],summary='Harbin / Northeast China / J旅 • fan enquiries, short photo introduction, service and consultation',
        instructions='''哈尔滨只提供参考安排。先答客人当前问题。泛问先聊城市冰雪还是自然滑雪，感兴趣再邀看九天。明确要看则用 introduction 包，简短图文，不逐日念。只问某站就答那一段。人数明确再用对应车型参考图。
一次留一个容易回答的问题，已知不再问。按需要了解想去的点、出发地、日期、可玩天数、人数和出行证件类型，不索号码。讲英语不等于要英文导游。英语用英语地图，中英夹杂可用简体。回程订票前核实散团点。
来源是J旅时先接住粉丝，推荐与博主自排行程分清，合作问到如实说，优惠仅客人主动问或报暗号时查 fan_offer，说明一次可帮忙核实是否适用。普通询价与滑雪、住宿等后续答疑聚焦新问题。费用逐团核实，优惠待核时不计入总价。给出值得继续的帮助后，模式允许才邀请微信或 WhatsApp，英文用 WhatsApp。用我来承接，已拒绝或留过不再追问。
沉默先看能否补一次未展示的短介绍，后续按未解顾虑换角度，不重复图片和邀联。''',
        evidence=[evidence('cn','26–95, 319–328, 385–468'),evidence('en','85–135')])
    os.environ['MODEL_PROFILES']=(BASE/'validation/delivery/profiles.json').read_text('utf8')
    return compile_catalog_release(cfg,graph,trial=True)


if __name__=='__main__':
    snap=candidate()
    write(WORK/'trial.json',snap)
    print(snap['digest'],len(snap['catalog']['entities']))
