# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

# 示例项目的模块与文件清单（PB-52-4）：按 git ls-files 和 HF 桶清单生成 board 用的 CODE_MODS 片段
# 用法：python -I gen_modules.py <仓库路径> <hf_bucket_tree.json>   → 写 modules-data.js
#       python -I gen_modules.py --refresh                          → 只按下面的 REFS / PROBE 更新连线数据
import json, subprocess, sys
from pathlib import Path

# PBE-46：演示用的引用数（a 引用 b 的次数, b 引用 a 的次数）和运行时探测（调用次数, 活跃度, 几分钟前）。
# 数值是示意，正式版由快照的 refs（PBS-32）和 pb probe（PBD-31）算出。
REFS = {('launch', 'ui'): (6, 0), ('ui', 'mocap'): (14, 2), ('ui', 'poser'): (21, 3), ('ui', 'tha3'): (9, 0),
        ('train', 'poser'): (17, 1), ('up4', 'poser'): (4, 4), ('pkg', 'launch'): (5, 0), ('pkg', 'tha3'): (3, 0),
        ('art', 'poser'): (2, 0), ('art', 'ui'): (3, 0), ('hf', 'pkg'): (2, 0), ('hf', 'art'): (1, 0), ('docs', 'ui'): (4, 0)}
PROBE = {('ui', 'mocap'): (54000, 880, 0), ('ui', 'poser'): (53800, 870, 0), ('ui', 'tha3'): (1200, 40, 3),
         ('launch', 'ui'): (1, 0.2, 42), ('poser', 'up4'): (9600, 150, 1), ('train', 'poser'): (300, 0, 1500)}


def wan(n):
    return f'{n / 10000:.1f} 万' if n >= 10000 else str(n)


def ago(m):
    return '刚刚' if m < 1 else f'{m} 分钟前' if m < 60 else f'{round(m / 60)} 小时前'


def link_data(out):
    for e in out['edges']:
        ab, ba = REFS.get((e['a'], e['b']), (0, 0))
        if ab + ba:
            e.update(n=ab + ba, ab=ab, ba=ba, src=e['a'] if ab >= ba else e['b'])
    out['probe'] = [dict(a=a, b=b, n=n, ab=n, ba=0, act=act, last=0, src=a, label=f'{wan(n)} 次调用 · {ago(m)}',
                         kind='code', runtime=True) for (a, b), (n, act, m) in PROBE.items()]
    return out


def write(out):
    Path('modules-data.js').write_text('// Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)\n// Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work\n\n// 演示用：示例项目 EasyVtuberStudio 的模块与文件清单（tools/gen_modules.py 生成，勿手改）\n'
                                       'window.PB_MODULES = ' + json.dumps(link_data(out), ensure_ascii=False) + ';\n', encoding='utf-8')


if sys.argv[1:] == ['--refresh']:
    import re
    old = Path('modules-data.js').read_text(encoding='utf-8')
    write(json.loads(re.search(r'window\.PB_MODULES = (\{.*\});', old, re.S).group(1)))
    sys.exit(0)

repo, hf = sys.argv[1], json.load(open(sys.argv[2], encoding='utf-8'))
ls = subprocess.run(['git', '-C', repo, 'ls-files'], capture_output=True, text=True, encoding='utf-8').stdout.splitlines()
UI = 'face-puppeteer-ui-enhancements-ai-code/experiments/puppeteer_load_preview/'
UP = 'face-puppeteer-ui-enhancements-ai-code/talking-head-anime-4-demo/src/'


def take(*pfx, strip=''):
    return [f[len(strip):] for f in ls if f.startswith(pfx)]


root = [f for f in ls if '/' not in f and f not in ('LICENSE', 'README.md')]
mods = [
    dict(id='launch', name='启动入口', kind='code', root='', files=root + take('scripts/', 'bin/'),
         work=[['a', 'DEPLOY.bat', '六档安装菜单加回车默认']]),
    dict(id='ui', name='主 UI（面捕演播）', kind='code', root=UI, files=take(UI, strip=UI),
         work=[['d', 'character_model_mediapipe_puppeteer_load_preview.py', '图层拖动合并重绘'],
               ['b', 'image_sources/tha3_source.py', 'pose 格式对接'], ['i', 'basic_layers/', '晃动遮罩']]),
    dict(id='mocap', name='面捕转换', kind='code', root='src/tha4/mocap/', files=take('src/tha4/mocap/', strip='src/tha4/mocap/'),
         work=[['b', 'mediapipe_face_pose_converter_00.py', '眨眼阈值随光照自适应']]),
    dict(id='poser', name='THA4 推理', kind='code', root='src/tha4/', files=take('src/tha4/poser/', 'src/tha4/charmodel/', 'src/tha4/nn/', strip='src/tha4/'),
         work=[['c', 'poser/', 'TensorRT 引擎缓存'], ['d', 'nn/', '半精度推理']]),
    dict(id='train', name='训练与蒸馏', kind='code', root='src/tha4/',
         files=take('src/tha4/distiller/', 'src/tha4/app/', 'src/tha4/shion/', 'src/tha4/pytasuku/', 'src/tha4/dataset/', 'src/tha4/sampleoutput/', strip='src/tha4/'),
         work=[]),
    dict(id='up4', name='THA4 上游包', kind='code', root=UP, files=take(UP, strip=UP), work=[]),
    dict(id='tha3', name='THA3 黑盒', kind='code', root='deps/', files=take('deps/', strip='deps/'), work=[]),
    dict(id='pkg', name='打包与部署', kind='code', root='', files=take('packaging/', 'tools/'), work=[['a', 'packaging/', 'CORE 瘦包清单']]),
    dict(id='art', name='示例角色与立绘', kind='art', root='', files=take('data/', 'assets/', 'addons/', 'workspace/'),
         work=[['e', 'data/', '白腾 Student 立绘修边']]),
    dict(id='docs', name='文档', kind='doc', root='docs/', files=take('docs/', strip='docs/'), work=[['j', 'TROUBLESHOOTING_QA.md', '补摄像头排障']]),
    dict(id='hf', name='HF 桶（后备方舟）', kind='store', root='hf://buckets/…/EasyVtuberStudio/',
         files=[x['path'] for x in hf if x.get('type') == 'file'], work=[],
         sizes={x['path']: x.get('size', 0) for x in hf if x.get('type') == 'file'}),
]
edges = [
    ('launch', 'ui', '启动主程序', 'code', ['a', 'd']), ('ui', 'mocap', '面部关键点 → pose', 'code', ['d', 'b']),
    ('ui', 'poser', 'pose 向量 → 帧', 'code', ['d', 'c']), ('ui', 'tha3', 'THA3 ONNX 图源', 'code', None),
    ('train', 'poser', 'Student 权重', 'code', None), ('up4', 'poser', '同构源码', 'code', None),
    ('pkg', 'launch', 'PyInstaller 启动器', 'code', None), ('pkg', 'tha3', '按档安装依赖', 'code', None),
    ('art', 'poser', '角色模型', 'art', None), ('art', 'ui', '立绘、配件', 'art', None),
    ('hf', 'pkg', 'DEPLOY 后备下载', 'art', None), ('hf', 'art', '种子素材', 'art', None),
    ('docs', 'ui', '排障说明', 'doc', None),
]
# PB-52-14：冒烟测试。脚本取自仓库里真实的 smoke_/verify_/probe_/*_test 文件；结果是演示用的，正式版由轻量客户端上报（smoke_report）
import re
SMOKE = re.compile(r'(^|/)(smoke_[^/]*\.py|verify_[^/]*\.(py|ps1)|probe_[^/]*\.py|[^/]*_test\.py|check_[^/]*\.py)$')
DEMO = {  # 模块 → (状态, 跑过的人, 失败的脚本序号)
    'ui': ('built', 'd', None), 'tha3': ('built', 'c', None), 'pkg': ('failed', 'a', 0), 'poser': ('testing', 'c', None),
    'launch': ('built', 'a', None),
}
for m in mods:
    sc = [f for f in m['files'] if SMOKE.search(f) and m['kind'] == 'code'][:24]
    st, who, bad = DEMO.get(m['id'], ('none', None, None))
    if not sc and m['id'] == 'launch':
        sc = ['scripts/' + f.split('/')[-1] for f in m['files'] if f.startswith('scripts/') and f.endswith(('.ps1', '.py'))][:2]
    if not sc:
        st = 'none'
    runs = [{'script': f, 'result': 'fail' if bad is not None and k == bad else ('run' if st == 'testing' and k == len(sc) - 1 else 'pass'),
             'who': who, 'when': '今天 %02d:%02d' % (9 + k // 6, (k * 7) % 60),
             'cmd': ('powershell -File ' if f.endswith('.ps1') else 'python ') + (m['root'] + f)} for k, f in enumerate(sc)]
    m['smoke'] = {'state': st, 'runs': runs if st != 'none' else []}
out = {'mods': mods, 'edges': [dict(a=a, b=b, label=l, kind=k, **({'hot': h} if h else {})) for a, b, l, k, h in edges]}
write(out)
print({m['id']: (len(m['files']), m['smoke']['state'], len(m['smoke']['runs'])) for m in mods})
