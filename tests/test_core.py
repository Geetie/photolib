"""快测：不碰模型权重、不联网。跑 `.venv/bin/python -m pytest`。

覆盖三件最容易悄悄坏掉的事：
1. 路径解析（`paths.py`）——新旧布局、`PHOTOLIB_DATA_DIR`、越界
2. 采集器路由（`collectors/`）——谁认哪个链接、插件不可用时能不能降级
3. 设计 token 同步（`scripts/sync_design_tokens.py`）——页面有没有漂移

需要模型权重或网络的测试标 `@pytest.mark.slow`，默认跳过（见 pyproject.toml）。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "lib" / "scripts"
sys.path.insert(0, str(SCRIPTS))


# —— paths.py ——

def test_paths_new_layout(monkeypatch):
    import paths
    monkeypatch.delenv("PHOTOLIB_DATA_DIR", raising=False)
    assert paths.data_root() == ROOT / "data" / "library"
    assert paths.photos_root() == ROOT / "data" / "library" / "photos"
    assert paths.items_path().name == "items.json"


def test_paths_env_override(monkeypatch, tmp_path):
    import paths
    monkeypatch.setenv("PHOTOLIB_DATA_DIR", str(tmp_path))
    assert paths.data_root() == tmp_path.resolve()
    assert paths.photos_root() == tmp_path.resolve() / "photos"
    assert paths.resolve_rel("photos/x/f00.jpg") == tmp_path.resolve() / "photos" / "x" / "f00.jpg"


def test_resolve_rel_keeps_absolute():
    import paths
    p = Path("/tmp/abs.jpg")
    assert paths.resolve_rel(str(p)) == p


def test_rel_of_roundtrip(monkeypatch, tmp_path):
    import paths
    monkeypatch.setenv("PHOTOLIB_DATA_DIR", str(tmp_path))
    f = tmp_path / "photos" / "abc" / "f00.jpg"
    assert paths.rel_of(f) == "photos/abc/f00.jpg"
    assert paths.resolve_rel(paths.rel_of(f)) == f


def test_schema_is_code_asset():
    """词表必须留在 lib/data（代码资产），不能被迁到个人数据目录。"""
    import paths
    assert paths.SCHEMA.exists()
    assert paths.SCHEMA.parent == ROOT / "lib" / "data"


# —— collectors ——

def test_douyin_url_routes_to_plugin():
    from collectors import resolve
    col = resolve("https://www.douyin.com/video/1234")  # 假 id：路由只看域名，不解析 id
    assert col.name in ("douyin_tabbit", "ytdlp")


def test_non_douyin_routes_to_ytdlp():
    from collectors import resolve
    assert resolve("https://www.youtube.com/watch?v=abc").name == "ytdlp"
    assert resolve("https://www.xiaohongshu.com/explore/xyz").name == "ytdlp"


def test_missing_plugin_degrades_to_ytdlp(monkeypatch):
    """探测不到 tabbit-cli 时，抖音链接必须退回 yt-dlp，而不是让命令崩掉。"""
    import collectors.douyin_tabbit as dt
    from collectors import resolve
    monkeypatch.setattr(dt, "TABBIT_CLI", Path("/nonexistent/tabbit-cli"))
    col = resolve("https://www.douyin.com/video/1")
    assert col.name == "ytdlp"


def test_all_collectors_includes_both_builtins():
    from collectors import all_collectors
    names = {c.name for c in all_collectors()}
    assert {"ytdlp", "douyin_tabbit"} <= names


def test_douyin_max_per_run_is_capped():
    """风控约束：抖音一次最多 20 条，不能被谁顺手调大。"""
    from collectors.douyin_tabbit import DouyinTabbitCollector
    assert DouyinTabbitCollector.max_per_run == 20


def test_yt_dlp_finds_node():
    """没有 node 就不传 --js-runtimes，但不能抛异常。"""
    from collectors.ytdlp import find_node
    n = find_node()
    assert n is None or Path(n).exists()


def test_ingest_does_not_import_douyin_at_top_level():
    """抖音是可选插件：ingest.py 顶层不能 import douyin。"""
    src = (SCRIPTS / "ingest.py").read_text()
    head = src.split("def ", 1)[0]
    assert "import douyin" not in head


# —— 设计 token 同步 ——

def test_design_tokens_in_sync():
    """index.html 的 token 区块必须与 DESIGN.md 一致（改了规范要跑同步脚本）。"""
    r = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "sync_design_tokens.py"),
                        "--check"], capture_output=True, text=True, cwd=str(ROOT), timeout=300)
    assert r.returncode == 0, f"token 漂移了：{r.stdout}{r.stderr}"


def test_page_uses_no_hardcoded_font_size():
    """DESIGN.md：组件里必须引用 token，不许写死字号。"""
    src = (ROOT / "lib" / "index.html").read_text()
    css = src.split("<style>", 1)[1].split("</style>", 1)[0]
    import re
    # 允许 clamp(...) 里的响应式上下界；不允许裸的 font-size:13px，也不允许
    # font 简写里直接写尺寸（font:400 1.2rem/1.5）
    bad = re.findall(r"font-size:\s*(?!var\(|clamp\()[^;]+;", css)
    bad += re.findall(r"font:\s*(?:\d+\s+)?(?!var\(|clamp\()[\d.]+(?:px|rem|em)\s*(?:/[^\s;]*)?\s", css)
    assert not bad, f"写死字号：{bad}"


def test_page_has_no_box_shadow():
    """DESIGN.md：不用阴影，层级靠色调层 + 1px 细线。"""
    css = (ROOT / "lib" / "index.html").read_text().split("<style>", 1)[1].split("</style>", 1)[0]
    assert "box-shadow" not in css


# —— 文档死链 ——

@pytest.mark.parametrize("doc", ["README.md", "CONTRIBUTING.md"])
def test_no_dead_relative_links(doc):
    """文档里 `xxx/yyy.md` 形式的相对链接必须真的存在。"""
    import re
    text = (ROOT / doc).read_text()
    for m in re.finditer(r"`([\w./-]+\.(?:md|py|sh|json|html|toml))`", text):
        target = m.group(1)
        if target.startswith(("http", "photolib", "data/")) or "/" not in target:
            continue
        if target.startswith(("lib/", "scripts/", "docs/")):
            assert (ROOT / target).exists(), f"{doc} 里的死链：{target}"


def test_docs_referenced_by_readme_exist():
    readme = (ROOT / "README.md").read_text()
    for name in ("docs/标注规范.md", "docs/阈值校准.md"):
        assert name in readme, f"README 没提到 {name}"
        assert (ROOT / name).exists(), f"README 指向不存在的 {name}"


# —— items.json 结构（用真实库，只读）——

def test_items_json_shape():
    p = ROOT / "data" / "library" / "items.json"
    if not p.exists():
        pytest.skip("本机没有个人库")
    items = json.loads(p.read_text())
    assert isinstance(items, list)
    for it in items:
        assert "id" in it
        assert isinstance(it.get("images", []), list)
        for rel in it.get("images", []):
            assert rel.startswith("photos/"), f"images 应相对 photos/ 存：{rel}"
