# -*- coding: utf-8 -*-
"""H3VR2 游戏数据补丁器（物品静态属性 ItemStorableDef）  v1.0
=====================================================================
用途：修改游戏资源里物品的「静态属性」，这些属性不在存档里，只存在于
`footlong.base.hdog` 第 0 块（Unity 根包）的 ItemStorableDef 中：
  - gridSize {x, y}        物品固有占格
  - pocketSize 0..3        可放入口袋的尺寸档（0 极小/弹匣，1 小/手枪，2 大/步枪，3 背包级）
  - allowPocket 0/1        是否允许放入口袋
  - allowHarness 0/1       是否允许挂载
  - allowSpawnLock 0/1     是否允许生成锁定

原理：HDOG 是「gzip 清单 + 第 0 块未压缩 UnityFS 根包 + 其它资源块」的容器，
块表在文件尾（含每个块的绝对偏移）。用 UnityPy 改 ItemStorableDef 后重存根包，
再把新根包写回第 0 块并平移后续块偏移、重写文件尾。

依赖：Python 3.10+ 与 UnityPy（仅本工具需要，主程序零依赖）：
  py -3.10 -m pip install UnityPy

用法：
  py -3.10 game_storable_patcher.py scan    <hdog|_root_bundle> -o items_attrs.json
  py -3.10 game_storable_patcher.py apply   <footlong.base.hdog> --overrides overrides.json \
        [--manifest game_patch_manifest.json] [--backup footlong.base.hdog.h3vr2orig.bak]
  py -3.10 game_storable_patcher.py status  [--manifest game_patch_manifest.json]
  py -3.10 game_storable_patcher.py restore <footlong.base.hdog> --manifest game_patch_manifest.json \
        [--backup ...]

overrides.json 格式：{AssetKey: {gridSize:[w,h], pocketSize:0..3, allowPocket:0/1,
                                allowHarness:0/1, allowSpawnLock:0/1}}，缺省字段不改。
本工具只读取/修改游戏资源文件，不修改存档；打补丁前强制备份原 hdog，可一键还原。
=====================================================================
"""
from __future__ import annotations

import argparse
import atexit
import gc
import hashlib
import json
import os
import shutil
import struct
import sys
import tempfile
import time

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
    if not entries:
        raise ValueError("HDOG 容器内没有数据块")
    return {"size": size, "count": count, "footer_off": footer_off,
            "start": start, "mlen": mlen, "entries": entries}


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


def rebuild_hdog(src: str, info: dict, new_block0: bytes, dst_tmp: str) -> dict:
    """用 new_block0 替换第 0 块，平移后续块偏移并重写文件尾，输出到 dst_tmp。"""
    entries = info["entries"]
    e0 = entries[0]
    with open(src, "rb") as fin, open(dst_tmp, "wb") as fout:
        prefix = fin.read(e0["off"])
        if len(prefix) != e0["off"]:
            raise IOError("读取 HDOG 前缀失败")
        fout.write(prefix)
        new_entries = [dict(e0, off=e0["off"], size=len(new_block0))]
        fout.write(new_block0)
        cursor = e0["off"] + len(new_block0)
        for e in entries[1:]:
            fin.seek(e["off"])
            left = e["size"]
            while left > 0:
                chunk = fin.read(min(1 << 22, left))
                if not chunk:
                    raise IOError("读取块 %s 时意外到达文件尾" % e["name"])
                fout.write(chunk)
                left -= len(chunk)
            new_entries.append(dict(e, off=cursor))
            cursor += e["size"]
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
        fout.write(struct.pack("<II", len(new_entries) + 1, footer_off))
    return {"footer_off": footer_off, "size": os.path.getsize(dst_tmp),
            "entries": len(new_entries)}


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
                    backup_path: str | None = None, log=print) -> dict:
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
    backup = backup_path or (hdog + ".h3vr2orig.bak")
    if not os.path.isfile(backup):
        log("备份原 hdog → %s（约 %.1f GB）…" % (backup, info["size"] / 1e9))
        shutil.copy2(hdog, backup)
    else:
        log("已有原始备份，保留不覆盖：" + backup)
    old_size = info["size"]
    tmp = hdog + ".new"
    log("重建 HDOG 容器并写入新根包…")
    try:
        rb = rebuild_hdog(hdog, info, new_bundle, tmp)
        # 重新解析新文件确认块表完整
        chk = parse_hdog(tmp)
        if chk["entries"][0]["size"] != len(new_bundle):
            raise RuntimeError("HDOG 重建校验失败：第 0 块大小不符")
        os.replace(tmp, hdog)
    finally:
        if os.path.isfile(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    manifest = {
        "tool": "game_storable_patcher v1.0",
        "hdog": os.path.abspath(hdog),
        "backup": os.path.abspath(backup),
        "patched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "original_size": old_size,
        "patched_size": rb["size"],
        "bundle_sha256": hashlib.sha256(new_bundle).hexdigest(),
        "overrides": overrides,
        "applied": applied,
        "missing": missing,
    }
    os.makedirs(os.path.dirname(os.path.abspath(manifest_path)), exist_ok=True)
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    log("完成：已写入 %s（%.0f MB），清单：%s" % (hdog, rb["size"] / 1e6, manifest_path))
    return manifest


def restore_hdog(manifest_path: str, hdog: str | None = None,
                 backup_path: str | None = None, log=print) -> dict:
    """用原始备份还原 hdog（备份不存在时按清单里的 before 值反向重写）。"""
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
        os.replace(tmp, target)
        log("已还原（%.0f MB）" % (os.path.getsize(target) / 1e6))
        return {"ok": True, "method": "backup", "hdog": target}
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
        apply_overrides(target, orig, tmp_manifest, backup_path=backup or (target + ".h3vr2orig.bak"),
                        log=log)
    finally:
        if os.path.isfile(tmp_manifest):
            try:
                os.remove(tmp_manifest)
            except OSError:
                pass
    return {"ok": True, "method": "reverse_patch", "hdog": target}


def main():
    ap = argparse.ArgumentParser(description="H3VR2 游戏数据补丁器（ItemStorableDef）")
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

    p_status = sub.add_parser("status", help="查看补丁清单状态")
    p_status.add_argument("--manifest", default="game_patch_manifest.json")

    p_restore = sub.add_parser("restore", help="还原原始 hdog")
    p_restore.add_argument("hdog", nargs="?", default=None)
    p_restore.add_argument("--manifest", default="game_patch_manifest.json")
    p_restore.add_argument("--backup", default=None)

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
        apply_overrides(a.hdog, ov, a.manifest, a.backup)
    elif a.cmd == "status":
        if not os.path.isfile(a.manifest):
            print("尚无补丁清单：" + a.manifest)
            return
        with open(a.manifest, "r", encoding="utf-8") as f:
            mf = json.load(f)
        print("补丁时间：", mf.get("patched_at"))
        print("目标 hdog：", mf.get("hdog"), "存在" if os.path.isfile(mf.get("hdog") or "") else "不存在")
        print("原始备份：", mf.get("backup"), "存在" if os.path.isfile(mf.get("backup") or "") else "不存在")
        print("已应用 %d 件：" % len(mf.get("applied") or {}))
        for k, a in (mf.get("applied") or {}).items():
            print("  %-32s %s → %s" % (k, a.get("before"), a.get("after")))
    elif a.cmd == "restore":
        restore_hdog(a.manifest, a.hdog, a.backup)


if __name__ == "__main__":
    main()
