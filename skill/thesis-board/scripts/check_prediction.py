"""预测模型稿件必查项：看正文有没有，并与旧稿比较丢了什么。只按词查，不判断内容对错。
python check_prediction.py 正文.docx [--old 旧稿.docx] [--supp 补充材料.docx]
有必查项缺失或丢失时退出码为 1。"""
import argparse, re, sys, zipfile
from xml.etree import ElementTree as E
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
CAP = r'^\s*(附?[图表]|Fig|Tab|Table|Figure)\s*\.?\s*[A-Z]?\d'
ITEMS = [  # 名称, 词, 查找范围
    ('数据来源的选择理由', r'(选择|选用|采用).{0,15}(数据来源|数据库|队列).{0,30}(条件|理由|因为|依据|考虑)|(数据来源|数据库).{0,10}(选择依据|选择理由|选择条件)', 'all'),
    ('未采用其他数据来源的原因', r'(其余|其他|另有).{0,30}未(采用|使用|纳入).{0,12}(原因|因)|未采用其他.{0,12}(原因|理由)|候选(数据|队列)', 'all'),
    ('数据来源限制的边界', r'(数据来源|数据库|队列).{0,12}(只有|仅有|仅).{0,8}(一|两|单|个)|受可及性限制', 'all'),
    ('样本量说明', r'样本量.{0,40}(估算|取决于|计算|依据)|(估算|计算).{0,6}样本量|[Ss]ample size', 'all'),
    ('缺失值处理', r'缺失.{0,40}(填补|剔除|单独|记为|插补)|(填补|插补).{0,12}缺[失测]|缺测.{0,20}填补|[Ii]mput', 'all'),
    ('基线特征（表题）', r'基线特征|一般资料|基本特征|[Bb]aseline', 'cap'),
    ('区分度', r'曲线下面积|区分度|\bAUC\b|C统计量', 'all'),
    ('校准曲线（图题）', r'校准|[Cc]alibration', 'cap'),
    ('校准截距', r'校准截距|截距.{0,12}斜率|calibration intercept', 'all'),
    ('校准斜率', r'校准斜率|斜率.{0,4}(为|是|[（(]|\d)|calibration slope', 'all'),
    ('净获益或决策曲线（图表题）', r'净获益|净收益|决策曲线|[Nn]et benefit|[Dd]ecision curve', 'cap'),
    ('净获益或决策曲线（正文）', r'净获益|净收益|决策曲线|[Nn]et benefit|[Dd]ecision curve', 'all'),
    ('完整与删减模型比较', r'删减模型|完整模型|加入.{0,12}(增益|未见提高|区分度)|[Rr]educed model', 'all'),
    ('内部验证方法', r'交叉验证|自助法|[Bb]ootstrap|内部验证', 'all'),
    ('内部验证可能偏乐观', r'偏乐观|高估.{0,8}表现|optimis', 'all'),
    ('外部验证的边界', r'(缺乏|缺少|尚无|未作|没有|仍需|需).{0,12}(外部|独立).{0,8}验证|外部队列', 'all'),
]
def paras(path):
    """已接受修订后的段落：跳过删除内容。"""
    root = E.fromstring(zipfile.ZipFile(path).read('word/document.xml')); out = []
    for p in root.iter(W + 'p'):
        t = ''.join(x.text or '' for x in p.iter(W + 't')).strip()
        if t: out.append(t)
    return out
def find(ps, pat, where):
    for t in ps:
        if where == 'cap' and not (re.match(CAP, t) and len(t) < 200): continue
        m = re.search(pat, t)
        if m: return t[max(0, m.start() - 18):m.end() + 22]
def main():
    a = argparse.ArgumentParser(); a.add_argument('docx'); a.add_argument('--old'); a.add_argument('--supp'); a = a.parse_args()
    new, old, sup = paras(a.docx), a.old and paras(a.old), a.supp and paras(a.supp); bad = 0
    for name, pat, where in ITEMS:
        n = find(new, pat, where); o = old and find(old, pat, where); s = sup and find(sup, pat, where)
        if n: print(f'有　　{name}：…{n}…'); continue
        bad += 1; print(('丢失' if o else '缺少') + f'　{name}' + (f'；旧稿：…{o}…' if o else '') + ('；补充材料中有' if s else ''))
    print(f'\n缺少或丢失 {bad} 项。另须人工核对：图表属于正文主模型，且每个队列、每个比较都有。')
    return 1 if bad else 0
if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8'); sys.exit(main())
