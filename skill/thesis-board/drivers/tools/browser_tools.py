#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""两个网页工具的无界面调用（本机 Edge，经 playwright）。用法：python browser_tools.py vosviewer|localcitation 网页目录 输入.json 输出.json 截图.png"""
import functools, http.server, io, json, os, re, sys, threading, time, urllib.parse
from playwright.sync_api import sync_playwright
sys.stdout.reconfigure(encoding="utf-8"); tool, web, src, out, png = sys.argv[1:6]; Q = type("Q", (http.server.SimpleHTTPRequestHandler,), dict(log_message=lambda *a: None)); T = os.path.abspath(src)
class H(Q):
    """网页目录原样提供；/board.json 指向输入文件，不改原仓库"""
    def translate_path(self, p): return T if urllib.parse.urlsplit(p).path == "/board.json" else super().translate_path(p)
S = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(H, directory=web)); threading.Thread(target=S.serve_forever, daemon=True).start(); B = f"http://127.0.0.1:{S.server_port}/"
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True); g = b.new_page(viewport=dict(width=1500, height=950)); E = []; g.on("pageerror", lambda e: E.append(str(e)[:200])); g.route("**/tinyurl.com/**", lambda q: q.fulfill(status=200, body=""))  # 短链接服务不外传
    if tool == "vosviewer":
        g.goto(B + "index.html?json=" + urllib.parse.quote(B + "board.json", safe="")); g.wait_for_selector("canvas", timeout=30000); g.wait_for_timeout(9000); g.screenshot(path=png); t = g.inner_text("body"); r = dict(page_errors=E, text=t[:600], canvas=g.locator("canvas").count())
    else:
        ids = json.load(io.open(src, encoding="utf-8")); cf = os.path.splitext(src)[0] + "_cache.json"; K = json.load(io.open(cf, encoding="utf-8")) if os.path.exists(cf) else {}; hit = [0, 0]
        def api(q):
            """OpenAlex 应答存本机，重跑不再耗每日额度"""
            u = re.sub(r"&mailto=[^&]*", "", q.request.url)
            if u in K: hit[0] += 1; return q.fulfill(status=200, headers={"access-control-allow-origin": "*", "content-type": "application/json"}, body=K[u])
            x = q.fetch(url=u); hit[1] += 1
            if x.status == 200: K[u] = x.text()
            q.fulfill(response=x)
        g.route("**/api.openalex.org/**", api); g.goto(B + "index.html?API=OpenAlex&name=board&listOfIds=" + urllib.parse.quote(",".join(ids[:100]))); g.wait_for_function("document.querySelector('#app').__vue__", timeout=30000); g.wait_for_timeout(1500)
        g.evaluate("()=>{const v=document.querySelector('#app').__vue__; v.retrieveCitedArticles=20; v.retrieveCitingArticles=20; v.importList()}"); t0 = time.time()
        while time.time() - t0 < 100:
            g.wait_for_timeout(1000)  # 种子取完即出图，两组建议随后才到，要等到都有值
            if g.evaluate("()=>{const G=document.querySelector('#app').__vue__.graphs[0]; return !!(G && G.citedArticles && G.citingArticles)}"): break
        r = g.evaluate("""()=>{const v=document.querySelector('#app').__vue__, G=v.graphs[0]; if(!G) return {graphs:0}; const f=a=>(a||[]).map(x=>({id:x.id,title:x.title,doi:x.doi,year:x.year})); return {graphs:v.graphs.length, input:f(G.seedArticles).length, cited:f(G.citedArticles), citing:f(G.citingArticles)}}"""); g.wait_for_timeout(3000); g.screenshot(path=png); r["page_errors"] = E; r["api_cached"], r["api_live"] = hit; json.dump(K, io.open(cf, "w", encoding="utf-8"), ensure_ascii=False)
    b.close(); S.shutdown()
json.dump(r, io.open(out, "w", encoding="utf-8"), ensure_ascii=False); print({k: (len(v) if isinstance(v, list) else str(v)[:200]) for k, v in r.items()})
