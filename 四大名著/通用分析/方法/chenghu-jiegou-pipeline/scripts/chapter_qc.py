#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""单回称呼学稿件质检：pipeline 指标 + 全量引文核对 + 跨回引文检测。

用法：
  python -X utf8 chapter_qc.py "四大名著/金瓶梅/称呼学解构/整合版可查/006_....md"

退出码：0=PASS，1=FAIL，2=WARN。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path


def find_root(start: Path) -> Path:
    for p in [start, *start.parents]:
        if (p / "四大名著").is_dir():
            return p
    raise SystemExit("找不到仓库根目录（含 四大名著/）")


def norm(s: str) -> str:
    out = []
    for ch in s:
        o = ord(ch)
        if o < 0x20 or o in (0x20, 0x3000, 0xA0, 0xAD, 0x180E, 0xFEFF):
            continue
        if 0x200B <= o <= 0x200F or 0x202A <= o <= 0x202E or 0x2060 <= o <= 0x2064:
            continue
        if 0xE000 <= o <= 0xF8FF or 0xFE00 <= o <= 0xFE0F:
            continue
        if 0x21 <= o <= 0x2F or 0x3A <= o <= 0x40 or 0x5B <= o <= 0x60 or 0x7B <= o <= 0x7E:
            continue
        if 0x2010 <= o <= 0x2027 or o == 0xB7:
            continue
        if 0x3001 <= o <= 0x303F:
            continue
        if (0xFF01 <= o <= 0xFF0F or 0xFF1A <= o <= 0xFF20
                or 0xFF3B <= o <= 0xFF40 or 0xFF5B <= o <= 0xFF65):
            continue
        out.append(ch)
    return "".join(out)


def parse_pipeline(text: str) -> dict:
    def one(pat: str, default=None):
        m = re.search(pat, text)
        return int(m.group(1)) if m else default

    return {
        "ok": "[ OK ]" in text,
        "chars": one(r"字符(\d+)"),
        "events": one(r"事件(\d+)"),
        "focus": one(r"###(\d+)"),
        "quotes": one(r"「」(\d+)"),
        "laws": one(r"定律(\d+)"),
        "unanchored": one(r"未锚定(\d+)"),
        "fail": one(r"FAIL\s*(\d+)", 0),
        "warn": one(r"WARN\s*(\d+)", 0),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("chapter", help="单回 md 路径")
    ap.add_argument("--config", default=None)
    args = ap.parse_args()

    chapter = Path(args.chapter).resolve()
    root = find_root(chapter)
    pipe = root / "四大名著/通用分析/方法/chenghu-jiegou-pipeline/scripts/pipeline.py"
    cfg = Path(args.config).resolve() if args.config else root / "四大名著/金瓶梅/chenghu.config.json"

    text = chapter.read_text(encoding="utf-8")
    m = re.match(r"(\d{3})_", chapter.name)
    if not m:
        print("FAIL 文件名不是 NNN_ 开头")
        return 1
    prefix = m.group(1)
    split_dir = root / "四大名著/金瓶梅/金瓶梅_拆分"
    srcs = sorted(split_dir.glob(f"{prefix}_*.txt"))
    if not srcs:
        print(f"FAIL 找不到底本 {prefix}_*.txt")
        return 1
    src = srcs[0].read_text(encoding="utf-8")
    nsrc = norm(src)

    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(pipe), "check", "--config", str(cfg), str(chapter)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    stats = parse_pipeline(out)

    quotes = re.findall(r"「([^「」]+)」", text)
    misses = []
    for q in quotes:
        nq = norm(q)
        if nq and nq not in nsrc:
            misses.append(q)

    # 跨回检测：只对未命中的引文查其他回，判断是“跨回借证”还是“引文不准”
    cross = {}
    if misses:
        all_src = {}
        for f in sorted(split_dir.glob("*.txt")):
            mm = re.match(r"(\d{3})_", f.name)
            if mm and mm.group(1) != prefix:
                all_src[mm.group(1)] = norm(f.read_text(encoding="utf-8"))
        for q in misses:
            nq = norm(q)
            hits = [k for k, v in all_src.items() if nq and nq in v]
            cross[q] = hits

    zero = sum(
        1 for ch in text
        if 0x200B <= ord(ch) <= 0x200F
        or 0x202A <= ord(ch) <= 0x202E
        or ord(ch) in (0xFEFF, 0x2060, 0x00AD)
    )

    warnings = []
    fails = []
    if not stats["ok"] or stats["fail"] or stats["warn"]:
        fails.append(f"pipeline FAIL={stats['fail']} WARN={stats['warn']}")
    if stats["events"] != 12:
        fails.append(f"事件数 {stats['events']} != 12")
    if stats["focus"] != 3:
        fails.append(f"### 数 {stats['focus']} != 3")
    if misses:
        fails.append(f"引文未命中 {len(misses)} 条")
    if zero:
        fails.append(f"零宽字符 {zero} 个")
    if stats["chars"] and stats["chars"] > 17000:
        warnings.append(f"字符 {stats['chars']} > 17000（spec 目标上限）")
    if not text.startswith("# 《金瓶梅》"):
        warnings.append("首行不是《金瓶梅》标题")
    if "AI生成" not in text:
        warnings.append("缺尾注 AI生成")

    print(f"[QC] {chapter.name}")
    print(
        f"  pipeline: ok={stats['ok']} chars={stats['chars']} events={stats['events']} "
        f"focus={stats['focus']} quotes={stats['quotes']} laws={stats['laws']} "
        f"unanchored={stats['unanchored']} FAIL={stats['fail']} WARN={stats['warn']}"
    )
    print(f"  引文全量: total={len(quotes)} miss={len(misses)} zero_width={zero}")
    for q in misses:
        hit = cross.get(q, [])
        tag = f" 跨回命中: {','.join(hit)}" if hit else " 底本无此串"
        print(f"    MISS 「{q}」{tag}")

    if fails:
        for x in fails:
            print(f"  FAIL {x}")
        print("RESULT: FAIL")
        return 1
    if warnings:
        for x in warnings:
            print(f"  WARN {x}")
        print("RESULT: WARN")
        return 2
    print("RESULT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())