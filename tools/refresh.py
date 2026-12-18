#!/usr/bin/env python3
# 新番季度表 data refresh.  Usage: python3 -I refresh.py WORKDIR OUTDIR [PREVIOUS_anime.json]
# Rebuilds OUTDIR/data/anime.json, OUTDIR/data/meta.json and OUTDIR/packs/<YEAR-SEASON>.json (base64 WebP covers) from AniList,
# bangumi-data (npm) and the Bangumi API, for every season from 2025 WINTER to the season after today.
# Every download is cached in WORKDIR, so an interrupted run can simply be started again with the same WORKDIR.
# PREVIOUS_anime.json (the currently published data/anime.json) is optional: every show in it stays in, whatever its
# popularity now, so marked shows never drop out, and the summary lists what was added and what disappeared.
# With --past it builds the past-years section instead: OUTDIR/past/anime.json, OUTDIR/past/meta.json and
# OUTDIR/past/packs/<YEAR>.json with the most popular shows of each year from 1990 to 2024, plus an 'old' group for
# everything earlier; PREVIOUS is then the published past/anime.json.  Usage: python3 -I refresh.py --past WORKDIR OUTDIR [PREVIOUS]
import base64, datetime, glob, html, io, json, os, re, subprocess, sys, tarfile, time, unicodedata, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
try:
    from PIL import Image
except ImportError:
    sys.exit('Pillow is missing: run  python3 -m pip install pillow  and start again')

PAST = '--past' in sys.argv[1:]
ARGS = [a for a in sys.argv[1:] if a != '--past']
W, OUT = ARGS[0], ARGS[1]
for d in ('anilist', 'bgm', 'search', 'covers', 'bdata'): os.makedirs(os.path.join(W, d), exist_ok=True)
for d in (('past', 'past/packs') if PAST else ('data', 'packs')): os.makedirs(os.path.join(OUT, d), exist_ok=True)
UA = 'Mozilla/5.0 (compatible; anime-season-app/1.0; personal use)'
ORD = ['WINTER', 'SPRING', 'SUMMER', 'FALL']
today = datetime.date.today()
NEXT = today.year * 4 + (today.month - 1) // 3 + 1
SEASONS = [f'{i // 4}-{ORD[i % 4]}' for i in range(2025 * 4, NEXT + 1)]
prev = {}
if len(ARGS) > 2:
    try: prev = {o['id']: o for o in json.load(open(ARGS[2], encoding='utf-8')) if isinstance(o, dict) and isinstance(o.get('id'), int)}
    except Exception as e: print('WARNING: previous data not readable, continuing without it:', e, file=sys.stderr)

def http(url, data=None, tries=5):
    for a in range(tries):
        try:
            h = {'User-Agent': UA, 'Accept': 'application/json'}
            if data is not None: h['Content-Type'] = 'application/json'
            req = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(), headers=h)
            with urllib.request.urlopen(req, timeout=60) as r: return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404: return None
            wait = int(e.headers.get('Retry-After') or 0) if e.code == 429 else 0
            print('retry', url[:90], e.code, file=sys.stderr); time.sleep(max(wait, 4 * (a + 1)))
        except Exception as e:
            print('retry', url[:90], e, file=sys.stderr); time.sleep(4 * (a + 1))
    raise RuntimeError('giving up on ' + url)

# 1. AniList: every Japanese TV / TV_SHORT / ONA / MOVIE per season. Popularity only grows, so a show once kept stays kept.
Q = '''query($season:MediaSeason,$year:Int,$page:Int){Page(page:$page,perPage:50){pageInfo{hasNextPage}
media(season:$season,seasonYear:$year,type:ANIME,isAdult:false,countryOfOrigin:"JP",format_in:[TV,TV_SHORT,ONA,MOVIE],sort:POPULARITY_DESC){
id idMal title{romaji native english} format status episodes duration startDate{year month day} endDate{year month day} source genres
tags{name rank isMediaSpoiler isGeneralSpoiler category} studios(isMain:true){nodes{name}} averageScore popularity
coverImage{large color} description(asHtml:false) airingSchedule(perPage:50){nodes{episode airingAt}}}}}'''
media = {}
for sea in ([] if PAST else SEASONS):
    p = f'{W}/anilist/{sea}.json'
    if not os.path.exists(p):
        y, s = sea.split('-'); allm, page = [], 1
        while True:
            d = json.loads(http('https://graphql.anilist.co', {'query': Q, 'variables': {'season': s, 'year': int(y), 'page': page}}))
            if d.get('errors'): raise RuntimeError(d['errors'])
            pg = d['data']['Page']; allm += pg['media']
            if not pg['pageInfo']['hasNextPage']: break
            page += 1; time.sleep(2.5)
        json.dump(allm, open(p, 'w', encoding='utf-8'), ensure_ascii=False); time.sleep(2.5)
    media[sea] = [m for m in json.load(open(p, encoding='utf-8')) if (m['popularity'] or 0) >= (300 if m['format'] == 'MOVIE' else 60) or m['id'] in prev]
    print('anilist', sea, len(media[sea]), flush=True)
GROUPS = SEASONS

# 1b. --past: per year, the shows that started that year, most popular first; each lands in the group of its own season's
# year (a show starting late December can count as next year's winter), and anything from 2025 WINTER on is left to the
# current data. Up to 100 a year (80 before 1990) with AniList popularity of at least 1000 (2000 for films, 3000 for
# OVAs). OVAs count only before 2000: until then they were a main way anime came out, later ones are mostly extras of a
# TV series.
# Shows in PREVIOUS are always kept, fetched by id if they no longer make the top pages.
PAST_FIRST, PAST_LAST = 1990, 2024
PAST_MIN = lambda g: 60 if g == 'old' else 80 if int(g) >= 2004 else 20  # sanity floor per group (built 2026-12: 32-100)
PAST_BGM = 0.8                                                              # share with a Bangumi match (built 2026-12: 97%)
def sea_of(m):
    if m.get('season') and m.get('seasonYear'): return f"{m['seasonYear']}-{m['season']}"
    sd = m.get('startDate') or {}
    return f"{sd['year']}-{ORD[((sd.get('month') or 1) - 1) // 3]}" if sd.get('year') else None
if PAST:
    GROUPS = [str(y) for y in range(PAST_LAST, PAST_FIRST - 1, -1)] + ['old']
    QP = Q.replace('$season:MediaSeason,$year:Int,', '$from:FuzzyDateInt,$to:FuzzyDateInt,').replace(
        'media(season:$season,seasonYear:$year,', 'media(startDate_greater:$from,startDate_lesser:$to,').replace(
        'coverImage{large color}', 'season seasonYear coverImage{large color}')
    QI = QP.replace('$from:FuzzyDateInt,$to:FuzzyDateInt,', '$ids:[Int],').replace('startDate_greater:$from,startDate_lesser:$to,', 'id_in:$ids,')
    QO = QP.replace('format_in:[TV,TV_SHORT,ONA,MOVIE]', 'format_in:[TV,TV_SHORT,ONA,MOVIE,OVA]')
    QI = QI.replace('format_in:[TV,TV_SHORT,ONA,MOVIE]', 'format_in:[TV,TV_SHORT,ONA,MOVIE,OVA]')
    assert QP.count('$from') == 2 and QP.count('season seasonYear') == 1 and QO.count(',OVA]') == 1 and QI.count('$ids') == 2 and QI.count(',OVA]') == 1
    ova = lambda g: g == 'old' or int(g) < 2000
    def page_of(query, variables):
        d = json.loads(http('https://graphql.anilist.co', {'query': query, 'variables': variables}))
        if d.get('errors'): raise RuntimeError(d['errors'])
        time.sleep(2.5); return d['data']['Page']
    raw = []
    for g in GROUPS:
        p = f'{W}/anilist/past-{g}{"-ova" if ova(g) else ""}.json'
        if not os.path.exists(p):
            fr, to = (10000101, PAST_FIRST * 10000 + 101) if g == 'old' else ((int(g) - 1) * 10000 + 1231, (int(g) + 1) * 10000 + 101)
            got = []
            for page in range(1, 4):
                pg = page_of(QO if ova(g) else QP, {'from': fr, 'to': to, 'page': page}); got += pg['media']
                if not pg['pageInfo']['hasNextPage']: break
            json.dump(got, open(p, 'w', encoding='utf-8'), ensure_ascii=False)
        raw += json.load(open(p, encoding='utf-8'))
    have = {m['id'] for m in raw}
    miss = sorted(i for i in prev if i not in have)
    for i in range(0, len(miss), 50): raw += page_of(QI, {'ids': miss[i:i + 50], 'page': 1})['media']
    media, taken = {g: [] for g in GROUPS}, set()
    for m in sorted(raw, key=lambda m: -(m['popularity'] or 0)):
        s = sea_of(m)
        if not s or m['id'] in taken: continue
        y, k = s.split('-')
        if int(y) * 4 + ORD.index(k) >= 2025 * 4: continue
        g = 'old' if int(y) < PAST_FIRST else y
        if m['id'] in prev or (len(media[g]) < (80 if g == 'old' else 100) and (m['format'] != 'OVA' or ova(g))
                               and (m['popularity'] or 0) >= {'MOVIE': 2000, 'OVA': 3000}.get(m['format'], 1000)):
            media[g].append(m); taken.add(m['id'])
    for g in GROUPS: print('anilist', g, len(media[g]), flush=True)

# 2. Chinese titles and Bangumi ids from bangumi-data (npm), then Bangumi search for whatever it lacks.
bd = f'{W}/bdata/data.json'
if not os.path.exists(bd):
    subprocess.run(['npm', 'pack', 'bangumi-data', '--silent'], cwd=f'{W}/bdata', check=True, capture_output=True)
    with tarfile.open(sorted(glob.glob(f'{W}/bdata/bangumi-data-*.tgz'))[-1]) as tf:
        open(bd, 'wb').write(tf.extractfile('package/dist/data.json').read())
items = json.load(open(bd, encoding='utf-8'))['items']
norm = lambda s: unicodedata.normalize('NFKC', s or '').replace(' ', '').lower()
by, nat = {'aniList': {}, 'mal': {}}, {}
for it in items:
    nat.setdefault(norm(it['title']), it)
    for x in it.get('sites', []):
        if x['site'] in by: by[x['site']][x['id']] = it

def search(m):
    name = m['title']['native'] or m['title']['romaji']; p = f'{W}/search/{m["id"]}.json'
    if not os.path.exists(p):
        try: raw = http('https://api.bgm.tv/v0/search/subjects?limit=5', {'keyword': name, 'filter': {'type': [2]}}, tries=3)
        except Exception: return None
        open(p, 'wb').write(raw or b'{}'); time.sleep(0.3)
    try: r = json.load(open(p, encoding='utf-8'))
    except Exception: r = {}
    sd = m['startDate']; t0 = datetime.date(sd['year'] or 2000, sd['month'] or 1, sd['day'] or 1)
    for c in r.get('data') or []:
        try: close = abs((datetime.date.fromisoformat(c['date']) - t0).days) <= 60
        except Exception: close = False
        if norm(c.get('name')) == norm(name) or (close and norm(name)[:6] == norm(c.get('name'))[:6]): return str(c['id'])
    return None

def subject(bid):
    p = f'{W}/bgm/{bid}.json'
    if not os.path.exists(p):
        try: raw = http(f'https://api.bgm.tv/v0/subjects/{bid}', tries=3)
        except Exception: return {}
        open(p, 'wb').write(raw or b'{}'); time.sleep(0.3)
    try: return json.load(open(p, encoding='utf-8'))
    except Exception: return {}

allm = [m for L in media.values() for m in L]
info = {}
for m in allm:
    it = by['aniList'].get(str(m['id'])) or (m['idMal'] and by['mal'].get(str(m['idMal']))) or nat.get(norm(m['title']['native']))
    zh = (it.get('titleTranslate', {}).get('zh-Hans') or [None])[0] if it else None
    bid = next((x['id'] for x in it.get('sites', []) if x['site'] == 'bangumi'), None) if it else None
    info[m['id']] = [bid, zh]
need = [m for m in allm if not info[m['id']][0]]
with ThreadPoolExecutor(3) as ex:
    for m, bid in zip(need, ex.map(search, need)): info[m['id']][0] = bid
ids = sorted({v[0] for v in info.values() if v[0]})
with ThreadPoolExecutor(3) as ex: subj = dict(zip(ids, ex.map(subject, ids)))
print('bangumi', len(ids), 'subjects', flush=True)

# 3. Covers: AniList large cover -> 220px wide WebP.
def cover(m):
    p = f'{W}/covers/{m["id"]}.webp'
    if os.path.exists(p): return p
    url = (m.get('coverImage') or {}).get('large')
    try:
        raw = url and http(url, tries=3)
        if not raw: return None
        im = Image.open(io.BytesIO(raw)).convert('RGB')
        im.resize((220, round(im.height * 220 / im.width)), Image.LANCZOS).save(p + '.tmp', 'WEBP', quality=68, method=6)
        os.replace(p + '.tmp', p); return p
    except Exception as e:
        print('cover failed', m['id'], e, file=sys.stderr); return None
with ThreadPoolExecutor(6) as ex: covers = dict(zip([m['id'] for m in allm], ex.map(cover, allm)))
print('covers', sum(1 for v in covers.values() if v), flush=True)

# 4. Records in the shape index.html reads, with Chinese genre and tag names.
G = {'Action': '动作', 'Adventure': '冒险', 'Comedy': '搞笑', 'Drama': '剧情', 'Ecchi': '卖肉', 'Fantasy': '奇幻', 'Horror': '恐怖', 'Mahou Shoujo': '魔法少女', 'Mecha': '机战', 'Music': '音乐', 'Mystery': '悬疑', 'Psychological': '心理', 'Romance': '恋爱', 'Sci-Fi': '科幻', 'Slice of Life': '日常', 'Sports': '运动', 'Supernatural': '超自然', 'Thriller': '惊悚'}
T = dict(x.split('=') for x in '''Female Protagonist=女主角|Male Protagonist=男主角|Magic=魔法|School=校园|Primarily Female Cast=女性群像|Shounen=少年向|Urban=都市|Primarily Teen Cast=青少年|Ensemble Cast=群像剧|Primarily Adult Cast=成人角色|Urban Fantasy=都市奇幻|Isekai=异世界|Seinen=青年向|Episodic=单元剧|Coming of Age=成长|Super Power=超能力|Swordplay=剑戟|Iyashikei=治愈|Medieval=中世纪|Demons=恶魔|Surreal Comedy=无厘头|Animals=动物|Work=职场|Female Harem=后宫|Found Family=羁绊家人|Cute Girls Doing Cute Things=萌系日常|Primarily Male Cast=男性群像|Gore=血腥|CGI=3DCG|Slapstick=闹剧|Historical=历史|Food=美食|Royal Affairs=宫廷|Guns=枪战|Chibi=Q版|Travel=旅行|LGBTQ+ Themes=LGBTQ+|Family Life=家庭|Parody=恶搞|Politics=政治|Tsundere=傲娇|Henshin=变身|Elf=精灵|Yuri=百合|Robots=机器人|Full CGI=全3DCG|Shapeshifting=变形|Philosophy=哲学|Shoujo=少女向|Idol=偶像|Crime=犯罪|Foreign=异国|Anti-Hero=反英雄|Coastal=海边|Kemonomimi=兽耳|Gods=神明|Rural=乡村|War=战争|Ojou-sama=大小姐|Detective=侦探|Assassins=刺客|Military=军事|Otaku Culture=御宅文化|Anthropomorphism=拟人|Monster Girl=魔物娘|Survival=生存|School Club=社团|Love Triangle=三角恋|Aliens=外星人|Post-Apocalyptic=末世|Kuudere=三无|Revenge=复仇|Dungeon=地下城|Video Games=游戏|Meta=元叙事|Dystopian=反乌托邦|Martial Arts=武术|Witch=魔女|Youkai=妖怪|Artificial Intelligence=人工智能|Dragons=龙|Primarily Child Cast=儿童角色|Curses=诅咒|Primarily Animal Cast=动物主角|Kids=儿童向|Ghost=幽灵|Disability=残障|Exorcism=驱魔|Educational=科普|Virtual World=虚拟世界|Tomboy=假小子|Gyaru=辣妹|Unrequited Love=单恋|Josei=女性向|Body Horror=肉体恐怖|College=大学|Cohabitation=同居|Villainess=恶役千金|Kaiju=怪兽|Religion=宗教|Class Struggle=阶级|Mythology=神话|Maids=女仆|Superhero=超级英雄|Creature Taming=驯兽|Gender Bending=性转|Boarding School=寄宿学校|Interspecies=异种族|Restaurant=餐厅|Ninja=忍者|Teacher=教师|Monster Boy=魔物男|Kingdom Management=领地经营|Parenthood=育儿|Adoption=收养|Marriage=婚姻|Acting=演艺|Bullying=霸凌|Drawing=绘画|Orphan=孤儿|Tokusatsu=特摄|Medicine=医疗|Samurai=武士|Band=乐队|Fairy=妖精|Rehabilitation=康复|Vampire=吸血鬼|Athletics=田径|Space=宇宙|Dancing=舞蹈|Nekomimi=猫耳|Police=警察|Fugitive=逃亡|Cute Boys Doing Cute Things=萌系男子|Crossdressing=异装|Cyborg=改造人|Conspiracy=阴谋|Economics=经济|Fairy Tale=童话|Office=办公室|Arranged Marriage=包办婚姻|Ships=船|Espionage=谍战|Language Barrier=语言障碍|Body Image=身材|Office Lady=职场女性|Death Game=死亡游戏|Environmental=环保|Cyberpunk=赛博朋克|Delinquents=不良|Super Robot=超级系机器人|Age Regression=返老还童|Boys' Love=耽美|Denpa=电波|Real Robot=真实系机器人|Outdoor Activities=户外|Archery=射箭|Wilderness=荒野|Male Harem=逆后宫|Amnesia=失忆|Yakuza=极道|Slavery=奴隶|VTuber=虚拟主播|Hikikomori=家里蹲|Musical Theater=音乐剧|Drugs=毒品|Fake Relationship=假恋人|Snowscape=雪景|Yandere=病娇|Crossover=联动|Criminal Organization=犯罪组织|Gangs=帮派|Desert=沙漠|Rock Music=摇滚|No Dialogue=无对白|Fashion=时尚|Estranged Family=家庭失和|Card Battle=卡牌对战|Spearplay=枪术|Angels=天使|Twins=双胞胎|Stop Motion=定格动画|Battle Royale=大逃杀|Anthology=短篇集|Mermaid=人鱼|Lost Civilization=失落文明|Fitness=健身|Zombie=丧尸|Ancient China=古代中国|Classical Music=古典音乐|Space Opera=太空歌剧|Writing=写作|Cosplay=Cosplay|Femboy=伪娘|Bar=酒吧|Exiled=流放|Satire=讽刺|Alchemy=炼金术|Chuunibyou=中二病|Skeleton=骷髅|Cult=邪教|Cultivation=修仙|Inseki=义兄妹|Inn=旅馆|Reverse Isekai=逆异世界|Photography=摄影|Butler=管家|Vocal Synth=虚拟歌姬|Steampunk=蒸汽朋克|Terrorism=恐怖袭击|Cosmic Horror=克苏鲁|Shrine Maiden=巫女|Time Loop=时间循环|Cars=赛车|Rescue=救援|Proxy Battle=代理战斗|Motorcycles=摩托|Firefighters=消防员|Nun=修女|Achronological Order=非线性叙事|Werewolf=狼人|Classic Literature=古典文学|Baseball=棒球|Konbini=便利店|Trains=铁道|Ice Sports=冰上运动|E-Sports=电竞|Mafia=黑手党|Time Manipulation=时间操控|Tragedy=悲剧|Basketball=篮球|Football=足球|Swimming=游泳|Volleyball=排球|Tennis=网球|Boxing=拳击|Golf=高尔夫|Camping=露营|Fishing=钓鱼|Mahjong=麻将|Shogi=将棋|Go=围棋|Cycling=自行车|Agriculture=农业|Pirates=海盗|Board Game=桌游|Gambling=赌博|Astronomy=天文|Rakugo=落语|Clone=克隆|Body Swapping=灵魂互换|Biographical=传记|Table Tennis=乒乓球|Mountaineering=登山|Manzai=漫才|Aviation=航空|Necromancy=死灵术|Elderly Protagonist=老年主角|Wrestling=摔角|Wuxia=武侠|Badminton=羽毛球|Goblin=哥布林|Tanks=坦克|Circus=马戏|Prophecy=预言|Dinosaurs=恐龙|Horticulture=园艺|Makeup=化妆|Pandemic=疫情|Prison=监狱|Software Development=软件开发|Matchmaking=相亲|Modeling=模特|Parkour=跑酷|Hip-hop Music=嘻哈|Metal Music=金属乐|Cowboys=牛仔|Scuba Diving=潜水|Afterlife=死后世界|Alternate Universe=平行世界|Time Skip=时间跳跃|Dissociative Identities=多重人格'''.split('|'))
SRC = {'ORIGINAL': '原创', 'MANGA': '漫画改', 'LIGHT_NOVEL': '轻小说改', 'VISUAL_NOVEL': 'GAL改', 'VIDEO_GAME': '游戏改', 'GAME': '游戏改', 'NOVEL': '小说改', 'WEB_NOVEL': '网文改', 'DOUJINSHI': '同人改', 'ANIME': '动画衍生', 'LIVE_ACTION': '真人改', 'COMIC': '漫画改', 'MULTIMEDIA_PROJECT': '企划', 'PICTURE_BOOK': '绘本改', 'OTHER': '其他'}
kana = re.compile('[぀-ヿ]')
def clean(s, n=420):
    s = html.unescape(re.sub(r'<[^>]+>', '', s or '')).replace('\r', '')
    s = re.sub(r'\(Source:[^)]*\)', '', s); s = re.sub(r'\[Written by[^\]]*\]', '', s); s = re.sub(r'\n{2,}', '\n', s).strip()
    return s if len(s) <= n else s[:n].rstrip() + '…'
def sched(m, ep):
    # air: the first airing time. k: how many episodes come out within 20 hours of it, 2 for a double premiere,
    # every episode for a Netflix-style drop or a one-day marathon (the page then stops counting it as weekly).
    # z: when episode ep (the last, as far as the page knows) airs, if the schedule reaches it, so a run with break
    # weeks ends on the real date.
    ns = [n for n in ((m.get('airingSchedule') or {}).get('nodes') or []) if n and n.get('airingAt')]
    if not ns: return None, 1, None
    ts = sorted(n['airingAt'] for n in ns)
    z = [n['airingAt'] for n in ns if ep and n.get('episode') == ep]
    return ts[0], sum(1 for t in ts if t - ts[0] < 20 * 3600), (z[0] if z else None)
def ymd(d):
    if not d or not d.get('year') or not d.get('month'): return None
    return f"{d['year']:04d}-{d['month']:02d}" + (f"-{d['day']:02d}" if d.get('day') else '')

out, seen, packs = [], set(), {}
for sea in GROUPS:
    for m in media[sea]:
        if m['id'] in seen: continue
        seen.add(m['id'])
        bid, zh0 = info[m['id']]; b = (subj.get(bid) or {}) if bid else {}
        zh = (b.get('name_cn') or zh0 or '').strip()
        bs = (b.get('summary') or '').strip()
        summ, sl = (clean(bs), 'ja' if len(kana.findall(bs)) > len(bs) * 0.05 else 'zh') if bs else (clean(m['description']), 'en')
        tags = [[T[t['name']], t['rank']] for t in sorted(m['tags'], key=lambda t: -t['rank'])
                if t['name'] in T and t['rank'] >= 55 and not t['isMediaSpoiler'] and not t['isGeneralSpoiler'] and t['category'] != 'Sexual Content'][:10]
        r = b.get('rating') or {}
        ep = m['episodes'] or (b.get('eps') or None); air, k, z = sched(m, ep)
        rec = {'id': m['id'], 'mal': m['idMal'], 'bgm': int(bid) if bid and b.get('id') else None, 's': sea_of(m) if PAST else sea, 'zh': zh or None,
               'ja': m['title']['native'], 'ro': m['title']['romaji'], 'en': m['title']['english'], 'f': m['format'], 'st': m['status'],
               'ep': ep, 'dur': m['duration'], 'src': SRC.get(m['source'] or 'OTHER', '其他'),
               'd': ymd(m['startDate']), 'e': ymd(m['endDate']), 'air': air,
               'g': [G[g] for g in m['genres'] if g in G], 't': tags, 'stu': [n['name'] for n in m['studios']['nodes']][:2],
               'as': m['averageScore'], 'bs': r.get('score') or None, 'bn': r.get('total') or 0, 'pop': m['popularity'],
               'c': (m.get('coverImage') or {}).get('color'), 'sum': summ, 'sl': sl}
        if k > 1: rec['k'] = k
        if z and z > air and m['status'] not in ('FINISHED', 'CANCELLED'): rec['z'] = z
        if PAST: rec['pk'] = sea
        p = covers.get(m['id'])
        if p:
            pk = packs.setdefault(sea, {}); rec['cv'] = [len(pk), os.path.getsize(p)]
            pk[str(m['id'])] = base64.b64encode(open(p, 'rb').read()).decode()
        out.append(rec)

# 5. Sanity checks before anything is written, then the output files and a summary.
per = {}
for rec in out: k = rec['pk'] if PAST else rec['s']; per[k] = per.get(k, 0) + 1
summary = {'date': today.isoformat(), 'range': [PAST_FIRST, PAST_LAST], 'groups': per} if PAST else {'date': today.isoformat(), 'newest_season': SEASONS[-1], 'seasons': per}
summary.update({'total': len(out), 'with_chinese_title': sum(1 for x in out if x['zh']), 'with_bangumi': sum(1 for x in out if x['bgm']),
                'with_cover': sum(1 for x in out if x.get('cv'))})
new_ids = {x['id'] for x in out}
gone = [g for i, g in prev.items() if i not in new_ids]
if prev:
    summary['previous_total'] = len(prev); summary['added'] = len(new_ids - set(prev))
    summary['gone'] = [f"{g.get('zh') or g.get('ja') or g.get('ro')} ({g.get('s')})" for g in gone]
print(json.dumps(summary, ensure_ascii=False, indent=1))
if PAST: small = [g for g in GROUPS if per.get(g, 0) < PAST_MIN(g)]
else: small = [s for s in SEASONS if per.get(s, 0) < (15 if s == SEASONS[-1] else 40)]
if small or summary['with_cover'] < 0.9 * len(out) or summary['with_bangumi'] < (PAST_BGM if PAST else 0.8) * len(out) or len(gone) > max(15, 0.03 * len(prev)):
    sys.exit('SANITY CHECK FAILED, nothing written: ' + json.dumps({'seasons_too_small': small, 'with_cover': summary['with_cover'], 'with_bangumi': summary['with_bangumi'], 'total': len(out), 'gone': len(gone)}))
DD, PD = (f'{OUT}/past', f'{OUT}/past/packs') if PAST else (f'{OUT}/data', f'{OUT}/packs')
for s, c in packs.items():
    with open(f'{PD}/{s}.json', 'w', encoding='utf-8') as fh: json.dump({'s': s, 'c': c}, fh, separators=(',', ':'))
with open(f'{DD}/anime.json', 'w', encoding='utf-8') as fh:
    fh.write('[\n' + ',\n'.join(json.dumps(o, ensure_ascii=False, separators=(',', ':')) for o in out) + '\n]\n')
json.dump(summary, open(f'{DD}/meta.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('OK: wrote', len(out), 'shows and', len(packs), 'cover packs to', OUT)
