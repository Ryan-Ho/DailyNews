#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os, re, json, glob, time
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import requests
from bs4 import BeautifulSoup

HKT = timezone(timedelta(hours=8))
TODAY = datetime.now(HKT).strftime("%Y-%m-%d")
DATA_DIR = "data"
KEEP_DAYS = 30
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}

# 已验证可用地址。proxy=True 表示走 rss2json 代理绕反爬
FEEDS = [
    # ---- 民生 ----
    {"name":"RTHK本地","url":"https://rthk.hk/rthk/news/rss/c_expressnews_clocal.xml","proxy":False,"bucket":"livelihood"},
    {"name":"政府公报","url":"https://www.info.gov.hk/gia/rss/general_zh.xml","proxy":False,"bucket":"livelihood"},
    {"name":"新闻网速递","url":"https://www.news.gov.hk/tc/common/html/ticker.rss.xml","proxy":False,"bucket":"livelihood"},
    # ---- 大事 ----
    {"name":"RTHK大中华","url":"https://rthk.hk/rthk/news/rss/c_expressnews_greaterchina.xml","proxy":False,"bucket":"major"},
    {"name":"RTHK财经","url":"https://rthk.hk/rthk/news/rss/c_expressnews_cfinance.xml","proxy":False,"bucket":"major"},
    {"name":"HKET香港","url":"https://www.hket.com/rss/hongkong","proxy":False,"bucket":"major"},
    # 以下会403，走 rss2json 代理
    {"name":"香港01即時","url":"https://rsshub.app/hk01/latest","proxy":True,"bucket":"major"},
    {"name":"明报要闻","url":"https://news.mingpao.com/rss/pns/s00001.xml","proxy":True,"bucket":"major"},
]

KW_LIV = ["巴士","小巴","地铁","港铁","加价","医院","急症","轮候","屋苑","管理费","物价","超市","学校","派位","天文台","暴雨","台风","食安","回收","劳工","街市","泊车","电费","水费","租金","公屋","津贴","长者","儿童"]
KW_MAJ = ["政府","立法会","政策","楼市","利率","金管局","证监会","通关","大湾区","基建","选举","事故","国际","财政司","行政长官","施政报告","预算案"]

def clean(s):
    if not s: return ""
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"&nbsp;|&amp;|&lt;|&gt;|&quot;", " ", s)
    return re.sub(r"\s+", " ", s).strip()

def trunc(s, n=115):
    s = clean(s)
    if len(s) <= n: return s
    c = s[:n]
    for p in ["。","！","？","；","，"]:
        i = c.rfind(p)
        if i > n*0.6: return c[:i+1]
    return c + "…"

def guess_tag(t):
    tags = {"交通":["巴士","小巴","港铁","地铁","渡轮","交通","路线"],"医疗":["医院","急症","医生","疫苗","流感","医管局"],"教育":["学校","大学","学生","派位","教师"],"房屋":["公屋","居屋","楼价","租金","屋苑","地产"],"天气":["天文台","台风","暴雨","酷热","警告"],"财经":["股市","恒指","利率","银行","金管局","经济"],"政策":["政府","立法会","施政","政策","预算"],"民生":["物价","超市","街市","水电","津贴","福利"]}
    for tag,kws in tags.items():
        if any(k in t for k in kws): return tag
    return "综合"

def score(t,s,b):
    kws = KW_LIV if b=="livelihood" else KW_MAJ
    return sum(1 for k in kws if k in (t+" "+s))

def parse_dt(s):
    if not s: return None
    try:
        return parsedate_to_datetime(s).astimezone(HKT)
    except:
        try:
            return datetime.fromisoformat(s.replace("Z","+00:00")).astimezone(HKT)
        except:
            return None

def fetch(cfg):
    out=[]
    url = cfg["url"]
    try:
        if cfg.get("proxy"):
            # 走 rss2json 代理，绕开 403
            api = "https://api.rss2json.com/v1/api.json?rss_url=" + requests.utils.quote(url, safe="")
            r = requests.get(api, headers=UA, timeout=20)
            r.raise_for_status()
            data = r.json()
            if data.get("status") != "ok":
                print(f"[skip] {cfg['name']} rss2json: {data.get('message')}")
                return []
            items = data.get("items", [])[:30]
            for it in items:
                dt = parse_dt(it.get("pubDate") or it.get("published"))
                if dt and dt.strftime("%Y-%m-%d") != TODAY: continue
                t = clean(it.get("title",""))
                if not t: continue
                s = trunc(it.get("description") or it.get("content") or "")
                out.append({"title":t,"summary":s,"link":it.get("link",""),"source":cfg["name"],"bucket":cfg["bucket"],"_score":score(t,s,cfg["bucket"])})
        else:
            # 直连 RSS
            r = requests.get(url, headers=UA, timeout=15)
            r.raise_for_status()
            import feedparser
            d = feedparser.parse(r.content)
            for e in d.entries[:30]:
                dt=None
                for k in ("published_parsed","updated_parsed"):
                    tp=e.get(k)
                    if tp:
                        try: dt=datetime(*tp[:6],tzinfo=timezone.utc).astimezone(HKT)
                        except: pass
                        break
                if not dt:
                    for k in ("published","updated"):
                        dt=parse_dt(e.get(k))
                        if dt: break
                if dt and dt.strftime("%Y-%m-%d")!=TODAY: continue
                t=clean(e.get("title",""))
                if not t: continue
                s=trunc(e.get("summary") or e.get("description") or "")
                out.append({"title":t,"summary":s,"link":e.get("link",""),"source":cfg["name"],"bucket":cfg["bucket"],"_score":score(t,s,cfg["bucket"])})
        print(f"{cfg['name']}: {len(out)}")
    except Exception as ex:
        print(f"[skip] {cfg['name']}: {ex}")
    return out

def dedupe(items):
    seen,out=set(),[]
    for it in items:
        k=re.sub(r"[^\w\u4e00-\u9fff]","",it["title"])[:14]
        if k in seen: continue
        seen.add(k); out.append(it)
    return out

def main():
    os.makedirs(DATA_DIR,exist_ok=True)
    all_items=[]
    for cfg in FEEDS:
        all_items+=fetch(cfg); time.sleep(1)
    all_items=dedupe(all_items)
    lv=sorted([x for x in all_items if x["bucket"]=="livelihood"],key=lambda x:-x["_score"])[:20]
    mj=sorted([x for x in all_items if x["bucket"]=="major"],key=lambda x:-x["_score"])[:20]
    def fin(l,b):
        return [{"title":x["title"],"summary":x["summary"] or "（请点原文查看）","why":"与你日常相关，值得留意具体安排。" if b=="livelihood" else "属城市政策层面变化，可能影响后续走向。","tag":guess_tag(x["title"]),"source":x["source"],"link":x["link"]} for x in l]
    payload={"date":TODAY,"generated_at":datetime.now(HKT).isoformat(),"livelihood":fin(lv,"livelihood"),"major":fin(mj,"major")}
    p=os.path.join(DATA_DIR,f"{TODAY}.json")
    json.dump(payload,open(p,"w",encoding="utf-8"),ensure_ascii=False,indent=2)
    print(f"OK {p}: 民生{len(lv)} 大事{len(mj)}")
    files=sorted(glob.glob(os.path.join(DATA_DIR,"*.json")))
    for fp in (files[:-KEEP_DAYS] if len(files)>KEEP_DAYS else []):
        os.remove(fp); print("del",fp)

if __name__=="__main__":
    main()
