# 附带工具说明

主程序 `h3vr2_save_editor.py` 本身**零第三方依赖**。`tools/` 下的两个进阶工具要读写游戏资源文件，
需要 Python 3.10+ 与 **UnityPy**：

```bat
py -3.10 -m pip install UnityPy
```

| 工具 | 作用 | 什么时候用 |
|---|---|---|
| `item_catalog_builder.py` | 从安装包 / hdog 读取物品定义，增量更新 `items_catalog.json` | 游戏更新、加入新枪新物件，主程序物品表里还没有时 |
| `game_storable_patcher.py` | 改 `footlong.base.hdog` 里物品的静态属性（占格 / 口袋档位 / 允许项） | 想让属性修改对**以后新获得的物品**也生效时（界面「物品属性 / 批量 → 游戏数据补丁…」会自动调用它） |

两个工具都只读取 / 修改你本地的游戏资源文件，不联网、不上传任何数据。

---

## 一、物品表生成器（item_catalog_builder.py）

从你手里的**游戏安装包 / 资源文件**里读取物品定义，生成或增量更新
存档修改器用的 `items_catalog.json`。当游戏更新、加入新枪新物件时，用它就能让
修改器识别并编辑新物品，不必等作者手动更新。

### 它解决什么问题

存档修改器的「商店编辑 / 仓库编辑」靠 `items_catalog.json` 列出可选物品。
游戏一更新，新物品不在表里就选不到。本工具直接从游戏资源里把物品定义读出来：

1. 找到资源包 `footlong.base.hdog`（在安装包里，或已装好的游戏数据目录）。
2. 读 HDOG 容器索引，取出第 0 块 Unity 根包（约 27–43 MB，无需解包整个 2.5 GB）。
3. 用 UnityPy 解析 `ItemSpawnerDef`，得到物品名、类型、分类文件夹、AssetKey。
4. 扫描根包内的 `extref://` 字符串，拿到每个物品在存档里**真实使用的引用**
   （注意有的物品在 `/Item/` 命名空间，不能一律套同一个前缀）。
5. 与现有 `items_catalog.json` 合并：已有物品保留原样（含真机验证过的引用），
   只追加新物品。

### 用法

命令行：

```bat
:: 增量更新：从安装包读取新物品，合并进现有表
py -3.10 tools\item_catalog_builder.py "你的安装包.zip" ^
    --merge "items_catalog.json" -o "items_catalog_new.json"

:: 也可以直接喂 hdog 文件或已解出的 _root_bundle（后者最快）
py -3.10 tools\item_catalog_builder.py "footlong.base.hdog" --merge "items_catalog.json"
py -3.10 tools\item_catalog_builder.py "_root_bundle" --merge "items_catalog.json"

:: 图形界面
py -3.10 tools\item_catalog_builder.py --gui
```

图形界面里依次选择「输入文件」「要合并的现有表（可留空表示从零生成）」「输出文件」，
点「生成物品表」即可，日志框会列出新增了哪些物品。

生成后，把输出的 json 覆盖掉修改器目录里的 `items_catalog.json`，重启修改器即可
在选择物品的弹窗里看到新物品。

### 参数说明

| 参数 | 含义 |
|---|---|
| `src` | 输入：`.zip` 安装包 / `footlong.base.hdog` / 已解出的 `_root_bundle` |
| `--merge` | 现有 `items_catalog.json` 路径；提供则只追加新物品，不改动已验证条目 |
| `-o` / `--out` | 输出 json 路径，默认 `items_catalog_new.json` |
| `--workdir` | 解包临时目录，默认在输入文件同目录的 `_catalog_work/` |
| `--gui` | 启动图形界面 |

### 输出字段

每个物品条目与修改器现有格式一致：`key`（AssetKey）、`en` / `zh`（中英文名）、
`type`（物品类型码）、`hidden`、`category`、`folders`、`ref`（真实引用）、
`ref_alt`、`verified`。如果资源本身是中文版，`_itemName` 会直接作为 `zh`。

### 限制

- 只能读取**资源里已定义的物品**。游戏更新后若新物品不在 ItemSpawnerDef 里，
  工具也读不到。
- `verified` 只表示引用在资源中被扫描到，不等于真机存档已验证；写入前请自行备份存档。
- 本工具不会修改游戏本体，只读取资源文件。

### 校验记录（v0.5.0）

对 12.12 机翻汉化版（`h3vr2机翻汉化12.12.zip`）与直接喂其 `footlong.base.hdog` 各跑一遍，
两者输出一致（681 个 ItemSpawnerDef / 3448 条 extref）；与旧表合并后 684 → **720 条**
（新增 36 件：USGI 30 发弹匣等 9 个弹匣、`Adapter_PistolRail*` 3 件、刺刀 2 件、
`PCG_Dstr_*` 6 件、装饰物等），705 条引用已验证。同时修复了 `/Props`、`/Cosmetics`
分类缺失（旧条目空分类会回填）与从 zip 解出的临时 hdog 未删除的问题。

---

## 二、游戏数据补丁器（game_storable_patcher.py）

物品的**静态属性**不在存档里，而在 `footlong.base.hdog` 第 0 块 Unity 根包的
`ItemStorableDef` 中（由 `ItemDef._propertiesList` 关联）：

| 字段 | 含义 | 取值 |
|---|---|---|
| `gridSize {x, y}` | 物品固有占格 | 1–32 |
| `pocketSize` | 可放入口袋的尺寸档 | 0 极小（弹匣类）/ 1 小（手枪 / 中型）/ 2 大（步枪 / 大型）/ 3 背包级 |
| `allowPocket` | 是否允许放口袋 | 0 / 1 |
| `allowHarness` | 是否允许挂载 | 0 / 1 |
| `allowSpawnLock` | 是否允许生成锁定 | 0 / 1 |

### 原理

HDOG 是「`HDOG\0` 头 + gzip 清单 + 第 0 块未压缩 UnityFS 根包（约 43 MB）+ 其余资源块」的容器，
块表在文件尾（每块含绝对偏移）。补丁流程：解析块表 → 取出第 0 块 → UnityPy 读
`ItemStorableDef` 改值 → 重存根包（43 MB → 约 57 MB）并回读校验 → 备份原 hdog →
重建容器（写新根包并平移后续块偏移、重写文件尾）→ 原子替换 → 写补丁清单。

### 用法

```bat
:: 扫描全部物品的静态属性（输出 key / name / ref / storable 字段）
py -3.10 tools\game_storable_patcher.py scan "footlong.base.hdog" -o items_attrs.json
py -3.10 tools\game_storable_patcher.py scan "你的安装包.zip" -o items_attrs.json

:: 应用覆盖（先退出游戏！）
py -3.10 tools\game_storable_patcher.py apply "footlong.base.hdog" ^
    --overrides overrides.json --manifest game_patch_manifest.json

:: 查看补丁状态 / 还原原始 hdog
py -3.10 tools\game_storable_patcher.py status  --manifest game_patch_manifest.json
py -3.10 tools\game_storable_patcher.py restore "footlong.base.hdog" --manifest game_patch_manifest.json
```

`overrides.json` 格式（键为物品 AssetKey，缺省字段不改；也接受带 `item_overrides` 键的
`presets.json` 片段）：

```json
{
  "M4A1": {"gridSize": [1, 2], "pocketSize": 1},
  "AK74": {"gridSize": [1, 2], "pocketSize": 0}
}
```

| 参数 | 含义 |
|---|---|
| `scan <src> -o out.json` | 扫描 hdog / zip / `_root_bundle`，输出每个物品的静态属性 |
| `apply <hdog> --overrides x.json [--manifest m.json] [--backup path]` | 应用覆盖并重写 hdog |
| `status [--manifest m.json]` | 显示补丁时间、目标 / 备份是否存在、每件物品 before → after |
| `restore [hdog] [--manifest m.json] [--backup path]` | 用备份还原；备份不存在时按清单 before 值反向重写 |

### 备份与还原

- 首次 `apply` 会把原 hdog 复制为 `footlong.base.hdog.h3vr2orig.bak`（同目录，约 2.9 GB），
  之后再次 apply 不会覆盖这份原始备份。
- 清单 `game_patch_manifest.json` 记录 hdog 路径、备份路径、大小、根包 sha256、
  overrides 与每件物品的 before / after；`restore` 只依赖它。
- 还原优先用备份复制（先校验临时文件大小再替换）；备份丢了就按 before 反向重写。
- 界面入口：「物品属性 / 批量 → 游戏数据补丁…」，自动探测 Venture 的 `gamesDirectory`
  下的 `footlong.base.hdog`，可浏览手选。

### 限制与注意

- **打补丁前必须退出游戏**（Venture 进程占用 hdog 时替换会失败，原文件不受影响）。
- 重存后的根包比原来大（约 +14 MB），HDOG 其余块整体后移，已验证游戏可正常解析；
  但改过 hdog 在游戏内的实际表现仍建议自行确认，异常时先 `restore`。
- 覆盖按 AssetKey 匹配（也接受物品定义名 / 显示名）；找不到的 key 会列在 `missing` 里。
- 本工具只修改游戏资源里的物品属性，不改 APK / OBB，也不绕过任何授权或内购。
- 实测记录（2026-12-17，2.9 GB 真实 hdog）：apply（M4A1 / AK74 → 1×2 与口袋档）→
  重新扫描校验 → restore → sha256 与原文件逐字节一致，耗时约 24 秒。
