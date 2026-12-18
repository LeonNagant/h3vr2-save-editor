# -*- coding: utf-8 -*-
"""H3VR2 游戏数据补丁器（物品静态属性 ItemStorableDef + 容器预制体子格）  v1.1
=====================================================================
用途一（物品静态属性）：修改游戏资源里物品的「静态属性」，这些属性不在存档里，
只存在于 `footlong.base.hdog` 第 0 块（Unity 根包）的 ItemStorableDef 中：
  - gridSize {x, y}        物品固有占格
  - pocketSize 0..3        可放入口袋的尺寸档（0 极小/弹匣，1 小/手枪，2 大/步枪，3 背包级）
  - allowPocket 0/1        是否允许放入口袋
  - allowHarness 0/1       是否允许挂载
  - allowSpawnLock 0/1     是否允许生成锁定

用途二（容器预制体子格）：背包 / 回收袋 / 胸挂口袋内包这类带内部网格的物品，
其子格（GridStorage）定义在各自独立的 Unity 资源块里。本工具可以改写预制体：
  - 保留哪些 GridStorage、每个保留子格的 gridSize / 碰撞体 / 网格渲染器 / 描边阴影 / 位置
  - 其余 GridStorage 从 Backpack.storageGrids 移除并禁用隐藏
  - 写回 hdog 对应资源块并同步 Venture 的 plan.json（否则启动器会判定损坏重下）

HDOG 容器结构：`HDOG\0` + gzip 清单 + 第 0 块未压缩 UnityFS 根包 + 其它资源块，
块表在文件尾。注意原版块表名与数据「错位一格」：内部包 X 的数据块位于块表中
名字为 X 的记录的前一条（idx-1）。重建时原样保留最后一条只有名字+tag 的尾记录，
缺了它游戏会在 PackedFile.TryGetFileEntries 抛 EndOfStreamException。

依赖：Python 3.10+ 与 UnityPy（仅本工具需要，主程序零依赖）：
  py -3.10 -m pip install UnityPy

用法：
  py -3.10 game_storable_patcher.py scan    <hdog|_root_bundle> -o items_attrs.json
  py -3.10 game_storable_patcher.py apply   <footlong.base.hdog> --overrides overrides.json \
        [--manifest game_patch_manifest.json] [--backup footlong.base.hdog.h3vr2orig.bak]
  py -3.10 game_storable_patcher.py inspect-bundle <hdog> (--bundle NAME | --key AssetKey) [-o out.json]
  py -3.10 game_storable_patcher.py apply-bundles <footlong.base.hdog> --patches patches.json \
        [--manifest game_patch_manifest.json] [--backup ...] [--plan plan.json]
  py -3.10 game_storable_patcher.py status  [--manifest game_patch_manifest.json]
  py -3.10 game_storable_patcher.py restore <footlong.base.hdog> --manifest game_patch_manifest.json \
        [--backup ...] [--plan plan.json]

overrides.json 格式：{AssetKey: {gridSize:[w,h], pocketSize:0..3, allowPocket:0/1,
                                allowHarness:0/1, allowSpawnLock:0/1}}，缺省字段不改。

patches.json 格式（列表或 {包名: {keep:[...]}}）：
  [{"bundle": "footlong.base_SosigBackpack_RifleBagLong",   # 或 "key": "SosigBackpack_RifleBagLong"
    "keep": [{"name": "Grid Storage 1", "size": [6, 12], "pos": [0.0, 0.35]},
             {"name": "Grid Storage 2", "size": [6, 12], "pos": [0.0, -0.38]}],
    "note": "可选说明"}]
  keep 里的 name 是预制体中 GridStorage 所在 GameObject 的名字；只保留 keep 里
  列出的子格并设为 size，其余全部禁用。单个保留子格且不写 pos 时自动把 X 居中为 0。

本工具只读取/修改游戏资源文件，不修改存档；打补丁前强制备份原 hdog，可一键还原。
=====================================================================
"""
from __future__ import annotations

import argparse
import atexit
import copy
import gc
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import time

TOOL_VERSION = "game_storable_patcher v1.1"
MAGIC = b"HDOG\x00"
ROOT_BUNDLE = "_root_bundle"
FIELDS = ("allowPocket", "pocketSize", "allowSpawnLock", "allowHarness",
          "gridSize", "forceFaceForwardInGrid")


# ---------------------------------------------------------------- HDOG 容器

def parse_hdog(path: str) -> dict:
    """解析 HDOG 容器尾部块表。"""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        if f.read(5) != MAGIC:
            raise ValueError("不是 HDOG 容器（文件头不匹配）：" + path)
        f.seek(size - 8)
        count, footer_off = struct.unpack("<II", f.read(8))
        f.seek(footer_off)
        start, mlen = struct.unpack("<II", f.read(8))
        if start != 5:
            raise ValueError("HDOG 数据区起点异常：%d" % start)
        entries = []
        for _ in range(count - 1):
            nl = f.read(1)[0]
            name = f.read(nl).decode("ascii", "replace")
            tag = f.read(4).decode("ascii", "replace")
            off, sz = struct.unpack("<II", f.read(8))
            entries.append({"name": name, "tag": tag, "off": off, "size": sz})
        # 原版 HDOG 在块表末尾、结尾 8 字节 (count, footer_off) 之前，还写着
        # 最后一条记录的「名长 + 名 + tag」共 1+nl+4 字节（没有 off/size 字段）。
        # 游戏按 count 条记录读取，缺了这段会读越界抛 EndOfStreamException。
        tail_entry = None
        rest = size - f.tell()
        if rest > 8:
            nl = f.read(1)[0]
            name = f.read(nl).decode("ascii", "replace")
            tag = f.read(4).decode("ascii", "replace")
            tail_entry = {"name": name, "tag": tag}
    if not entries:
        raise ValueError("HDOG 容器内没有数据块")
    return {"size": size, "count": count, "footer_off": footer_off,
            "start": start, "mlen": mlen, "entries": entries,
            "tail_entry": tail_entry}


def extract_block0(hdog: str, workdir: str) -> tuple[str, dict]:
    """把第 0 块（Unity 根包）解到 workdir/_root_bundle。"""
    info = parse_hdog(hdog)
    e0 = info["entries"][0]
    os.makedirs(workdir, exist_ok=True)
    dest = os.path.join(workdir, ROOT_BUNDLE)
    with open(hdog, "rb") as f, open(dest, "wb") as d:
        f.seek(e0["off"])
        left = e0["size"]
        while left > 0:
            chunk = f.read(min(1 << 22, left))
            if not chunk:
                raise IOError("读取根包时意外到达文件尾")
            d.write(chunk)
            left -= len(chunk)
    return dest, info


def _replace_keep_links(tmp: str, target: str, log=print) -> str:
    """把 tmp 的内容写回 target，同时保持 target 的硬链接。

    Venture 会把 .obb/local/footlong.base.hdog 与游戏目录的 hdog 做成同一 inode 的硬链接。
    若直接 os.replace，会换掉 inode、断开链接，另一个路径仍是旧内容。
    因此 target 链接数 > 1 时改为原地覆写并截断；否则走原子替换。
    """
    try:
        nlink = os.stat(target).st_nlink
    except OSError:
        nlink = 1
    if nlink > 1:
        log("目标有 %d 个硬链接，原地写入以保持链接同步…" % nlink)
        with open(tmp, "rb") as src, open(target, "r+b") as dst:
            while True:
                b = src.read(1 << 24)
                if not b:
                    break
                dst.write(b)
            dst.truncate()
            dst.flush()
            os.fsync(dst.fileno())
        try:
            os.remove(tmp)
        except OSError:
            pass
        return "inplace"
    os.replace(tmp, target)
    return "replace"


def rebuild_hdog(src: str, info: dict, new_block0: bytes, dst_tmp: str) -> dict:
    """用 new_block0 替换第 0 块，平移后续块偏移并重写文件尾，输出到 dst_tmp。"""
    return rebuild_hdog_blocks(src, info, {0: new_block0}, dst_tmp)


def rebuild_hdog_blocks(src: str, info: dict, new_blocks: dict, dst_tmp: str) -> dict:
    """替换 info['entries'] 中指定下标的块（{index: bytes}），平移后续块偏移并重写文件尾。

    文件尾结构（与原版逐字节一致）：
      u32 start(5) + u32 mlen(第 0 块前的清单 gzip 长度)
      + (count-1) 条完整记录: u8 名长 + 名 + 4 字节 tag + u32 off + u32 size
      + 最后一条记录的 u8 名长 + 名 + 4 字节 tag（无 off/size）
      + 结尾 8 字节: u32 count + u32 footer_off
    """
    entries = info["entries"]
    e0 = entries[0]
    new_blocks = {int(k): bytes(v) for k, v in (new_blocks or {}).items()}
    for i in new_blocks:
        if not 0 <= i < len(entries):
            raise ValueError("块下标越界：%d" % i)
    with open(src, "rb") as fin, open(dst_tmp, "wb") as fout:
        prefix = fin.read(e0["off"])
        if len(prefix) != e0["off"]:
            raise IOError("读取 HDOG 前缀失败")
        fout.write(prefix)
        cursor = e0["off"]
        new_entries = []
        for i, e in enumerate(entries):
            if i in new_blocks:
                data_len = len(new_blocks[i])
                fout.write(new_blocks[i])
            else:
                fin.seek(e["off"])
                left = e["size"]
                data_len = e["size"]
                while left > 0:
                    chunk = fin.read(min(1 << 22, left))
                    if not chunk:
                        raise IOError("读取块 %s 时意外到达文件尾" % e["name"])
                    fout.write(chunk)
                    left -= len(chunk)
            new_entries.append(dict(e, off=cursor, size=data_len))
            cursor += data_len
        footer_off = cursor
        fout.write(struct.pack("<II", 5, e0["off"] - 5))
        for e in new_entries:
            nb = e["name"].encode("ascii")
            if len(nb) > 255:
                raise ValueError("块名过长：" + e["name"])
            fout.write(struct.pack("<B", len(nb)))
            fout.write(nb)
            fout.write(e["tag"].encode("ascii")[:4].ljust(4, b" "))
            fout.write(struct.pack("<II", e["off"], e["size"]))
        tail = info.get("tail_entry")
        if tail:
            nb = tail["name"].encode("ascii")
            if len(nb) > 255:
                raise ValueError("块名过长：" + tail["name"])
            fout.write(struct.pack("<B", len(nb)))
            fout.write(nb)
            fout.write(tail["tag"].encode("ascii")[:4].ljust(4, b" "))
        fout.write(struct.pack("<II", len(new_entries) + 1, footer_off))
    return {"footer_off": footer_off, "size": os.path.getsize(dst_tmp),
            "entries": len(new_entries)}


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 24)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _read_block(hdog: str, info: dict, blk: int) -> bytes:
    e = info["entries"][blk]
    with open(hdog, "rb") as f:
        f.seek(e["off"])
        raw = f.read(e["size"])
    if len(raw) != e["size"]:
        raise IOError("读取块 #%d 时意外到达文件尾" % blk)
    return raw


def sync_plan_json(hdog: str, plan_path: str | None = None, log=print) -> dict | None:
    """同步 Venture 的 plan.json 里 hdog 的 sha256/size。

    Venture 启动器按 plan.json 校验资源文件；改了 hdog 而不同步会被判定损坏并重下。
    未指定 plan_path 时自动找 hdog 同目录的 plan.json；不存在（如安卓版）则跳过。
    """
    plan = plan_path or os.path.join(os.path.dirname(os.path.abspath(hdog)), "plan.json")
    if not os.path.isfile(plan):
        if plan_path:
            log("警告：指定的 plan.json 不存在，跳过同步：%s" % plan)
        return None
    try:
        with open(plan, "r", encoding="utf-8") as f:
            pj = json.load(f)
    except Exception as e:
        log("警告：读取 plan.json 失败（%s），跳过同步" % e)
        return None
    sha = _sha256_file(hdog)
    size = os.path.getsize(hdog)
    hit = 0
    for fi in pj.get("files") or []:
        if isinstance(fi, dict) and fi.get("name") == os.path.basename(hdog):
            fi["sha256"] = sha
            fi["size"] = size
            hit += 1
    if not hit:
        return None
    with open(plan, "w", encoding="utf-8") as f:
        json.dump(pj, f, ensure_ascii=False, indent=2)
        f.write("\n")
    log("已同步 plan.json（sha256=%s… size=%d）" % (sha[:16], size))
    return {"path": plan, "sha256": sha, "size": size}


def load_manifest(manifest_path: str) -> dict:
    if manifest_path and os.path.isfile(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                mf = json.load(f)
            return mf if isinstance(mf, dict) else {}
        except Exception:
            return {}
    return {}


def save_manifest(manifest_path: str, mf: dict) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(manifest_path)), exist_ok=True)
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(mf, f, ensure_ascii=False, indent=1)


def _backup_once(hdog: str, info: dict, backup_path: str | None, log=print) -> str:
    """首次打补丁前备份原始 hdog（只保留第一次的原始备份）。"""
    backup = backup_path or (hdog + ".h3vr2orig.bak")
    if not os.path.isfile(backup):
        log("备份原 hdog → %s（约 %.1f GB）…" % (backup, info["size"] / 1e9))
        shutil.copy2(hdog, backup)
    else:
        log("已有原始备份，保留不覆盖：" + backup)
    return backup


# ---------------------------------------------------------------- 预制体子格（GridStorage）

def grid_slot_from_name(name: str) -> int:
    """从 GameObject 名或存档组件 Id 提取子格编号（末尾数字，缺省 0）。

    'Grid Storage'→0、'Grid Storage (3)'→3、'Grid Storage 2'→2、
    'GridStorage4'→4、'grid5'→5。与存档里 grid0..5 / GridStorage0..5 对应。
    """
    m = re.search(r"(\d+)\)?\s*$", str(name or ""))
    return int(m.group(1)) if m else 0


def _pp(x):
    return (x or {}).get("m_PathID") if isinstance(x, dict) else x


def _set_flag(tt: dict, key: str, on: bool):
    """按原字段类型写启用标志（Unity 里有的存 int 0/1，有的存 bool）。"""
    old = tt.get(key)
    tt[key] = bool(on) if isinstance(old, bool) else (1 if on else 0)


def _resolve_bundle_name(info: dict, bundle: str | None = None,
                         key: str | None = None) -> str:
    names = [e["name"] for e in info["entries"]]
    if bundle:
        if bundle in names:
            return bundle
        cand = "footlong.base_" + bundle
        if cand in names:
            return cand
        raise KeyError("HDOG 块表中找不到包：%s" % bundle)
    if key:
        cand = "footlong.base_" + key
        if cand in names:
            return cand
        hits = [n for n in names if n == key or n.endswith("_" + key)]
        if len(hits) == 1:
            return hits[0]
        raise KeyError("找不到与物品 %s 对应的预制体包" % key)
    raise ValueError("需要 bundle 或 key")


def _find_bundle_block(info: dict, bundle: str) -> int:
    """内部包 X 的数据块 = 块表中名字为 X 的记录的前一条（idx-1，原版错位一格）。"""
    idxs = [i for i, e in enumerate(info["entries"]) if e["name"] == bundle]
    if not idxs:
        raise KeyError("HDOG 块表中找不到包：" + bundle)
    if len(idxs) > 1:
        raise KeyError("HDOG 块表中包名重复：" + bundle)
    if idxs[0] == 0:
        raise KeyError("包位于块 0，无法按错位规则定位：" + bundle)
    return idxs[0] - 1


def _open_bundle(raw: bytes, workdir: str, tag: str):
    UnityPy = _load_unitypy()
    os.makedirs(workdir, exist_ok=True)
    path = os.path.join(workdir, tag + ".bundle")
    with open(path, "wb") as f:
        f.write(raw)
    env = UnityPy.load(path)
    objs = {o.path_id: o for o in env.objects}
    cache = {}

    def tt_of(pid):
        if pid not in cache:
            cache[pid] = objs[pid].read_typetree()
        return cache[pid]

    def save(pid, tt):
        objs[pid].save_typetree(tt)
        cache[pid] = tt

    return env, objs, tt_of, save


def _scan_bundle(objs: dict, tt_of) -> dict:
    """扫描预制体包里的 GridStorage 子格、Backpack.storageGrids 与内部包名。"""
    internal_name = ""
    for pid, o in objs.items():
        if o.type.name == "AssetBundle":
            try:
                internal_name = tt_of(pid).get("m_Name") or ""
            except Exception:
                pass
            break
    grids = {}
    bp_pid = None
    for pid, o in objs.items():
        if o.type.name != "MonoBehaviour":
            continue
        try:
            t = tt_of(pid)
        except Exception:
            continue
        if "gridSize" in t and "gridCollider" in t and "gridMesh" in t:
            go_pid = _pp(t.get("m_GameObject"))
            go_name, go_active = "", True
            try:
                gtt = tt_of(go_pid)
                go_name = gtt.get("m_Name", "") or ""
                go_active = bool(gtt.get("m_IsActive", True))
            except Exception:
                pass
            pos = [0.0, 0.0, 0.0]
            for pid2, o2 in objs.items():
                if o2.type.name not in ("Transform", "RectTransform"):
                    continue
                try:
                    t2 = tt_of(pid2)
                except Exception:
                    continue
                if _pp(t2.get("m_GameObject")) == go_pid:
                    lp = t2.get("m_LocalPosition") or {}
                    pos = [float(lp.get("x", 0.0)), float(lp.get("y", 0.0)),
                           float(lp.get("z", 0.0))]
                    break
            gs = t.get("gridSize") or {}
            try:
                cell = round(float(t.get("cellSize") or 0.0), 6)
            except Exception:
                cell = 0.0
            if cell <= 0:
                try:
                    sz = tt_of(_pp(t.get("gridCollider"))).get("m_Size") or {}
                    cell = round(float(sz.get("z") or 0.0), 6)
                except Exception:
                    cell = 0.0
            grids[pid] = {
                "path_id": pid, "go_name": go_name,
                "slot": grid_slot_from_name(go_name),
                "size": [int(gs.get("x", 1)), int(gs.get("y", 1))],
                "cell": cell, "pos": pos,
                "enabled": bool(t.get("m_Enabled")), "go_active": go_active,
                "in_storage": False, "storage_order": None,
            }
        elif "storageGrids" in t and bp_pid is None:
            bp_pid = pid
    storage_names = []
    if bp_pid is not None:
        for i, ent in enumerate(tt_of(bp_pid).get("storageGrids") or []):
            gpid = _pp((ent or {}).get("grid"))
            storage_names.append(grids.get(gpid, {}).get("go_name", "?"))
            if gpid in grids:
                grids[gpid]["in_storage"] = True
                grids[gpid]["storage_order"] = i
    return {"internal_name": internal_name, "grids": grids,
            "backpack_pid": bp_pid, "storage_order_names": storage_names}


def inspect_bundle(hdog: str, bundle: str | None = None, key: str | None = None,
                   workdir: str | None = None, log=None) -> dict:
    """只读查看某物品预制体的 GridStorage 布局（供界面展示 / 编辑前读取）。"""
    log = log or (lambda *_: None)
    info = parse_hdog(hdog)
    bundle = _resolve_bundle_name(info, bundle=bundle, key=key)
    blk = _find_bundle_block(info, bundle)
    e = info["entries"][blk]
    raw = _read_block(hdog, info, blk)
    wd = workdir or tempfile.mkdtemp(prefix="h3vr2_insp_")
    created = workdir is None
    env = None
    try:
        env, objs, tt_of, _save = _open_bundle(raw, wd, "insp")
        st = _scan_bundle(objs, tt_of)
        if st["internal_name"] and st["internal_name"] != bundle:
            raise RuntimeError("块 #%d 里的包名是 %s，与期望的 %s 不一致（HDOG 结构可能已变化）"
                               % (blk, st["internal_name"], bundle))
        if not st["grids"]:
            raise RuntimeError("包 %s 里没有找到 GridStorage 子格组件" % bundle)
        grids = sorted(st["grids"].values(), key=lambda g: (g["slot"], g["go_name"]))
        cell = next((g["cell"] for g in grids if g["cell"] > 0), 0.0)
        log("预制体 %s：块 #%d，%d 个 GridStorage，格距 %.3f" % (bundle, blk, len(grids), cell))
        return {
            "hdog": os.path.abspath(hdog), "bundle": bundle,
            "internal_name": st["internal_name"],
            "block_index": blk, "block_name": e["name"], "block_tag": e["tag"],
            "block_size": e["size"], "cell_size": cell,
            "storage_order": st["storage_order_names"],
            "backpack_found": st["backpack_pid"] is not None,
            "grids": [{
                "path_id": g["path_id"], "name": g["go_name"], "slot": g["slot"],
                "size": g["size"], "cell": g["cell"],
                "pos": [round(g["pos"][0], 6), round(g["pos"][1], 6),
                        round(g["pos"][2], 6)],
                "enabled": g["enabled"], "go_active": g["go_active"],
                "in_storage": g["in_storage"], "storage_order": g["storage_order"],
            } for g in grids],
        }
    finally:
        env = None
        gc.collect()
        if created:
            _rmtree_retry(wd)


def _normalize_keep(keep) -> list[dict]:
    out, seen = [], set()
    for spec in keep or []:
        if not isinstance(spec, dict):
            continue
        name = str(spec.get("name") or "").strip()
        if not name:
            raise ValueError("keep 条目缺少 name（GridStorage 的 GameObject 名）")
        if name in seen:
            raise ValueError("keep 里重复的子格：" + name)
        seen.add(name)
        gs = spec.get("size")
        if not (isinstance(gs, (list, tuple)) and len(gs) == 2):
            raise ValueError("子格 %s 缺少 size [宽, 高]" % name)
        try:
            w, h = int(gs[0]), int(gs[1])
        except Exception:
            raise ValueError("子格 %s 的尺寸必须是整数" % name)
        if not (1 <= w <= 32 and 1 <= h <= 32):
            raise ValueError("子格 %s 尺寸超出范围 1~32" % name)
        item = {"name": name, "size": [w, h], "pos": None}
        pos = spec.get("pos")
        if isinstance(pos, (list, tuple)) and len(pos) >= 2 and \
                pos[0] is not None and pos[1] is not None:
            try:
                item["pos"] = [float(pos[0]), float(pos[1])]
            except Exception:
                raise ValueError("子格 %s 的位置必须是数字" % name)
        out.append(item)
    if not out:
        raise ValueError("至少要保留 1 个启用的子格")
    return out


def modify_bundle_grids(raw: bytes, workdir: str, keep: list[dict],
                        expected_name: str | None = None, log=print):
    """修改一个预制体包：keep 里的 GridStorage 设为指定尺寸并启用，其余禁用移除。

    返回 (new_bytes, detail)。detail 含 kept / disabled / cell。
    """
    keep = _normalize_keep(keep)
    env = objs = None
    try:
        env, objs, tt_of, save = _open_bundle(raw, workdir, "mod")
        st = _scan_bundle(objs, tt_of)
        if expected_name and st["internal_name"] and st["internal_name"] != expected_name:
            raise RuntimeError("块内包名 %s 与期望 %s 不一致" % (st["internal_name"], expected_name))
        grids = st["grids"]
        by_name = {g["go_name"]: pid for pid, g in grids.items()}
        if len(by_name) != len(grids):
            raise RuntimeError("预制体里有重名 GridStorage，无法安全修改")
        missing = [k["name"] for k in keep if k["name"] not in by_name]
        if missing:
            raise KeyError("预制体里找不到子格：%s（现有：%s）" % (
                ", ".join(missing), ", ".join(sorted(by_name))))
        bp_pid = st["backpack_pid"]
        if bp_pid is None:
            raise RuntimeError("预制体里找不到 Backpack.storageGrids 组件")
        keep_pids = [by_name[k["name"]] for k in keep]
        keep_set = set(keep_pids)

        def transform_of(go_pid):
            for pid2, o2 in objs.items():
                if o2.type.name not in ("Transform", "RectTransform"):
                    continue
                try:
                    t2 = tt_of(pid2)
                except Exception:
                    continue
                if _pp(t2.get("m_GameObject")) == go_pid:
                    return pid2, t2
            return None, None

        def child_renderers(tr):
            out = []
            for ch in tr.get("m_Children") or []:
                try:
                    ctr = tt_of(_pp(ch))
                    cgo = _pp(ctr.get("m_GameObject"))
                    cname = tt_of(cgo).get("m_Name", "") or ""
                except Exception:
                    continue
                for pid2, o2 in objs.items():
                    if o2.type.name != "MonoBehaviour":
                        continue
                    try:
                        t2 = tt_of(pid2)
                    except Exception:
                        continue
                    if _pp(t2.get("m_GameObject")) == cgo and "m_grid" in t2:
                        out.append((pid2, cname, t2))
            return out

        kept_info = []
        single = len(keep) == 1
        for k in keep:
            pid = by_name[k["name"]]
            t = tt_of(pid)
            go_pid = _pp(t.get("m_GameObject"))
            w, h = k["size"]
            cell = grids[pid]["cell"] or 0.05
            before = {"size": list(grids[pid]["size"]),
                      "pos": [round(grids[pid]["pos"][0], 6), round(grids[pid]["pos"][1], 6)]}
            t["gridSize"] = {"x": w, "y": h}
            _set_flag(t, "m_Enabled", True)
            save(pid, t)
            col_pid = _pp(t.get("gridCollider"))
            if col_pid and col_pid in objs:
                ct = tt_of(col_pid)
                ct["m_Size"] = {"x": round(cell * w, 7), "y": round(cell * h, 7), "z": cell}
                _set_flag(ct, "m_Enabled", True)
                save(col_pid, ct)
            gm_pid = _pp(t.get("gridMesh"))
            if gm_pid and gm_pid in objs:
                gt = tt_of(gm_pid)
                gt["m_grid"] = {"x": w, "y": h, "z": 1}
                _set_flag(gt, "m_Enabled", True)
                save(gm_pid, gt)
            try:
                gtt = tt_of(go_pid)
                if "m_IsActive" in gtt:
                    _set_flag(gtt, "m_IsActive", True)
                    save(go_pid, gtt)
            except Exception:
                pass
            tr_pid, tr = transform_of(go_pid)
            if tr is not None:
                lp = tr.setdefault("m_LocalPosition", {})
                if k["pos"] is not None:
                    lp["x"], lp["y"] = k["pos"][0], k["pos"][1]
                elif single:
                    lp["x"] = 0.0
                save(tr_pid, tr)
                for pid2, cname, t2 in child_renderers(tr):
                    if cname.startswith("grid outline"):
                        t2["m_boxSize"] = {"x": round(cell * w + 0.02, 7),
                                           "y": round(cell * h + 0.02, 7), "z": 0.0}
                        _set_flag(t2, "m_Enabled", True)
                        save(pid2, t2)
                    elif cname.startswith("shadow"):
                        t2["m_boxSize"] = {"x": round(cell * w + 0.10, 7),
                                           "y": round(cell * h + 0.10, 7), "z": 0.0}
                        _set_flag(t2, "m_Enabled", True)
                        save(pid2, t2)
                lp2 = tt_of(tr_pid).get("m_LocalPosition") or {}
                pos_after = [round(float(lp2.get("x", 0.0)), 6),
                             round(float(lp2.get("y", 0.0)), 6)]
            else:
                pos_after = before["pos"]
            log("  子格 %-18s %d×%d → %d×%d，位置 %s → %s" % (
                k["name"], before["size"][0], before["size"][1], w, h,
                before["pos"], pos_after))
            kept_info.append({"name": k["name"], "slot": grids[pid]["slot"],
                              "size": [w, h], "pos": pos_after, "cell": cell,
                              "path_id": pid, "before": before})

        disabled = []
        for pid, g in grids.items():
            if pid in keep_set:
                continue
            t = tt_of(pid)
            _set_flag(t, "m_Enabled", False)
            save(pid, t)
            go_pid = _pp(t.get("m_GameObject"))
            col_pid = _pp(t.get("gridCollider"))
            if col_pid and col_pid in objs:
                ct = tt_of(col_pid)
                _set_flag(ct, "m_Enabled", False)
                save(col_pid, ct)
            gm_pid = _pp(t.get("gridMesh"))
            if gm_pid and gm_pid in objs:
                gt = tt_of(gm_pid)
                _set_flag(gt, "m_Enabled", False)
                save(gm_pid, gt)
            tr_pid, tr = transform_of(go_pid)
            if tr is not None:
                for pid2, _cname, t2 in child_renderers(tr):
                    _set_flag(t2, "m_Enabled", False)
                    save(pid2, t2)
            try:
                gtt = tt_of(go_pid)
                if "m_IsActive" in gtt:
                    _set_flag(gtt, "m_IsActive", False)
                    save(go_pid, gtt)
            except Exception:
                pass
            disabled.append(g["go_name"])

        # Backpack.storageGrids 按 keep 顺序重建
        bt = tt_of(bp_pid)
        old_entries = list(bt.get("storageGrids") or [])
        by_grid_pid, template = {}, None
        for ent in old_entries:
            gpid = _pp((ent or {}).get("grid"))
            if gpid in grids:
                by_grid_pid.setdefault(gpid, ent)
            if template is None:
                template = ent
        if template is None:
            raise RuntimeError("Backpack.storageGrids 为空，无法重建")
        new_entries = []
        for pid in keep_pids:
            ent = by_grid_pid.get(pid)
            if ent is None:
                ent = copy.deepcopy(template)
                if isinstance(ent.get("grid"), dict):
                    ent["grid"] = dict(ent["grid"], m_PathID=pid)
                else:
                    ent["grid"] = {"m_FileID": 0, "m_PathID": pid}
            new_entries.append(ent)
        bt["storageGrids"] = new_entries
        save(bp_pid, bt)

        new_bytes = env.file.save()
        if not isinstance(new_bytes, (bytes, bytearray)):
            raise RuntimeError("UnityPy 重存预制体包失败")
        new_bytes = bytes(new_bytes)
        log("  预制体包 %d → %d 字节" % (len(raw), len(new_bytes)))

        # 重新加载校验
        env = objs = None
        gc.collect()
        env2, objs2, tt_of2, _save2 = _open_bundle(new_bytes, workdir, "chk")
        try:
            st2 = _scan_bundle(objs2, tt_of2)
            g2 = st2["grids"]
            for ki in kept_info:
                g = g2.get(ki["path_id"])
                if not g or g["size"] != ki["size"] or not g["enabled"] or not g["in_storage"]:
                    raise RuntimeError("重存校验失败：子格 %s 未生效" % ki["name"])
            if st2["storage_order_names"] != [k["name"] for k in keep]:
                raise RuntimeError("重存校验失败：storageGrids 顺序不符 %s" %
                                   st2["storage_order_names"])
            for pid, g in g2.items():
                if pid not in keep_set and g["enabled"]:
                    raise RuntimeError("重存校验失败：应禁用的子格 %s 仍启用" % g["go_name"])
        finally:
            env2 = objs2 = None
            gc.collect()
        log("  重存校验通过：保留 %s，禁用 %d 个" % (
            "、".join("%s %d×%d" % (k["name"], k["size"][0], k["size"][1])
                     for k in kept_info), len(disabled)))
        return new_bytes, {"kept": kept_info, "disabled": disabled,
                           "cell": kept_info[0]["cell"] if kept_info else 0.0}
    finally:
        env = objs = None
        gc.collect()


def _clean_bundle_patches(patches) -> list[dict]:
    if isinstance(patches, dict):
        if isinstance(patches.get("patches"), (list, dict)):
            patches = patches["patches"]
        if isinstance(patches, dict):
            items = []
            for bundle, v in patches.items():
                if isinstance(v, dict) and "keep" in v:
                    items.append(dict(v, bundle=bundle))
                elif isinstance(v, list):
                    items.append({"bundle": bundle, "keep": v})
            patches = items
    if not isinstance(patches, list):
        raise ValueError("patches 格式应为列表或 {bundle: {keep:[...]}}")
    out, seen = [], set()
    for p in patches:
        if not isinstance(p, dict):
            continue
        bundle = str(p.get("bundle") or p.get("key") or "").strip()
        if not bundle:
            raise ValueError("补丁缺少 bundle / key")
        if bundle in seen:
            raise ValueError("同一批补丁里重复的包：" + bundle)
        seen.add(bundle)
        out.append({"bundle": bundle, "key": p.get("key"),
                    "keep": _normalize_keep(p.get("keep")),
                    "note": str(p.get("note") or "")})
    if not out:
        raise ValueError("没有可应用的预制体补丁")
    return out


def apply_bundle_patches(hdog: str, patches, manifest_path: str,
                         backup_path: str | None = None, plan_path: str | None = None,
                         log=print) -> dict:
    """把预制体子格补丁写入 hdog 对应资源块，同步 plan.json 并记录清单。"""
    _load_unitypy()
    patches = _clean_bundle_patches(patches)
    if not os.path.isfile(hdog):
        raise FileNotFoundError("找不到 hdog：" + hdog)
    info = parse_hdog(hdog)
    workdir = tempfile.mkdtemp(prefix="h3vr2_bp_")
    new_blocks, results = {}, []
    try:
        for p in patches:
            bundle = _resolve_bundle_name(info, bundle=p["bundle"], key=p.get("key"))
            blk = _find_bundle_block(info, bundle)
            e = info["entries"][blk]
            log("预制体 %s：块 #%d（footer 名 %r，%d 字节）" % (bundle, blk, e["name"], e["size"]))
            raw = new_blocks.get(blk) if blk in new_blocks else _read_block(hdog, info, blk)
            new_bytes, detail = modify_bundle_grids(
                raw, workdir, p["keep"], expected_name=bundle, log=log)
            new_blocks[blk] = new_bytes
            results.append({
                "bundle": bundle, "key": p.get("key"), "block_index": blk,
                "block_name": e["name"], "bundle_bytes": len(new_bytes),
                "keep": [{k: v for k, v in ki.items() if k not in ("path_id", "cell")}
                         for ki in detail["kept"]],
                "disabled": detail["disabled"],
                "cell_size": detail["cell"],
                "note": p.get("note") or "",
            })
    finally:
        gc.collect()
        _rmtree_retry(workdir)

    backup = _backup_once(hdog, info, backup_path, log)
    old_size = info["size"]
    tmp = hdog + ".new"
    log("重建 HDOG 容器（替换 %d 个块）…" % len(new_blocks))
    try:
        rb = rebuild_hdog_blocks(hdog, info, new_blocks, tmp)
        chk = parse_hdog(tmp)
        if chk["size"] != rb["size"]:
            raise RuntimeError("HDOG 重建校验失败：大小不符")
        for blk, nb in new_blocks.items():
            if chk["entries"][blk]["size"] != len(nb):
                raise RuntimeError("HDOG 重建校验失败：块 #%d 大小不符" % blk)
        # 模拟游戏按 count 条记录读到文件尾
        with open(tmp, "rb") as f:
            f.seek(rb["size"] - 8)
            cnt, foff = struct.unpack("<II", f.read(8))
        if cnt != chk["count"] or foff != chk["footer_off"]:
            raise RuntimeError("HDOG 重建校验失败：文件尾不一致")
        rb["write_mode"] = _replace_keep_links(tmp, hdog, log=log)
    finally:
        if os.path.isfile(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    new_sha = _sha256_file(hdog)
    new_size = os.path.getsize(hdog)
    sync_plan_json(hdog, plan_path, log=log)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    mf = load_manifest(manifest_path)
    mf.update({
        "tool": TOOL_VERSION,
        "hdog": os.path.abspath(hdog),
        "backup": os.path.abspath(backup),
        "patched_at": now,
        "original_size": mf.get("original_size") or old_size,
        "patched_size": new_size,
        "write_mode": rb.get("write_mode"),
        "hdog_sha256": new_sha,
    })
    mf.setdefault("overrides", {})
    mf.setdefault("applied", {})
    mf.setdefault("missing", [])
    mf.setdefault("bundle_patches", [])
    mf.setdefault("history", [])
    for r in results:
        bp = [x for x in mf["bundle_patches"]
              if isinstance(x, dict) and x.get("bundle") != r["bundle"]]
        bp.append(dict(r, at=now))
        mf["bundle_patches"] = bp
        mf["history"].append({
            "at": now,
            "change": "预制体 %s 子格：%s" % (
                r["bundle"], "；".join("%s %d×%d" % (k["name"], k["size"][0], k["size"][1])
                                      for k in r["keep"]))})
    save_manifest(manifest_path, mf)
    log("完成：已写入 %s（%.0f MB），清单：%s" % (hdog, new_size / 1e6, manifest_path))
    return mf


# ---------------------------------------------------------------- UnityPy 读取 / 修改

def _rmtree_retry(path: str, tries: int = 3) -> bool:
    """删除临时目录；Windows 上句柄未释放时会失败，重试几次。"""
    for _ in range(tries):
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.exists(path):
            return True
        time.sleep(0.2)
    return False


def _load_unitypy():
    try:
        import UnityPy
        return UnityPy
    except ImportError:
        raise RuntimeError(
            "缺少 UnityPy。请先安装：\n"
            "    py -3.10 -m pip install UnityPy\n"
            "（主程序本身不需要它，只有修改游戏数据 / 生成物品表时才需要。）")


def _script_classes(env):
    scripts = {}
    for ob in env.objects:
        if ob.type.name == "MonoScript":
            try:
                scripts[ob.path_id] = ob.read_typetree().get("m_ClassName") or "?"
            except Exception:
                scripts[ob.path_id] = "ERR"
    return scripts


def _collect(env):
    """返回 (storable_items, by_key)：每个 ItemDef 关联其 ItemStorableDef 对象。"""
    objs = list(env.objects)
    scripts = _script_classes(env)
    byid = {o.path_id: o for o in objs}
    tts, cls = {}, {}
    for ob in objs:
        if ob.type.name != "MonoBehaviour":
            continue
        try:
            tt = ob.read_typetree()
        except Exception:
            continue
        tts[ob.path_id] = tt
        cls[ob.path_id] = scripts.get((tt.get("m_Script") or {}).get("m_PathID"), "?")
    items = []
    for pid, c in cls.items():
        if c != "ItemDef":
            continue
        tt = tts[pid]
        props = {}
        for x in tt.get("_propertiesList", []):
            q = x.get("m_PathID")
            cq = cls.get(q)
            if cq:
                props[cq] = (q, tts[q])
        sp = props.get("ItemSpawnerDef", (None, {}))[1] or {}
        st = props.get("ItemStorableDef")
        if not st:
            continue
        st_pid, st_tt = st
        key = (sp.get("_spriteRef") or {}).get("_subAssetName") or tt.get("m_Name") or ""
        items.append({
            "key": key,
            "name": sp.get("_itemName") or tt.get("m_Name") or "",
            "def_name": tt.get("m_Name") or "",
            "ref": (tt.get("RefId") or {}).get("_refId") or "",
            "def_path_id": pid,
            "storable_path_id": st_pid,
            "storable": {k: st_tt.get(k) for k in FIELDS},
            "_obj": byid.get(st_pid),
        })
    return items


def scan_source(src: str, workdir: str | None = None, log=print) -> list[dict]:
    """扫描 hdog / zip / 已解出的 _root_bundle，返回所有物品的静态属性。"""
    UnityPy = _load_unitypy()
    created = []
    env = None
    items = None
    try:
        if os.path.isfile(src) and src.lower().endswith(".zip"):
            import zipfile
            if workdir:
                temp_dir = workdir
            else:
                temp_dir = tempfile.mkdtemp(prefix="h3vr2_patch_")
                created.append(temp_dir)
            os.makedirs(temp_dir, exist_ok=True)
            with zipfile.ZipFile(src) as z:
                cand = [n for n in z.namelist() if n.lower().endswith("footlong.base.hdog")]
                if not cand:
                    raise RuntimeError("zip 内未找到 footlong.base.hdog")
                hp = os.path.join(temp_dir, "footlong.base.hdog")
                log("从 zip 解出 hdog（%.0f MB）…" % (z.getinfo(cand[0]).file_size / 1e6))
                with z.open(cand[0]) as s, open(hp, "wb") as d:
                    while True:
                        b = s.read(1 << 22)
                        if not b:
                            break
                        d.write(b)
            src = hp
        if os.path.isfile(src) and src.lower().endswith(".hdog"):
            if workdir:
                bd = workdir
            else:
                bd = tempfile.mkdtemp(prefix="h3vr2_patch_")
                created.append(bd)
            root, _ = extract_block0(src, bd)
        else:
            root = src
        if not os.path.isfile(root):
            raise RuntimeError("找不到输入文件：" + str(src))
        log("UnityPy 解析根包：" + root)
        env = UnityPy.load(root)
        items = _collect(env)
        out = []
        for it in items:
            out.append({k: v for k, v in it.items() if k != "_obj"})
        log("解析到 %d 个带 ItemStorableDef 的物品" % len(out))
        return out
    finally:
        # Windows 下文件句柄未释放会导致 rmtree 静默失败：先断开引用再回收
        env = None
        items = None
        gc.collect()
        for d in created:
            _rmtree_retry(d)


def _clean_overrides(overrides: dict) -> dict:
    out = {}
    for key, ov in (overrides or {}).items():
        if not isinstance(ov, dict):
            continue
        clean = {}
        gs = ov.get("gridSize")
        if isinstance(gs, (list, tuple)) and len(gs) == 2:
            try:
                w, h = int(gs[0]), int(gs[1])
                if 1 <= w <= 32 and 1 <= h <= 32:
                    clean["gridSize"] = [w, h]
            except Exception:
                pass
        for k in ("pocketSize", "allowPocket", "allowHarness", "allowSpawnLock"):
            v = ov.get(k)
            if v is None or v == "":
                continue
            try:
                iv = int(v)
            except Exception:
                continue
            if k == "pocketSize" and 0 <= iv <= 3:
                clean[k] = iv
            elif k != "pocketSize" and iv in (0, 1):
                clean[k] = iv
        if clean:
            out[str(key)] = clean
    return out


def apply_overrides(hdog: str, overrides: dict, manifest_path: str,
                    backup_path: str | None = None, plan_path: str | None = None,
                    log=print) -> dict:
    """把 overrides 写入 hdog 第 0 块根包的 ItemStorableDef，并备份 + 记录清单。"""
    UnityPy = _load_unitypy()
    overrides = _clean_overrides(overrides)
    if not overrides:
        raise ValueError("没有可应用的覆盖项")
    if not os.path.isfile(hdog):
        raise FileNotFoundError("找不到 hdog：" + hdog)
    info = parse_hdog(hdog)
    workdir = tempfile.mkdtemp(prefix="h3vr2_patch_")
    atexit.register(shutil.rmtree, workdir, True)
    root, _ = extract_block0(hdog, workdir)
    env = UnityPy.load(root)
    items = _collect(env)
    by_key = {}
    for it in items:
        for k in (it["key"], it["def_name"], it["name"]):
            if k and k not in by_key:
                by_key[k] = it
    applied, missing = {}, []
    for key, ov in overrides.items():
        it = by_key.get(key)
        if not it:
            missing.append(key)
            continue
        obj = it["_obj"]
        tt = obj.read_typetree()
        before = {k: (dict(tt.get(k)) if isinstance(tt.get(k), dict) else tt.get(k))
                  for k in FIELDS}
        if "gridSize" in ov:
            tt["gridSize"] = {"x": ov["gridSize"][0], "y": ov["gridSize"][1]}
        for k in ("pocketSize", "allowPocket", "allowHarness", "allowSpawnLock"):
            if k in ov:
                tt[k] = ov[k]
        obj.save_typetree(tt)
        after = {k: (dict(tt.get(k)) if isinstance(tt.get(k), dict) else tt.get(k))
                 for k in FIELDS}
        applied[key] = {"name": it["name"], "before": before, "after": after}
    if not applied:
        raise RuntimeError("覆盖项里的 key 在游戏资源里都找不到：" + ", ".join(missing[:10]))
    log("已修改 %d 件物品的 ItemStorableDef%s" % (
        len(applied), ("，未找到 %d 件：%s" % (len(missing), ", ".join(missing[:8])))
        if missing else ""))
    log("重存根包…")
    new_bundle = env.file.save()
    if not isinstance(new_bundle, (bytes, bytearray)):
        raise RuntimeError("UnityPy 重存根包失败")
    new_bundle = bytes(new_bundle)
    # 重新加载校验修改值
    check_path = os.path.join(workdir, "_patched_check")
    with open(check_path, "wb") as f:
        f.write(new_bundle)
    env2 = UnityPy.load(check_path)
    check_by_key = {}
    for it in _collect(env2):
        for k in (it["key"], it["def_name"], it["name"]):
            if k and k not in check_by_key:
                check_by_key[k] = it["storable"]
    for key, a in applied.items():
        got = check_by_key.get(key)
        if not got:
            raise RuntimeError("重存校验失败：找不到 " + key)
        if got.get("gridSize") != a["after"].get("gridSize"):
            raise RuntimeError("重存校验失败：%s 的 gridSize 未生效" % key)
        for k in ("pocketSize", "allowPocket", "allowHarness", "allowSpawnLock"):
            if k in overrides[key] and got.get(k) != overrides[key][k]:
                raise RuntimeError("重存校验失败：%s 的 %s 未生效" % (key, k))
    log("重存校验通过（根包 %.1f MB → %.1f MB）" % (
        info["entries"][0]["size"] / 1e6, len(new_bundle) / 1e6))
    # 根包已在内存里，临时目录用不到了；先释放句柄再删
    env = env2 = items = check_by_key = None
    gc.collect()
    _rmtree_retry(workdir)

    # 备份原 hdog（只保留第一次的原始备份）
    backup = _backup_once(hdog, info, backup_path, log=log)
    old_size = info["size"]
    tmp = hdog + ".new"
    log("重建 HDOG 容器并写入新根包…")
    try:
        rb = rebuild_hdog(hdog, info, new_bundle, tmp)
        # 重新解析新文件确认块表完整
        chk = parse_hdog(tmp)
        if chk["entries"][0]["size"] != len(new_bundle):
            raise RuntimeError("HDOG 重建校验失败：第 0 块大小不符")
        rb["write_mode"] = _replace_keep_links(tmp, hdog, log=log)
    finally:
        if os.path.isfile(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    new_sha = _sha256_file(hdog)
    new_size = os.path.getsize(hdog)
    sync_plan_json(hdog, plan_path, log=log)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    manifest = load_manifest(manifest_path)
    prev_ov = manifest.get("overrides") if isinstance(manifest.get("overrides"), dict) else {}
    prev_ap = manifest.get("applied") if isinstance(manifest.get("applied"), dict) else {}
    prev_ov.update(overrides)
    prev_ap.update(applied)
    manifest.update({
        "tool": TOOL_VERSION,
        "hdog": os.path.abspath(hdog),
        "backup": os.path.abspath(backup),
        "patched_at": now,
        "original_size": manifest.get("original_size") or old_size,
        "patched_size": new_size,
        "write_mode": rb.get("write_mode"),
        "bundle_sha256": hashlib.sha256(new_bundle).hexdigest(),
        "hdog_sha256": new_sha,
        "overrides": prev_ov,
        "applied": prev_ap,
        "missing": missing,
    })
    manifest.setdefault("bundle_patches", [])
    manifest.setdefault("history", []).append({
        "at": now, "change": "ItemStorableDef 覆盖 %d 件：%s" % (
            len(applied), ", ".join(list(applied.keys())[:8]))})
    save_manifest(manifest_path, manifest)
    log("完成：已写入 %s（%.0f MB），清单：%s" % (hdog, new_size / 1e6, manifest_path))
    return manifest


def restore_hdog(manifest_path: str, hdog: str | None = None,
                 backup_path: str | None = None, plan_path: str | None = None,
                 log=print) -> dict:
    """用原始备份还原 hdog（备份不存在时按清单里的 before 值反向重写 ItemStorableDef）。"""
    with open(manifest_path, "r", encoding="utf-8") as f:
        mf = json.load(f)
    target = hdog or mf.get("hdog")
    backup = backup_path or mf.get("backup")
    if not target:
        raise ValueError("清单里没有 hdog 路径")
    if backup and os.path.isfile(backup):
        tmp = target + ".restore_tmp"
        log("从备份还原：%s → %s" % (backup, target))
        shutil.copy2(backup, tmp)
        if os.path.getsize(tmp) != os.path.getsize(backup):
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise RuntimeError("还原失败：临时文件大小与备份不一致，原文件未改动")
        _replace_keep_links(tmp, target, log=log)
        new_sha = _sha256_file(target)
        new_size = os.path.getsize(target)
        log("已还原（%.0f MB）" % (new_size / 1e6))
        sync_plan_json(target, plan_path, log=log)
        mf2 = load_manifest(manifest_path)
        if mf2:
            now = time.strftime("%Y-%m-%d %H:%M:%S")
            mf2.update({"tool": TOOL_VERSION, "patched_at": now, "restored_at": now,
                        "patched_size": new_size, "hdog_sha256": new_sha,
                        "overrides": {}, "applied": {}, "bundle_patches": []})
            mf2.setdefault("history", []).append({"at": now, "change": "从原始备份还原 hdog"})
            save_manifest(manifest_path, mf2)
        return {"ok": True, "method": "backup", "hdog": target,
                "sha256": new_sha, "size": new_size}
    if mf.get("bundle_patches"):
        raise RuntimeError("缺少原始备份，无法自动还原预制体子格补丁；"
                           "请重新获取原始 hdog（或 Steam 校验文件）")
    # 没有备份：按清单 before 值反向打补丁
    log("未找到原始备份，按清单原始值反向重写…")
    orig = {}
    for key, a in (mf.get("applied") or {}).items():
        b = a.get("before") or {}
        gs = b.get("gridSize") or {}
        ov = {"gridSize": [gs.get("x", 1), gs.get("y", 1)]}
        for k in ("pocketSize", "allowPocket", "allowHarness", "allowSpawnLock"):
            if k in b:
                ov[k] = b[k]
        orig[key] = ov
    tmp_manifest = manifest_path + ".restore_manifest.json"
    try:
        apply_overrides(target, orig, tmp_manifest,
                        backup_path=backup or (target + ".h3vr2orig.bak"),
                        plan_path=plan_path, log=log)
    finally:
        if os.path.isfile(tmp_manifest):
            try:
                os.remove(tmp_manifest)
            except OSError:
                pass
    return {"ok": True, "method": "reverse_patch", "hdog": target}


def main():
    ap = argparse.ArgumentParser(
        description="H3VR2 游戏数据补丁器（ItemStorableDef / 容器预制体子格）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan", help="扫描物品静态属性")
    p_scan.add_argument("src", help="hdog / zip / _root_bundle")
    p_scan.add_argument("-o", "--out", default="items_attrs.json")
    p_scan.add_argument("--workdir", default=None)

    p_apply = sub.add_parser("apply", help="应用属性覆盖到 hdog")
    p_apply.add_argument("hdog")
    p_apply.add_argument("--overrides", required=True, help="覆盖 JSON 文件")
    p_apply.add_argument("--manifest", default="game_patch_manifest.json")
    p_apply.add_argument("--backup", default=None)
    p_apply.add_argument("--plan", default=None)

    p_insp = sub.add_parser("inspect-bundle", help="查看物品预制体的 GridStorage 子格布局")
    p_insp.add_argument("hdog")
    p_insp.add_argument("--bundle", default=None,
                        help="预制体包名（如 footlong.base_DumpPouch_Large_Camo）")
    p_insp.add_argument("--key", default=None, help="物品 AssetKey（自动找 footlong.base_<key>）")
    p_insp.add_argument("-o", "--out", default=None)

    p_bp = sub.add_parser("apply-bundles", help="应用预制体子格补丁到 hdog")
    p_bp.add_argument("hdog")
    p_bp.add_argument("--patches", required=True, help="预制体补丁 JSON 文件")
    p_bp.add_argument("--manifest", default="game_patch_manifest.json")
    p_bp.add_argument("--backup", default=None)
    p_bp.add_argument("--plan", default=None)

    p_status = sub.add_parser("status", help="查看补丁清单状态")
    p_status.add_argument("--manifest", default="game_patch_manifest.json")

    p_restore = sub.add_parser("restore", help="还原原始 hdog")
    p_restore.add_argument("hdog", nargs="?", default=None)
    p_restore.add_argument("--manifest", default="game_patch_manifest.json")
    p_restore.add_argument("--backup", default=None)
    p_restore.add_argument("--plan", default=None)

    a = ap.parse_args()
    if a.cmd == "scan":
        items = scan_source(a.src, a.workdir)
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
        print("已写出：" + a.out)
    elif a.cmd == "apply":
        with open(a.overrides, "r", encoding="utf-8") as f:
            ov = json.load(f)
        if isinstance(ov, dict) and isinstance(ov.get("item_overrides"), dict):
            ov = ov["item_overrides"]
        apply_overrides(a.hdog, ov, a.manifest, a.backup, plan_path=a.plan)
    elif a.cmd == "inspect-bundle":
        res = inspect_bundle(a.hdog, bundle=a.bundle, key=a.key)
        if a.out:
            with open(a.out, "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False, indent=1)
            print("已写出：" + a.out)
        else:
            print(json.dumps(res, ensure_ascii=True, indent=1))
    elif a.cmd == "apply-bundles":
        with open(a.patches, "r", encoding="utf-8") as f:
            patches = json.load(f)
        apply_bundle_patches(a.hdog, patches, a.manifest, backup_path=a.backup,
                             plan_path=a.plan)
    elif a.cmd == "status":
        if not os.path.isfile(a.manifest):
            print("尚无补丁清单：" + a.manifest)
            return
        with open(a.manifest, "r", encoding="utf-8") as f:
            mf = json.load(f)
        print("补丁时间：", mf.get("patched_at"))
        print("目标 hdog：", mf.get("hdog"), "存在" if os.path.isfile(mf.get("hdog") or "") else "不存在")
        print("原始备份：", mf.get("backup"), "存在" if os.path.isfile(mf.get("backup") or "") else "不存在")
        if mf.get("hdog_sha256"):
            print("hdog sha256：", mf.get("hdog_sha256"), "大小", mf.get("patched_size"))
        print("已应用 %d 件 ItemStorableDef：" % len(mf.get("applied") or {}))
        for k, a in (mf.get("applied") or {}).items():
            print("  %-32s %s → %s" % (k, a.get("before"), a.get("after")))
        bps = mf.get("bundle_patches") or []
        print("已应用 %d 个预制体子格补丁：" % len(bps))
        for bp in bps:
            keep = "；".join("%s %d×%d" % (k.get("name"), (k.get("size") or [0, 0])[0],
                                            (k.get("size") or [0, 0])[1])
                            for k in bp.get("keep") or [])
            print("  %-46s %s（块 #%s）" % (bp.get("bundle"), keep, bp.get("block_index")))
        if mf.get("restored_at"):
            print("最近还原时间：", mf.get("restored_at"))
    elif a.cmd == "restore":
        restore_hdog(a.manifest, a.hdog, a.backup, plan_path=a.plan)


if __name__ == "__main__":
    main()
