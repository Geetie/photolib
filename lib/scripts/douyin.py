#!/usr/bin/env python3
"""抖音专用通道：用 tabbit 浏览器（已登录）拿直链，再用普通 HTTP 下载。

    python douyin.py info <id|链接>     # 标题/作者/图文还是视频/直链
    python douyin.py fetch <id|链接> <视频输出路径>
    python douyin.py list <sec_uid|主页链接>   # 主页已渲染的作品 id（新→旧）
    python douyin.py favorites [self]          # 我自己收藏的视频 id（新→旧）

抖音的 detail 接口要页面内同源 fetch + 签名，yt-dlp 直连会被 403；
拿到的 CDN 直链却只要带 referer 就能 curl。
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

CLI = os.path.expanduser("~/.local/bin/tabbit-cli")
TASK = "photoshot-douyin"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
API = ("https://www.douyin.com/aweme/v1/web/aweme/detail/?"
       "device_platform=webapp&aid=6383&channel=channel_pc_web&aweme_id={id}"
       "&pc_client_type=1&version_code=190500&version_name=19.5.0&cookie_enabled=true"
       "&platform=PC&downlink=10&pc_libra_divert=Mac&update_version_code=170400"
       "&support_h265=1&support_dash=1&cpu_core_num=8&version_type=normal&os_name=mac"
       "&os_version=10.15.7&browser_language=zh-CN&browser_platform=MacIntel"
       "&browser_name=Chrome&browser_version=131.0.0.0&browser_online=true"
       "&engine_name=Blink&engine_version=131.0.0.0&screen_width=1280"
       "&screen_height=800&device_type=mac")

PROGRAM = """
const id = %(id)s;
const api = %(api)s;
// 直接开 /video/：/note/ 遇到视频会被抖音重定向到 /video/，来回跳会把读取打断
const type = %(kind)s;
await page.goto("https://www.douyin.com/" + type + "/" + id, {waitUntil: "domcontentloaded"});
await page.waitForTimeout(1500);
// 抖音加载完还会自己再跳一次（详情/登录回跳），跳走时 evaluate 会被打断——等地址稳住再取
const stable = async () => {
  let last = page.url(), same = 0;
  for (let i = 0; i < 24 && same < 3; i++) {
    await page.waitForTimeout(250);
    const u = page.url();
    same = u === last ? same + 1 : 0;
    last = u;
  }
  await page.waitForTimeout(400);
};
await stable();
const d = await page.evaluate(async (arg) => {
  const u = arg.api, vid = arg.id;
  const r = await fetch(u, {credentials: "include", headers: {referer: "https://www.douyin.com/"}});
  const t = await r.text();
  let j; try { j = JSON.parse(t); } catch (e) { return {status: r.status, err: t.slice(0, 120)}; }
  const a = j.aweme_detail;
  if (!a) return {status: r.status, err: "no aweme_detail: " + Object.keys(j).join(",")};
  const vd = a.video || {};
  const pick = (vd.bit_rate || []).map(b => ({w: b.play_addr.width, h: b.play_addr.height,
      br: b.bit_rate, u: b.play_addr.url_list[0]}))
    .filter(x => x.w <= 1920).sort((x, y) => y.w - x.w || y.br - x.br)[0];
  return {
    id: vid, desc: a.desc, author: a.author && a.author.nickname,
    // 用 url_list（预览图）：无水印；download_url_list 走 tplv-dy-water-v2 带「抖音@」水印
    imgs: (a.images || []).map(im => im.url_list && im.url_list[0]).filter(Boolean),
    video: pick ? {url: pick.u, w: pick.w, h: pick.h, dur: (vd.duration || 0) / 1000} : null,
  };
}, {api, id});
if (d.video && d.video.url) {
  // CDN 直链需要 referer；构造一个带 referer 的 fetch 拿一次状态码，顺便刷新签名时间
  const ok = await page.evaluate(async (url) => {
    try { const x = await fetch(url, {credentials: "include"}); return x.status; } catch (e) { return -1; }
  }, d.video.url);
  d.video.probe = ok;
}
return d;
"""


def _scroll_program(open_tab, maxscroll):
    """主页/收藏页通用的读取程序：等列表真出现 → 边滚边收 → 滚到底或到上限。

    抖音页面首屏经常要好几秒才渲染（偶发「可见 0 条」），所以不能固定等 4 秒就抓。
    只认列表容器里的卡片：右侧「推荐」、页脚推荐链接（带 source=Baiduspider 之类）都不算。
    """
    return ("""
""" + open_tab + """
const grab = () => page.evaluate(() => {
  const box = document.querySelector("[data-e2e='user-post-list']");
  const ids = [];
  if (box) {
    for (const a of box.querySelectorAll("a[href*='/video/'], a[href*='/note/']")) {
      const m = (a.getAttribute("href") || "").match(/(?:video|note)\/(\d{15,})/);
      if (m && location.href.includes("favorite_collection") && !ids.includes(m[1])) ids.push(m[1]);
    }
  }
  const nick = (document.title || "").replace("的抖音 - 抖音", "");
  const tab = document.body.innerText.match(/收藏\s*(\d+)/);  // 「收藏 123」标签上的总数
  return {ids, nick, hasBox: !!box, total: tab ? +tab[1] : null};
});
let seen = [], hasBox = false, idle = 0;
for (let i = 0; i < 25; i++) {
  await page.waitForTimeout(1000);
  const r = await grab();
  hasBox = hasBox || r.hasBox;
  for (const id of r.ids) if (!seen.includes(id)) seen.push(id);
  if (!r.hasBox) continue;
  if (seen.length > 0) break;
}
for (let i = 0; i < $MAXSCROLL && idle < 3; i++) {
  const before = seen.length;
  await page.mouse.wheel(0, 5000);
  await page.waitForTimeout(1400);
  const r = await grab();
  for (const id of r.ids) if (!seen.includes(id)) seen.push(id);
  idle = seen.length === before ? idle + 1 : 0;
}
const last = await grab();
return {ids: seen, nick: last.nick, hasBox, total: last.total};
""".replace("$MAXSCROLL", str(maxscroll)))


LIST_PROGRAM = _scroll_program("""
await page.goto("https://www.douyin.com/user/" + $SEC, {waitUntil: "domcontentloaded"});
""".strip(), 2)

FAV_PROGRAM = _scroll_program("""
await page.goto("https://www.douyin.com/user/" + $SEC, {waitUntil: "domcontentloaded"});
await page.waitForTimeout(3000);
// 默认落在「作品」，还有一块「收藏的视频合集」；点页面上唯一那个「收藏」文字，
// 才切到真正的收藏视频列表（地址变成 showTab=favorite_collection）
await page.getByText("收藏", {exact: true}).first().click().catch(() => {});
for (let i = 0; i < 20; i++) {  // 等地址真的切到收藏列表；没切过去就再点一次
  await page.waitForTimeout(500);
  if (page.url().includes("favorite_collection")) break;
  if (i % 4 === 3) await page.getByText("收藏", {exact: true}).first().click().catch(() => {});
}
if (!page.url().includes("favorite_collection")) return {ids: [], nick: "", hasBox: false, total: null, err: "没进收藏列表：" + page.url()};
""".strip(), 80)


def sec_uid(s):
    m = re.search(r"/user/([^/?#]+)", s)
    if m:
        return m.group(1)
    if re.fullmatch(r"[\w.-]{10,}", s):
        return s
    m = re.search(r"(MS4wLjABAAAA[\w-]+)", s)
    if not m:
        raise SystemExit(f"看不出主页 sec_uid：{s}")
    return m.group(1)


def _fill(prog, **kw):
    for k in ("OPEN", "MAXSCROLL"):
        kw.pop(k, None)
    # $SEC 这类占位符统一在这里替换；$OPEN/$MAXSCROLL 已经在 _scroll_program 里填好
    for k, v in kw.items():
        prog = prog.replace("$" + k, json.dumps(v))
    return prog


def run_program(prog, tag, tries=2):
    """跑一段页面程序；结果为空（页面没渲染出来）时再交一遍。"""
    last = None
    for k in range(tries):
        rid = f"{tag}-{os.getpid()}-{int(time.time() * 1000) % 10**7}-{k}"
        out = parse_out(cli("nodejs", "--task", TASK, "--request-id", rid,
                            "--timeout-ms", "180000", input=prog))
        val = result_value(out)
        if val is not None and (val.get("ids") or val.get("hasBox")):
            return val
        last = out
        time.sleep(4)
    raise SystemExit(f"没拿到{tries}次尝试后的列表：" + json.dumps(last, ensure_ascii=False)[-500:])


def listing(s):
    sec = sec_uid(s)
    val = run_program(_fill(LIST_PROGRAM, SEC=sec), f"list-{sec[-8:]}")
    val["sec_uid"] = sec
    return val


def favorites(sec="self", depth=None):
    """我自己的收藏：返回 {ids（新→旧）, nick, total}。

    depth 给了就只要最前面这么多条：列表是新→旧，滚够数就不再往下滚。
    """
    # 带上 ?showTab=collect：读列表时页面被断掉重载后仍停在收藏，而不是退回「作品」
    prog = _fill(FAV_PROGRAM, SEC=sec + "?showTab=collect")
    if depth:
        prog = prog.replace("const last = await grab();",
                            'if (seen.length > %d) seen = seen.slice(0, %d);\nconst last = await grab();' % (depth, depth))
        prog = prog.replace("for (let i = 0; i < 80 && idle < 3; i++) {",
                            "for (let i = 0; i < 80 && idle < 3 && seen.length < %d; i++) {" % (depth * 2 + 10))
    val = run_program(prog, "fav")
    val["sec_uid"] = sec
    return val


def cli(*args, **kw):
    for attempt in (1, 2, 3, 4):
        r = subprocess.run([CLI, *args], capture_output=True, text=True, **kw)
        if r.returncode == 0:
            return r.stdout
        # 连续跑时上一个任务闲置过期，tabbit 会让下一个请求直接失败一次；
        # 同一条命令再交一遍就正常（read-only，重试没有副作用）
        msg = r.stdout.strip()[-500:] or r.stderr.strip()[-500:]
        # 页面还停在上一条作品上、自己重定向时，evaluate 会被打断；也是重交一次就过
        # target closed / 超时被杀：抖音长视频详情页有时要十几秒，程序跑完却没有值
        retryable = ("expired" in msg or "Execution context was destroyed" in msg
                     or "navigat" in msg.lower() or "target closed" in msg.lower()
                     or "Timeout" in msg or "没拿到数据" in msg)
        if not retryable or attempt == 4:
            raise SystemExit(f"tabbit-cli 失败({r.returncode}): {msg}")
        time.sleep(attempt * 3)  # 等抖音自己那次重定向跳完
    raise SystemExit("unreachable")


def resource(res_id):
    """结果太大时 tabbit 存成资源文件（result.resourceId），按分片读回来。"""
    buf, off = [], 0
    while True:
        r = subprocess.run([CLI, "resource", "--task", TASK, "--resource", res_id,
                            "--offset", str(off), "--max-bytes", "65536"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise SystemExit(f"读结果失败：{(r.stdout or r.stderr)[-300:]}")
        line = next((l for l in r.stdout.splitlines() if l.strip().startswith("{")), None)
        if not line:
            return "".join(buf)
        j = json.loads(line)
        buf.append(j.get("data") or j.get("chunk") or "")
        off = j.get("nextOffset")
        if j.get("eof") or off is None:
            return "".join(buf)


def result_value(out):
    """统一取程序返回值：内联在 result.value，或大结果落在 result.resourceId。"""
    res = out.get("result") or {}
    if res.get("resourceId"):
        try:
            return json.loads(resource(res["resourceId"]))
        except json.JSONDecodeError:
            return None
    return res.get("value")


def parse_out(raw):
    for line in raw.splitlines()[::-1]:
        line = line.strip()
        if line.startswith('{"') or line.startswith('{"ok"'):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    raise SystemExit("tabbit-cli 输出无法解析：" + raw[-400:])


def aweme_id(s):
    m = re.search(r"(\d{15,})", s)
    if not m:
        raise SystemExit(f"看不出作品 id：{s}")
    return m.group(1)


def info(s):
    vid = aweme_id(s)
    prog = PROGRAM % {"id": json.dumps(vid), "api": json.dumps(API.format(id=vid)),
                      "kind": json.dumps("video")}
    val = None
    for k in range(4):
        rid = f"info-{vid}-{os.getpid()}-{int(__import__('time').time()) % 100000}-{k}"
        raw = cli("nodejs", "--task", TASK, "--request-id", rid,
                  "--timeout-ms", "170000", input=prog)
        out = parse_out(raw)
        val = result_value(out)
        # 页面被抖音自己重定向时程序跑完但没有返回值，重新交一遍就好
        if val is not None:
            break
        time.sleep(4 * (k + 1))
    if val is None:
        raise SystemExit("没拿到数据：" + json.dumps(out, ensure_ascii=False)[-500:])
    if val.get("err"):
        raise SystemExit(f"抖音接口返回失败 [{val.get('status')}] {val['err']}")
    return val


def download(url, dest):
    req = urllib.request.Request(url, headers={"Referer": "https://www.douyin.com/", "User-Agent": UA})
    n = 0
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            n += len(chunk)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["info", "fetch", "list", "favorites"])
    ap.add_argument("target")
    ap.add_argument("dest", nargs="?")
    a = ap.parse_args()
    if a.cmd == "list":
        print(json.dumps(listing(a.target), ensure_ascii=False, indent=2))
        return
    if a.cmd == "favorites":
        print(json.dumps(favorites(a.target), ensure_ascii=False, indent=2))
        return
    d = info(a.target)
    if a.cmd == "info" or not d.get("video"):
        print(json.dumps(d, ensure_ascii=False, indent=2))
        return
    if not a.dest:
        raise SystemExit("fetch 需要输出路径")
    n = download(d["video"]["url"], a.dest)
    print(f"下载 {n/1e6:.1f} MB → {a.dest}", file=sys.stderr)


if __name__ == "__main__":
    main()
