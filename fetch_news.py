#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每日抓取香港新闻，生成 data/YYYY-MM-DD.json
分类：livelihood（民生）/ major（大事），各最多 20 条
"""

import os, re, json, glob
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

import feedparser
import requests
from bs4 import BeautifulSoup

HKT = timezone(timedelta(hours=8))
TODAY = datetime.now(HKT).strftime("%Y-%m-%d")
DATA_DIR = "data"
KEEP_DAYS = 30

UA = {"User-Agent": "Mozilla/5.0 (compatible; HKNewsDigest/1.0; personal use)"}

# ---------- 源配置 ----------
# type: rss / list
FEEDS = [
    # 民生向
    {"name":"on.cc 本地","url":"https://news.on.cc/ncnews/rss/loc_news.xml","type":"rss","bucket":"livelihood"},
    {"name":"明报 港闻","url":"https://news.mingpao.com/rss/pns/s00002.xml","type":"rss","bucket":"livelihood"},
    {"name":"香港01 港闻","url":"https://www.hk01.com/rss/channel/1","type":"rss","bucket":"livelihood"},
    {"name":"头条日报","url":"https://www.stheadline.com/rss/local","type":"rss","bucket":"livelihood"},
    # 大事向
    {"name":"明报 要闻","url":"https://news.mingpao.com/rss/pns/s00001.xml","type":"rss","bucket":"major"},
    {"name":"信报","url":"https://www.hkej.com/rss/hongkong","type":"rss","bucket":"major"},
    {"name":"政府新闻网","url":"https://www.news.gov.hk/tc/common/html/rss/index.rss","type":"rss","bucket":"major"},
    {"name":"新华港澳","url":"http://www.news.cn/gangao/news_hk.xml","type":"rss","bucket":"major"},
]

# 关键词加权（命中则加分，用于排序）
KEYWORDS_LIVELIHOOD = ["巴士","小巴","地铁","港铁","加价","医院","急症","轮候","屋苑",
    "管理费","物价","超市","学校","派位","天文台","暴雨","台风","食安","回收",
    "劳工","街市","泊车","电费","水费","租金","公屋","津贴","长者","儿童"]
KEYWORDS_MAJOR = ["政府","立法会","政策","楼市","利率","金管局","证监会","通关",
    "大湾区","基建","选举","事故","国际","财政司","行政长官","施政报告","预算案"]

# ---------- 工具 ----------
def clean_html(s):
    if not s: return ""
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"&nbsp;|&amp;|&lt;|&gt;|&quot;", " ", s)
    return re.sub(r"\s+", " ", s).strip()

def truncate(s, n=110):
    s = clean_html(s)
    if len(s) <= n: return s
    cut = s[:n]
    # 尽量在标点处断
    for p in ["。","！","？","；","，"]:
        idx = cut.rfind(p)
        if idx > n*0.6:
            return cut[:idx+1]
    return cut + "…"

def guess_tag(title):
    tags = {
        "交通":["巴士","小巴","港铁","地铁","渡轮","电车","交通","塞车","路线"],
        "医疗":["医院","急症","医生","护士","疫苗","流感","医管局","诊所"],
        "教育":["学校","大学","学生","派位","文凭试","教师","幼稚园"],
        "房屋":["公屋","居屋","楼价","租金","屋苑","地产","置业","劏房"],
        "天气":["天文台","台风","暴雨","酷热","寒潮","警告信号"],
        "财经":["股市","恒指","利率","银行","金管局","经济","通胀","GDP"],
        "政策":["政府","立法会","施政","政策","预算","财政"],
        "民生":["物价","超市","街市","水电","津贴","福利","长者"],
    }
    for tag, kws in tags.items():
        if any(k in title for k in kws): return tag
    return "综合"

def score(title, summary, bucket):
    kws = KEYWORDS_LIVELIHOOD if bucket == "livelihood" else KEYWORDS_MAJOR
    text = title + " " + summary
    return sum(1 for k in kws if k in text)

def parse_time(entry):
    for key in ("published_parsed","updated_parsed"):
        tp = entry.get(key)
        if tp:
            try:
                return datetime(*tp[:6], tzinfo=timezone.utc).astimezone(HKT)
            except Exception:
                pass
    for key in ("published","updated"):
        raw = entry.get(key)
        if raw:
            try:
                return parsedate_to_datetime(raw).astimezone(HKT)
            except Exception:
                pass
    return None

# ---------- 抓取 ----------
def fetch_feed(cfg):
    items = []
    try:
        resp = requests.get(cfg["url"], headers=UA, timeout=15)
        resp.raise_for_status()
        d = feedparser.parse(resp.content)
        for e in d.entries[:30]:
            dt = parse_time(e)
            # 只保留今天（或无法判断时间的）
            if dt and dt.strftime("%Y-%m-%d") != TODAY:
                continue
            title = clean_html(e.get("title",""))
            if not title: continue
            desc = e.get("summary") or e.get("description") or ""
            summary = truncate(desc, 115)
            items.append({
                "title": title,
                "summary": summary,
                "link": e.get("link",""),
                "source": cfg["name"],
                "bucket": cfg["bucket"],
                "_score": score(title, summary, cfg["bucket"]),
            })
    except Exception as ex:
        print(f"[跳过] {cfg['name']}: {ex}")
    return items

# ---------- 去重 ----------
def dedupe(items):
    seen, out = set(), []
    for it in items:
        key = re.sub(r"[^\w\u4e00-\u9fff]", "", it["title"])[:14]
        if key in seen: continue
        seen.add(key)
        out.append(it)
    return out

# ---------- 主流程 ----------
def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    all_items = []
    for cfg in FEEDS:
        got = fetch_feed(cfg)
        print(f"{cfg['name']}: {len(got)} 条")
        all_items.extend(got)

    all_items = dedupe(all_items)

    lv = sorted([x for x in all_items if x["bucket"]=="livelihood"],
                key=lambda x: -x["_score"])[:20]
    mj = sorted([x for x in all_items if x["bucket"]=="major"],
                key=lambda x: -x["_score"])[:20]

    def finalize(lst):
        out = []
        for x in lst:
            why = "与你日常生活直接相关，值得留意具体安排。" if x["bucket"]=="livelihood" \
                  else "属城市与政策层面变化，可能影响后续走向。"
            out.append({
                "title": x["title"],
                "summary": x["summary"] or "（原文未提供摘要，请点开原文查看）",
                "why": why,
                "tag": guess_tag(x["title"]),
                "source": x["source"],
                "link": x["link"],
            })
        return out

    payload = {
        "date": TODAY,
        "generated_at": datetime.now(HKT).isoformat(),
        "livelihood": finalize(lv),
        "major": finalize(mj),
    }

    path = os.path.join(DATA_DIR, f"{TODAY}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"✅ 写入 {path}：民生 {len(lv)} 条，大事 {len(mj)} 条")

    # 清理 30 天前
    files = sorted(glob.glob(os.path.join(DATA_DIR, "*.json")))
    for fp in files[:-KEEP_DAYS] if len(files) > KEEP_DAYS else []:
        os.remove(fp)
        print(f"🗑 删除过期 {fp}")

if __name__ == "__main__":
    main()