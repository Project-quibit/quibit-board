#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
用本机 Edge 或 Chrome 无头模式打开白板：检查脚本报错与坏文字，截图，导出全景矢量图。截图要亲眼看一遍。
用法：python render_check.py <课题目录> <截图目录>    矢量图写到 <课题目录>/全景命题图.svg
"""
import html, io, os, re, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
sys.stdout.reconfigure(encoding="utf-8"); R, D = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]); os.makedirs(D, exist_ok=True)
E = next((p for p in [os.environ.get("BROWSER_EXE"), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", *map(shutil.which, ("google-chrome", "chromium", "microsoft-edge"))] if p and os.path.exists(p)), None)
assert E, "没有找到 Edge 或 Chrome，可用环境变量 BROWSER_EXE 指定"
h = io.open(os.path.join(R, "研究白板.html"), encoding="utf-8").read(); i = h.rindex("</script>"); DUMP = lambda js: js + ';document.documentElement.innerHTML="<body><textarea id=o></textarea></body>";document.getElementById("o").textContent=S_;'
J = {"总览": "", "中景": "z=fit*2.2;view();", "近景": "moveTo(K.filter(k=>k.at(-1)==='H')[0]);", "国家": "$('country').click();", "距离": "farPanel();", "立体": "$('swap').click();", "立体选中": "$('swap').click();moveTo(K.filter(k=>k.at(-1)==='S')[0]);", "矢量": DUMP("let S_=exportSVG()"),
     "自检": DUMP("""let S_=[],T_=(n,f)=>{try{let r=f();S_.push(r===true||r===undefined?'通过 '+n:'失败 '+n+'：'+r)}catch(e){S_.push('失败 '+n+'：'+e.message)}},bad_=()=>{let b=[...map.querySelectorAll('text')].filter(t=>/undefined|NaN|null/.test(t.textContent)).length;return b?b+' 处坏文字':true};
T_('总览',bad_);T_('近看',()=>{moveTo(K.filter(k=>k.at(-1)==='H')[0]);return map.querySelectorAll('[data-k]').length===K.length?bad_():'卡片数不符'});T_('逐卡详情',()=>{for(let k of K){show(k);if(/undefined|NaN/.test(D.innerText))return k}});
T_('各类面板',()=>{clear();farPanel();if(PJ.length)candidates();for(let i=1;i<6;i++)gapPanel(i);unkPanel(1);unkPanel(2);for(let c of db.countries)ctryPanel(c[0]);if(/undefined|NaN/.test(D.innerText))return'有坏文字'});
T_('搜索',()=>{$('q').value=N[K[0]].text.slice(0,4);$('q').oninput({target:$('q')});return document.querySelectorAll('[data-link]').length>0||'没有结果'});T_('各按钮',()=>{clear();for(let b of ['support','country','gap','unk','radiate','regions']){$(b).click();$(b).click()}home();return bad_()});
let ft_=CanvasRenderingContext2D.prototype.fillText,cb_=[],cn_=0;CanvasRenderingContext2D.prototype.fillText=function(t,x,y){cn_++;if(/undefined|NaN|null/.test(t)||!isFinite(x+y))cb_.push(t);return ft_.call(this,t,x,y)};
let ok3_=n=>{let r=cb_.length?'坏文字 '+cb_.slice(0,3).join('、'):cn_?true:'没有画出文字';cb_=[];cn_=0;return r};
T_('立体命题图',()=>{$('swap').click();for(let k of K)moveTo(k);clear();$('cross3').click();$('shape3').click();for(let g of ids)focusGroup(g);clear();let r=ok3_();$('swap').click();return r});
if(TK.length){T_('文献树',()=>{$('tree').click();let r=bad_();treePick(TK[0],true);treeReset();for(let i=0;i<6;i++)treeKind(i);$('types').click();$('types').click();treeReset();$('tree').click();return r});
T_('按年份排',()=>{$('tree').click();$('years').click();treeIntro();for(let c of CATS){treeTopic(c);treeTopic(c)}for(let v of [.05,.2,.5]){z=v;level=-1;treeView()}let P=TK.map(i=>CP[i]),n=0;for(let i=0;i<P.length;i++)for(let j=i+1;j<P.length;j++)if(Math.abs(P[i][0]-P[j][0])<GEO.w&&Math.abs(P[i][1]-P[j][1])<GEO.h)n++;let r=n?n+' 对卡片重叠':bad_();for(let p of Object.keys(PAP)){treePaper(p,'');if(PAP[p].ids.length&&YK!=='p'+p)return'核心环没有换成稿件引文'}treeReset();$('years').click();$('tree').click();return r});
T_('前后几跳',()=>{$('tree').click();for(let i of TK.slice(0,30))for(let d of ['b','a','f']){hopOpen(i,4,d);let a=[...HP.B,...HP.F].flat();if(new Set(a).size!==a.length||a.includes(i))return'同一篇出现两次 '+i;if(/undefined|NaN/.test(hopBox.innerHTML))return'有坏文字 '+i}let s=hopBox.querySelector('[data-hs]');if(s)hopPick(s.dataset.hs);treeReset();let r=!HP&&hopBox.hidden||'没有关掉';$('tree').click();return r});
T_('立体文献树',()=>{$('tree').click();$('swap').click();for(let i of TK.slice(0,40))treePick(i);treeReset();for(let i of SEEDS)treeSource(i);treeReset();let r=ok3_();$('swap').click();$('tree').click();return r})}
let pb_=[...document.querySelectorAll('#papers button')];if(pb_.length)T_('稿件按钮',()=>{for(let b of pb_){b.click();if(!sel)return'没有跳到命题'}clear();if(!TK.length)return true;$('tree').click();for(let b of pb_){b.click();if(!treeOn||tpaper!==b.dataset.paper)return'文献树里没有原地高亮';b.click();if(tpaper)return'再点没有取消'}$('tree').click();return bad_()});S_=S_.join('\\n')""")}
if '"pos":{}' not in h: J.update({"文献树": "$('tree').click();", "按年份文献树": "$('tree').click();$('years').click();close();treeHome();", "前后几跳": "$('tree').click();hopOpen(TK.slice().sort((a,b)=>(CK[b]||[]).length*(1+(CUP[b]||[]).length)-(CK[a]||[]).length*(1+(CUP[a]||[]).length))[0]);", "立体文献树": "$('tree').click();$('swap').click();"})
def go(k):
    f = os.path.join(D, k + ".html"); io.open(f, "w", encoding="utf-8").write(h[:i] + "\n" + J[k] + "\n" + h[i:]); u = "file:///" + f.replace("\\", "/"); a = [E, "--headless=new", "--disable-gpu", "--user-data-dir=" + os.path.join(D, "_" + k), "--window-size=2200,1300", "--virtual-time-budget=5000"]; r = ""
    if k in ("矢量", "自检"): t = subprocess.run(a + ["--dump-dom", u], capture_output=True, timeout=100).stdout.decode("utf-8", "replace"); m = re.search(r"<textarea[^>]*>(.*?)</textarea>", t, re.S); r = html.unescape(m.group(1)) if m else "失败：脚本没有跑完"
    else: subprocess.run(a + ["--screenshot=" + os.path.join(D, k + ".png"), u], capture_output=True, timeout=100)
    os.remove(f); shutil.rmtree(os.path.join(D, "_" + k), ignore_errors=True); return k, r
with ThreadPoolExecutor(4) as ex: o = dict(ex.map(go, J))
print(o["自检"]); s = o["矢量"]; ok = s.startswith("<svg") and "undefined" not in s
if ok: io.open(os.path.join(R, "全景命题图.svg"), "w", encoding="utf-8", newline="\n").write(s)
print("矢量图", "已写，卡片 " + str(s.count("data-k=")) if ok else "失败：" + s[:200]); print("截图在", D); sys.exit(0 if ok and "失败" not in o["自检"] else 1)
