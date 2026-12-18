# 附带工具说明

主程序 `h3vr2_save_editor.py` 本身**零第三方依赖**。`tools/` 下的两个进阶工具要读写游戏资源文件，
需要 Python 3.10+ 与 **UnityPy**：

```bat
py -3.10 -m pip install UnityPy
```

| 工具 | 作用 | 什么时候用 |
|---|---|---|
| `item_catalog_builder.py` | 从安装包 / hdog 读取物品定义，增量更新 `items_catalog.json` | 游戏更新、加入新枪新物件，主程序物品表里还没有时 |
| `game_storable_patcher.py` | 改 `footlong.base.hdog` 里物品的静态属性（占格 / 口袋档位 / 允许项）与容器预制体的内部子格（`GridStorage`） | 想让属性修改对**以后新获得的物品**也生效，或修改背包 / 回收袋 / 口袋内包的内部栏位时（界面「物品属性 / 批量 → 游戏数据补丁…」与「容器与背包 → 预制体栏位修改…」会自动调用它） |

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

## 二、游戏数据补丁器（game_storable_patcher.py，v1.1）

### 2.1 物品静态属性（ItemStorableDef）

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
重建容器（写新根包并平移后续块偏移、重写文件尾）→ 保持硬链接写入 → 同步 `plan.json` → 写补丁清单。

**文件尾格式（v0.6.0 修复）**：`u32 start(5) + u32 mlen` + `(count-1)` 条完整记录
（`u8 名长 + 名 + tag4 + u32 off + u32 size`）+ **最后一条只有 `u8 名长 + 名 + tag4` 的尾记录**
+ 结尾 8 字节 `(count, footer_off)`。缺了尾记录，游戏按 `count` 条读到文件尾会抛
`EndOfStreamException in PackedFile.TryGetFileEntries`（卡载入）。`parse_hdog` 保存 `tail_entry`，
`rebuild_hdog_blocks` 原样写回，重建结果与原文件逐字节一致。

### 用法

```bat
:: 扫描全部物品的静态属性（输出 key / name / ref / storable 字段）
py -3.10 tools\game_storable_patcher.py scan "footlong.base.hdog" -o items_attrs.json
py -3.10 tools\game_storable_patcher.py scan "你的安装包.zip" -o items_attrs.json

:: 应用覆盖（先退出游戏！）
py -3.10 tools\game_storable_patcher.py apply "footlong.base.hdog" ^
    --overrides overrides.json --manifest game_patch_manifest.json

:: 查看某物品预制体的内部子格布局（只读，输出 JSON）
py -3.10 tools\game_storable_patcher.py inspect-bundle "footlong.base.hdog" --key DumpPouch_Large_Camo -o pouch.json
py -3.10 tools\game_storable_patcher.py inspect-bundle "footlong.base.hdog" --bundle footlong.base_SosigBackpack_RifleBagLong

:: 应用预制体子格补丁（先退出游戏！）
py -3.10 tools\game_storable_patcher.py apply-bundles "footlong.base.hdog" ^
    --patches patches.json --manifest game_patch_manifest.json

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

`patches.json` 格式（列表，或 `{包名: {keep: [...]}}`；`bundle` 可换成 `key` = 物品 AssetKey，
自动找 `footlong.base_<key>`）：

```json
[
  {
    "key": "SosigBackpack_RifleBagLong",
    "keep": [
      {"name": "Grid Storage 1", "size": [6, 12], "pos": [0.0, 0.35]},
      {"name": "Grid Storage 2", "size": [6, 12], "pos": [0.0, -0.38]}
    ],
    "note": "步枪包：上下两个 6×12"
  }
]
```

`keep[].name` 是预制体中 `GridStorage` 所在 GameObject 的名字；只保留 `keep` 里列出的子格
并设为 `size`（1~32），其余全部从 `Backpack.storageGrids` 移除并禁用隐藏。
`pos` 可选（单位米，局部坐标 X/Y）；只保留 1 个子格且不写 `pos` 时自动把 X 居中为 0。
`keep` 的顺序就是新的 `storageGrids` 顺序。

| 参数 | 含义 |
|---|---|
| `scan <src> -o out.json` | 扫描 hdog / zip / `_root_bundle`，输出每个物品的静态属性 |
| `apply <hdog> --overrides x.json [--manifest m.json] [--backup path] [--plan plan.json]` | 应用属性覆盖并重写 hdog |
| `inspect-bundle <hdog> (--bundle NAME \| --key KEY) [-o out.json]` | 只读查看预制体的 GridStorage 布局（子格名 / 编号 / 尺寸 / 位置 / 启用 / 是否在 storageGrids） |
| `apply-bundles <hdog> --patches p.json [--manifest m.json] [--backup path] [--plan plan.json]` | 应用预制体子格补丁并重写 hdog |
| `status [--manifest m.json]` | 显示补丁时间、目标 / 备份是否存在、每件物品 before → after、每个预制体补丁保留的子格 |
| `restore [hdog] [--manifest m.json] [--backup path] [--plan plan.json]` | 用备份还原；无备份时按清单 before 反向重写（存在预制体补丁时要求有备份） |

### 2.2 容器预制体子格（GridStorage）

背包 / 回收袋 / 口袋内包的内部栏位定义在 hdog 各自独立的 Unity 资源块里（每个子格是一个
`GridStorage` 组件：`gridSize`、`cellSize`、`gridCollider`、`gridMesh`，子物体上有
`grid outline` / `shadow` 渲染器；`Backpack.storageGrids[]` 列出参与的子格）。

- **块名错位一格**：原版 HDOG 文件尾块表里，名字为 X 的记录指向的数据块其实是下一个包；
  内部包 X 的数据块位于名字为 X 的记录的前一条（`idx-1`）。工具按此定位，并在加载后校验
  块内 `AssetBundle.m_Name == 期望包名`，不一致直接报错，不会改错块。
- 修改内容：保留子格改 `gridSize`、碰撞体 `m_Size`（`cellSize × 宽高`）、网格渲染器
  `m_grid`、`grid outline` 的 `m_boxSize = 格尺寸 + 0.02`、`shadow` 的 `= 格尺寸 + 0.10`、
  Transform 位置；其余子格禁用 `GridStorage` / 碰撞体 / 渲染器并把 GameObject 设为不激活；
  `Backpack.storageGrids` 按 `keep` 顺序重建（被重新启用的旧子格会复用 storageGrids 模板条目）。
- 重存后重新加载校验：保留子格的尺寸 / 启用 / 在 storageGrids 中、storageGrids 顺序、
  其余子格已禁用；随后只替换目标块重建整个 HDOG，保留其它块（包括第 0 块的 ItemStorableDef 补丁）。
- 子格编号：GameObject 名末尾数字（`Grid Storage`=0、`Grid Storage (3)`=3、`Grid Storage 2`=2、
  `GridStorage4`=4）对应存档组件 `gridN` / `GridStorageN`；界面会同步存档里所有该容器实例。
- 实测配方（2026-12-18，真实 2.9 GB hdog，用户实机确认正常）：
  - 大型回收袋 `DumpPouch_Large_Camo`：6 个 1×3 → 只保留 `Grid Storage` 改为 4×8（包 5,280,011 →
    6,562,969 字节）；自身占格另在 ItemStorableDef 改为 `{2,2}`、`pocketSize=0`。
  - 步枪包 `SosigBackpack_RifleBagLong`：5 格（7×2 / 5×2 / 2×2 / 3×2 / 2×2）→ 保留
    `Grid Storage 1` / `2` 均改为 6×12，位置 Y=0.35 / -0.38（包 5,209,293 → 5,801,585 字节）。
  - 存档侧同步：保留子格物品原位优先、放不下的或来自被移除子格的物品迁移到其它保留子格空位，
    物品 3D 坐标按新旧子格中心平移；放不下整体回滚。

### 备份与还原

- 首次 `apply` / `apply-bundles` 会把原 hdog 复制为 `footlong.base.hdog.h3vr2orig.bak`（同目录，
  约 2.9 GB），之后再次应用不会覆盖这份原始备份。
- 清单 `game_patch_manifest.json` 记录 hdog 路径、备份路径、大小、`hdog_sha256`、根包 sha256、
  `overrides` / `applied` 与每个预制体补丁的 `bundle_patches`（块号、保留子格 before / after）、
  `history`；`apply` 与 `apply-bundles` 会合并写入同一份清单，互不覆盖。
- 写入保持 `.obb/local/footlong.base.hdog` 硬链接（链接数 > 1 时原地覆写 + 截断 + fsync），
  并自动同步同目录 `plan.json` 里 `footlong.base.hdog` 的 `sha256` / `size`（找不到则跳过）。
- 还原优先用备份复制（先校验临时文件大小再替换），并同步 `plan.json`、清空当前补丁记录；
  备份丢了且没有预制体补丁时，按 before 反向重写 `ItemStorableDef`。
- 界面入口：「物品属性 / 批量 → 游戏数据补丁…」与「容器与背包 → 预制体栏位修改…」，
  自动探测 Venture 的 `gamesDirectory` 下的 `footlong.base.hdog`，可浏览手选。

### 限制与注意

- **打补丁前必须退出游戏**（Venture 进程占用 hdog 时替换会失败，原文件不受影响）。
- 重存后的根包比原来大（约 +14 MB），预制体包大小也会变化，HDOG 其余块整体后移，已验证游戏可
  正常解析；改过 hdog 在游戏内的实际表现仍建议自行确认，异常时先 `restore`。
- 覆盖按 AssetKey 匹配（也接受物品定义名 / 显示名）；找不到的 key 会列在 `missing` 里。
- 预制体补丁要求资源包在块表中按 `footlong.base_<AssetKey>` 命名且可被 `idx-1` 定位；
  重名 `GridStorage` 或不含 `Backpack.storageGrids` 的包会直接报错。
- 本工具只修改游戏资源里的物品属性与容器预制体子格定义，不改 APK / OBB，也不绕过任何授权或内购。
- 实测记录（2026-12-17）：apply（M4A1 / AK74 → 1×2 与口袋档）→ 重新扫描校验 → restore →
  sha256 与原文件逐字节一致，耗时约 24 秒。
- 实测记录（2026-12-18）：真实 hdog 的 `inspect-bundle`（回收袋块 #772、步枪包块 #767）；
  原始预制体包重存结果与实机验证版本一致；合成 HDOG（内嵌真实预制体包）apply-bundles → 再
  inspect → 重复应用 → restore 后与原文件逐字节一致。
