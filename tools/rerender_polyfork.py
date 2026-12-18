import json, os, glob, zipfile, subprocess, time, sys
sys.path.insert(0, 'tools')
from polyfork_render import render

subprocess.run(['git', 'config', 'user.name', 'github-actions[bot]'], check=True)
subprocess.run(['git', 'config', 'user.email', '41898282+github-actions[bot]@users.noreply.github.com'], check=True)
ok = 0
fail = []
pending = 0


def push():
    for i in range(3):
        subprocess.run(['git', 'pull', '--rebase'], check=True)
        if subprocess.run(['git', 'push']).returncode == 0:
            return
        time.sleep(5)


for p in sorted(glob.glob('*/meta.json')):
    slug = os.path.dirname(p)
    try:
        z = glob.glob(slug + '/*.zip')[0]
        with zipfile.ZipFile(z) as zf:
            nm = [x for x in zf.namelist() if x.lower().endswith('.glb')][0]
            data = zf.read(nm)
        render(data, slug + '/preview.png')
        subprocess.run(['git', 'add', slug + '/preview.png'], check=True)
        ok += 1
        pending += 1
        print('RERENDERED', slug, os.path.getsize(slug + '/preview.png'))
    except Exception as e:
        print('RERENDER-FAIL', slug, e)
        fail.append(slug)
    if pending >= 60:
        subprocess.run(['git', 'commit', '-m', '미리보기 재렌더 %d개(정점 색상 반영)' % pending], check=True)
        push()
        pending = 0
if pending > 0:
    subprocess.run(['git', 'commit', '-m', '미리보기 재렌더 %d개(정점 색상 반영)' % pending], check=True)
    push()
print('DONE rerendered', ok, 'failed', len(fail), fail[:20])
