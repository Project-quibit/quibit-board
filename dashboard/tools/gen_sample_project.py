# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

# 从示例项目（EasyVtuberStudio）的 git 仓库生成演示数据：repo-data.js、manual-data.js（PB-52-4）
# 用法：python -I gen_sample_project.py <仓库路径> <输出目录> [需隐藏的个人标识]
# 只取最近几次提交里的少量文本文件，每个截断到前若干行；正文里的盘符路径一律抹掉。
import json, re, subprocess, sys
from pathlib import Path

REPO, OUT = Path(sys.argv[1]), Path(sys.argv[2])
N_COMMITS, FILES_PER, LINES = 7, 6, 60
TEXT = {'.py', '.md', '.txt', '.bat', '.ps1', '.json', '.toml', '.yaml', '.yml', '.cfg', '.ini', '.js', '.html', '.css', '.svg', ''}
BIN = {'.png', '.jpg', '.gif', '.pdf', '.exe', '.pt', '.onnx', '.zip', '.ico', '.mp4'}
MEMBERS = ['a', 'b', 'c', 'd', 'e']
BASE_FILES = ['README.md', 'DEPLOY.bat', 'docs/CODEBASE_MAP.md', 'docs/BUG_HOTSPOT_CHECKLIST.md', 'packaging/launcher/launch_face_puppeteer.py',
              'src/tha4/mocap/mediapipe_face_pose_converter_00.py', 'src/tha4/poser/poser.py', 'src/tha4/distiller/__init__.py']


def git(*a):
    return subprocess.run(['git', '-C', str(REPO), *a], capture_output=True, check=True).stdout


def scrub(s):
    s = re.sub(r'(?i)\b[a-z]:[\\/][^\s`)\]|"\'<>，。；]*', '<本地路径>', s)   # 盘符路径不进演示
    return re.sub(re.escape(sys.argv[3]), '…', s, flags=re.I) if len(sys.argv)>3 and sys.argv[3] else s


def blob(h, path):
    ext = Path(path).suffix.lower()
    if ext in BIN or ext not in TEXT:
        return None
    try:
        raw = git('show', f'{h}:{path}')
    except subprocess.CalledProcessError:
        return False                     # 这次提交里删掉了
    if b'\0' in raw[:4096]:
        return None
    lines = scrub(raw.decode('utf-8', 'replace')).splitlines()
    more = len(lines) > LINES
    return '\n'.join(lines[:LINES]) + ('\n# …（演示只截取前 %d 行）\n' % LINES if more else '\n')


def pick(files):
    def rank(f):
        e = Path(f).suffix.lower()
        return (e in BIN, e not in ('.py', '.md', '.bat', '.ps1'), len(f))
    return sorted(files, key=rank)[:FILES_PER]


# 真实拓扑：沿 main 的第一父链取最近 N_MAIN 个提交；合并提交的第二父（PR 分支上的提交）一并取出，画成分叉再合回
N_MAIN = 9


def info(h):
    p = git('show', '-s', '--format=%h%x09%p%x09%ad%x09%s', '--date=short', h).decode('utf-8', 'replace').strip().split('\t')
    return p[0], p[1].split(), p[2], p[3]


def changed(h, merge):
    a = ['show', '--name-only', '--format=']
    if merge:
        a += ['-m', '--first-parent']
    return [x for x in git(*a, h).decode('utf-8', 'replace').splitlines() if x]


def pretty(msg):
    m = re.match(r'Merge pull request #(\d+) from [^/]+/(\S+)', msg)
    return f'合并 PR #{m.group(1)}（{m.group(2)}）' if m else msg


main, h = [], git('rev-parse', '--short', 'HEAD').decode().strip()
for _ in range(N_MAIN):
    main.append(h); ps = info(h)[1]
    if not ps:
        break
    h = ps[0]
main.reverse()
base_h = info(main[0])[1][0] if info(main[0])[1] else main[0]
base = {'h': base_h, 'parent': None, 'msg': '（演示起点）示例项目的部分文件', 'author': 'd', 'when': info(base_h)[2], 'files': {}}
for f in BASE_FILES:
    b = blob(base_h, f)
    if b is not False:
        base['files'][f] = b
commits, k = [base], 0


def entry(h, parent, merge=None):
    global k
    hh, ps, when, msg = info(h)
    files = {}
    for f in pick(changed(h, merge is not None)):
        b = blob(h, f)
        if b is not False:
            files[f] = b
    c = {'h': hh, 'parent': parent, 'msg': scrub(pretty(msg)), 'author': MEMBERS[k % len(MEMBERS)], 'when': when, 'files': files}
    if merge:
        c['merge'] = merge
    k += 1
    return c


prev = base_h
for h in main:
    ps = info(h)[1]
    side = None
    if len(ps) > 1:                                  # 合并：先放 PR 分支上的提交（最多 3 个），再放合并点
        chain, x = [], ps[1]
        while x and x != ps[0] and len(chain) < 3:
            chain.append(x); xp = info(x)[1]; x = xp[0] if xp else None
        p = prev
        for x in reversed(chain):
            c = entry(x, p); commits.append(c); p = c['h']
        side = chain[0] if chain else None
    commits.append(entry(h, prev, side)); prev = info(h)[0]
branches = {'main': prev}
(OUT / 'repo-data.js').write_text(
    '// 演示用：示例项目 EasyVtuberStudio 最近几次提交的节选（tools/gen_sample_project.py 生成，勿手改）。\n'
    '// 每次提交只列改动后的少量文件，截断到前几十行；null 表示二进制。正式版由服务器按 PB-33 提供。\n'
    'window.PB_REPO = ' + json.dumps({'branches': branches, 'commits': commits}, ensure_ascii=False, indent=1) + ';\n', encoding='utf-8')

# ---------- 文档 → 手册条目：每个二级标题算一条，编号 XX-n ----------
DOCS = [('CM', '代码地图', 'docs/CODEBASE_MAP.md'), ('BH', 'Bug 热点', 'docs/BUG_HOTSPOT_CHECKLIST.md'),
        ('TQ', '排障问答', 'docs/TROUBLESHOOTING_QA.md'), ('UD', '对话框安全', 'docs/UI_DIALOG_SAFETY.md'),
        ('AL', '附件布局', 'docs/ADDONS_LAYOUT.md'), ('PP', '推送前检查', 'docs/PREP_PUSH.md')]
man = {}
for k, title, path in DOCS:
    text = scrub(git('show', f'HEAD:{path}').decode('utf-8', 'replace'))
    parts = re.split(r'^## +(.+)$', text, flags=re.M)
    ents = []
    for n, j in enumerate(range(1, len(parts), 2), 1):
        body = parts[j + 1].strip()
        body = body[:1200] + ('\n\n…（演示截断）' if len(body) > 1200 else '')
        ents.append({'id': f'{k}-{n}', 'title': re.sub(r'^[\d.]+\s*', '', parts[j].strip())[:40], 'body': body})
    man[k] = {'title': title, 'file': path, 'entries': ents}
(OUT / 'manual-data.js').write_text(
    '// 演示用：示例项目 EasyVtuberStudio 的文档，按二级标题切成条目（tools/gen_sample_project.py 生成，勿手改）。\n'
    'window.PB_MANUALS = ' + json.dumps(man, ensure_ascii=False) + ';\n', encoding='utf-8')
print('commits', len(commits), 'repo-data', (OUT / 'repo-data.js').stat().st_size, 'manuals', {k: len(v['entries']) for k, v in man.items()})
