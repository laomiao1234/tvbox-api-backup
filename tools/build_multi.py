# -*- coding: utf-8 -*-
"""从配置目录生成多仓文件：结构校验 + 站点实活抽样 + spider内核检测 + 地址回落

用法:
  python build_multi.py --cfg-dir cfg --out 多仓合集.json \
      --gitee-base https://gitee.com/u/r/raw/master/tvbox/ \
      --gh-base https://user.github.io/repo/tvbox/
"""
import os, sys, json, glob, argparse, datetime
import concurrent.futures as cf
import requests

TIMEOUT = 10
MAX_CMS, MAX_JS = 6, 4
MIN_SCORE = 3          # 直连站点至少存活数
MIN_SPIDER = 10        # spider 站点数量门槛（配合 jar 可下）

sess = requests.Session()
sess.headers.update({"User-Agent": "okhttp/3.12.0", "Accept": "*/*"})


def classify(api):
    a = api.strip()
    if a.startswith("csp_"):
        return "spider"
    low = a.split("?")[0].lower()
    if low.endswith(".js") or low.endswith(".mjs"):
        return "js"
    return "cms"


def test_cms(api):
    sep = "&" if "?" in api else "?"
    try:
        r = sess.get(api + sep + "ac=list", timeout=TIMEOUT)
        if r.status_code != 200 or len(r.content) < 30:
            return False
        t = r.text.strip()
        return t.startswith("{") or t.startswith("[") or "list" in t[:300]
    except Exception:
        return False


def test_js(api):
    try:
        r = sess.get(api, timeout=TIMEOUT)
        if r.status_code != 200 or len(r.content) < 1500:
            return False
        h = r.text[:2000]
        return any(k in h for k in ("function", "import", "var ", "const "))
    except Exception:
        return False


def test_spider(url):
    if not url or not str(url).startswith("http"):
        return False
    try:
        r = sess.get(url, timeout=15)
        return r.status_code == 200 and len(r.content) > 10000
    except Exception:
        return False


def url_ok(u):
    try:
        r = sess.get(u, timeout=20, stream=True)
        ok = r.status_code == 200
        n = len(r.raw.read(4096)) if ok else 0
        r.close()
        return ok and n > 50
    except Exception:
        return False


def eval_one(path, gitee_base, gh_base):
    name = os.path.basename(path)[:-5]
    try:
        data = json.load(open(path, encoding="utf-8-sig"))
    except Exception:
        return dict(name=name, drop="JSON损坏")
    sites = [s for s in (data.get("sites") or []) if isinstance(s, dict)]
    if not sites:
        return dict(name=name, drop="无站点")
    cms, js, sp = [], [], 0
    for s in sites:
        api = str(s.get("api") or s.get("url") or "")
        if not api:
            continue
        k = classify(api)
        if k == "spider":
            sp += 1
        elif k == "js":
            js.append(api)
        else:
            cms.append(api)

    jobs = [(test_cms, a) for a in cms[:MAX_CMS]] + [(test_js, a) for a in js[:MAX_JS]]
    alive = 0
    if jobs:
        with cf.ThreadPoolExecutor(max_workers=6) as ex:
            for f in cf.as_completed([ex.submit(fn, a) for fn, a in jobs]):
                if f.result():
                    alive += 1
    jar = test_spider(data.get("spider"))

    usable = (jar and sp >= MIN_SPIDER) or alive >= MIN_SCORE
    if not usable:
        return dict(name=name, drop=f"无可播源(直连活{alive}/spider{sp}/jar{'可' if jar else '否'})")

    quoted = requests.utils.quote(name + ".json", safe="")
    g = gitee_base + quoted
    h = gh_base + quoted
    if url_ok(g):
        url = g
    elif url_ok(h):
        url = h
    else:
        return dict(name=name, drop="产物地址均不可访问")
    return dict(name=name, url=url, score=alive, spider=sp if jar else 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--gitee-base", required=True)
    ap.add_argument("--gh-base", default="")
    ap.add_argument("--title", default="影视仓精选多仓")
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(a.cfg_dir, "*.json")))
    print(f"待评估 {len(files)} 个仓")
    results = []
    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(eval_one, p, a.gitee_base, a.gh_base): p for p in files}
        for f in cf.as_completed(futs):
            results.append(f.result())

    ok = [r for r in results if not r.get("drop")]
    dropped = [r for r in results if r.get("drop")]
    ok.sort(key=lambda r: (-(r["score"] + (r["spider"] >= MIN_SPIDER)), -r["score"], -r["spider"]))

    obj = {
        "name": f"{a.title}（{len(ok)}仓·自动检测）",
        "updateTime": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "urls": [{"name": r["name"], "url": r["url"]} for r in ok],
    }
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)

    print(f"\n保留 {len(ok)} 个，剔除 {len(dropped)} 个")
    for r in ok:
        print(f"  保留 {r['name']:<16} 直连活{r['score']:>2} spider{r['spider']:>4}")
    for r in dropped:
        print(f"  剔除 {r['name']:<16} {r['drop']}")
    print(f"\n已写入 {a.out}")


if __name__ == "__main__":
    main()