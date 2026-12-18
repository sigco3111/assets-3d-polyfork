import json, os, re, glob, zipfile, time, datetime, subprocess, urllib.request, sys
sys.path.insert(0, 'tools')
from polyfork_render import render

NL = chr(10)
UA = 'asset-catalog-collector (github.com/sigco3111/assets-3d-polyfork)'
MAXN = 25
try:
    ln = open('triggers/polyfork-live3.txt', encoding='utf-8').read().strip().splitlines()[-1]
    m = re.match(r'run\s+(\d+)', ln)
    if m:
        MAXN = min(int(m.group(1)), 40)
except Exception:
    pass
for k in ('triggers/auto-collect-stop.txt', 'triggers/polyfork-stop.txt'):
    if os.path.exists(k):
        print('KILL-SWITCH', k)
        raise SystemExit(0)


class Backoff(Exception):
    pass


def get(url, tries=4):
    err = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA})
            return urllib.request.urlopen(req, timeout=60).read()
        except urllib.error.HTTPError as e:
            err = e
            if e.code == 429:
                time.sleep(30 * (i + 1))
                continue
            time.sleep(2)
        except Exception as e:
            err = e
            time.sleep(2)
    raise err


repo = os.environ.get('GITHUB_REPOSITORY', '')
try:
    rq = urllib.request.Request('https://api.github.com/repos/' + repo, headers={'Authorization': 'Bearer ' + os.environ.get('GH_TOKEN', ''), 'User-Agent': 'collector'})
    size_mb = json.loads(urllib.request.urlopen(rq, timeout=30).read())['size'] / 1024.0
except Exception as e:
    print('SIZE-CHECK-FAIL', e)
    raise SystemExit(0)
print('REPO-MB', round(size_mb, 1))
if size_mb > 547:
    print('SIZE-CAP')
    raise SystemExit(0)

urls = set()
names = set()
folders = set(os.path.basename(os.path.dirname(p)) for p in glob.glob('*/meta.json'))
for p in glob.glob('*/meta.json'):
    try:
        m = json.load(open(p, encoding='utf-8'))
        urls.add(m.get('url', ''))
        names.add(m.get('name', '').lower())
    except Exception:
        pass
LICP = [p for p in ['LICENSE.txt'] + glob.glob('*/LICENSE.txt') if os.path.exists(p)]
assert LICP, 'no LICENSE template'
LIC = open(LICP[0], encoding='utf-8').read()
SK = 'docs/polyfork-skip.txt'
skipped = set()
if os.path.exists(SK):
    skipped = set(l.split(' ')[0] for l in open(SK, encoding='utf-8').read().splitlines() if l.strip())
today = (datetime.datetime.utcnow() + datetime.timedelta(hours=9)).strftime('%Y-%m-%d')
subprocess.run(['git', 'config', 'user.name', 'github-actions[bot]'], check=True)
subprocess.run(['git', 'config', 'user.email', '41898282+github-actions[bot]@users.noreply.github.com'], check=True)
newskips = []


def skip(pid, why):
    print('SKIP', pid, why)
    newskips.append(pid + ' ' + why)


cat = json.loads(get('https://raw.githubusercontent.com/lucas-martinic/polyfork-catalog/main/catalog.json'))
rows = cat.get('assets') or []
print('CATALOG', len(rows), 'MAXN', MAXN)
n = 0
for r in rows:
    if n >= MAXN:
        break
    pid = r['id']
    title = (r.get('title') or '').strip()
    url = 'https://polyfork.dev/asset/' + pid
    if url in urls or pid in skipped:
        continue
    time.sleep(1.5)
    try:
        d = json.loads(get('https://polyfork.dev/api/assets/' + pid))
    except Exception as e:
        print('DETAIL-FAIL', pid, e)
        continue
    lic = str(d.get('license') or '')
    credit = str(d.get('credit') or '').strip()
    if d.get('free') is not True or 'CC BY 4.0' not in lic or 'by Polyfork' not in credit:
        skip(pid, 'license-or-flags')
        continue
    glb = (d.get('download') or {}).get('glb') or r.get('glb') or ('https://polyfork.dev/cdn/%s.glb' % pid)
    if not glb.startswith('https://polyfork.dev/'):
        skip(pid, 'odd-glb-url')
        continue
    try:
        data = get(glb)
    except Exception as e:
        print('GLB-FAIL', pid, e)
        continue
    if len(data) == 0 or len(data) > 5000000:
        skip(pid, 'glb-size-%d' % len(data))
        continue
    slug = re.sub('[^a-z0-9]+', '-', title.lower()).strip('-') or pid
    if slug in folders:
        slug = slug + '-' + pid[-6:]
    name = title if title.lower() not in names else title + ' (' + pid[-6:] + ')'
    try:
        os.makedirs(slug)
        render(data, slug + '/preview.png')
        psz = os.path.getsize(slug + '/preview.png')
        assert 0 < psz < 1000000
    except Exception as e:
        print('RENDER-FAIL', pid, e)
        subprocess.run(['rm', '-rf', slug])
        skip(pid, 'render-fail')
        continue
    with zipfile.ZipFile(slug + '/' + slug + '.zip', 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(slug + '.glb', data)
    attr = '%s by Polyfork (https://polyfork.dev/asset/%s), CC BY 4.0' % (title, pid)
    meta = {'name': name, 'slug': slug, 'zip': slug + '.zip', 'file': slug + '/' + slug + '.zip', 'author': 'Polyfork', 'url': url, 'license': 'CC-BY 4.0', 'attr': attr, 'date': today, 'tags': '3d,polyfork,lowpoly', 'notes': 'Polyfork 무료 모델, 메시(GLB)는 CC BY 4.0 선택 (https://polyfork.dev/licensing 확인); 미리보기는 GLB 를 러너에서 정점 색상까지 반영해 직접 렌더; 자동 수집', 'preview': 'preview.png', 'kind': '3D 모델'}
    open(slug + '/meta.json', 'w', encoding='utf-8').write(json.dumps(meta, ensure_ascii=False, indent=1))
    open(slug + '/LICENSE.txt', 'w', encoding='utf-8').write(LIC)
    open(slug + '/LICENSE-SOURCE.txt', 'w', encoding='utf-8').write('Source: ' + url + NL + 'License: CC-BY 4.0 (Polyfork 무료 모델 메시 파일, CC BY 4.0 선택)' + NL + 'Checked: ' + today + ' (GitHub Actions runner, https://polyfork.dev/licensing)' + NL + 'Note: 썸네일/렌더/HD/mjs 는 CC BY 범위 밖이라 포함하지 않음')
    open(slug + '/CREDITS.txt', 'w', encoding='utf-8').write(title + NL + '제작자: Polyfork' + NL + '출처: ' + url + NL + '라이선스: CC-BY 4.0' + NL + '표기: ' + attr)
    open(slug + '/pack.md', 'w', encoding='utf-8').write('# ' + title + NL + NL + '- 라이선스: CC-BY 4.0' + NL + '- 출처: ' + url + NL + '- 제작자: Polyfork' + NL + '- 수집일: ' + today + ' (Polyfork 자동 수집)' + NL + '- 파일: ' + slug + '.zip (GLB 포함)' + NL + '- 저장: 저장소 트리 ' + slug + '/' + slug + '.zip' + NL + '- 미리보기: GLB 를 러너에서 직접 렌더')
    subprocess.run(['git', 'add', slug], check=True)
    subprocess.run(['git', 'commit', '-m', '에셋: ' + title + ' 추가'], check=True)
    urls.add(url)
    names.add(name.lower())
    folders.add(slug)
    n += 1
    print('ADDED', pid, slug, len(data), psz)
    if n % 10 == 0:
        for i in range(3):
            subprocess.run(['git', 'pull', '--rebase'], check=True)
            if subprocess.run(['git', 'push']).returncode == 0:
                break
            time.sleep(5)
if newskips:
    os.makedirs('docs', exist_ok=True)
    open(SK, 'a', encoding='utf-8').write(NL.join(newskips) + NL)
    subprocess.run(['git', 'add', SK], check=True)
    subprocess.run(['git', 'commit', '-m', 'polyfork 건너뜀 기록'], check=True)
if n > 0 or newskips:
    for i in range(3):
        subprocess.run(['git', 'pull', '--rebase'], check=True)
        if subprocess.run(['git', 'push']).returncode == 0:
            break
        time.sleep(5)
print('DONE added', n, 'skipped', len(newskips))
