# 用户指南（进阶）

> 这是二级文档，面向需要了解细节的用户与开发者。第一次使用请先看 [仓库首页 README](../README.md) 的「四步流程」与演示图。

## 目录

1. [连接与传输](#1-连接与传输)
2. [各标签页详解](#2-各标签页详解)
3. [预设与收藏](#3-预设与收藏)
4. [Venture 模拟器存档](#4-venture-模拟器存档)
5. [包名与兼容策略](#5-包名与兼容策略)
6. [存档结构与字段](#6-存档结构与字段)
7. [配置项完整表](#7-配置项完整表)
8. [生效原理、风险与回滚](#8-生效原理风险与回滚)
9. [常见问题](#9-常见问题)

---

## 1. 连接与传输

### 连接头显

- **USB（推荐）**：插数据线 → 头显点「允许 USB 调试」→ 程序点「刷新设备」→ 在设备下拉框选 `[USB]` 那台。
- **无线（可选）**：保持 USB 连接，点「USB→启用无线调试」自动部署（读取头显 IP → `adb tcpip 5555` → `adb connect` → 设置待机保持 Wi-Fi）；已开过无线调试时点「扫描局域网」，或填「无线 IP」后点「连接无线」。
- 待机掉线点「唤醒头显」；头显重启后 tcpip 模式可能失效，需重新用 USB 部署一次。

### 存档来源

界面「来源」一栏会写明当前存档来自哪里，并决定「②」按钮的文案与目标：

| 来源 | 「②」按钮文字 | 保存行为 |
|---|---|---|
| 头显导出快照 | `② 保存到本地` | 只改本地副本，需再点「③」回传头显才生效 |
| 手动选择的本地目录 | `② 保存到本地目录` | 直接写回该目录；要回头显仍需「③」 |
| Venture 模拟器 | `② 保存到 Venture 存档` | 直接写回 Venture 目录，不走 adb，保存前自动备份 |

### 回传链路

「③ 一键回传到头显」自动完成：**强制停止游戏 → 备份 → 推送 → `chmod 666` → md5 校验 → 冷启动重新读档**。
底部「回传前停止游戏并冷启动（必需）」请勿关闭；「只回传修改过的文件」可减少写入量。

---

## 2. 各标签页详解

界面共 9 个标签页，所有 adb 操作在后台线程执行，界面不卡死。

| 标签页 | 用途 |
|---|---|
| 快捷编辑 | 存档独有的 9 个数值（货币 / 肉 / 金属 / 芥末 / 经验 / 血量 / 游玩统计）+ 弹匣补满 |
| 商店编辑 | 列出全部货位，双击改出售物品 / 售价 / 分区；增删货位、打折、统一定价 |
| 仓库编辑 | 多页 12×8 网格：换物品、改位置与占格、清空组件、复制 / 删除 / 新增槽位 |
| 容器与背包 | 列出带子格的容器并**可视化预览**；改子格尺寸与外层占格；「预制体栏位修改…」改写 hdog 预制体的真实子格并同步存档 |
| 物品属性 / 批量 | 从存档或完整物品表多选物品，批量改固有占格 / 口袋档位 / 允许项；写入存档或游戏数据补丁 |
| ★ 收藏与预设 | 管理收藏、预设与自动应用；批量加入商店 / 仓库 |
| 全部参数（树） | 逐字段双击改值、右键增删节点，可按路径过滤 |
| 原始 JSON | 整段编辑当前文件的 JSON 文本 |
| 字段说明 | 按当前存档动态生成全部叶子字段的中文说明，可导出 JSON |

**快捷编辑字段**（对应文件见 [§6](#6-存档结构与字段)）：

| 字段 | 说明 |
|---|---|
| `Money` | 通用货币 |
| `Meat` / `Metal` / `Mustard` | 三种资源 |
| `Experience` | 经验值 XP（等级由 XP 换算） |
| `CurrentHealth` | 枢纽内玩家血量 |
| `PlaytimeSeconds` / `ShotsFired` / `Deaths` | 游玩时长 / 开火 / 死亡统计 |

> 设置菜单里能直接调整的项目（主音量、血腥效果、难度倍率、渲染档位等 43 项）
> 不放在「快捷编辑」栏；需要脚本化修改时到「全部参数（树）」或「原始 JSON」编辑 `Settings.json.gz`。

**商店编辑**：双击某行弹出物品选择器，可按中文名 / 英文名 / AssetKey 搜索，勾「只看 ★ 收藏」快速定位。
底部可「全部打折」（价格系数）、「统一售价」（应用）、增删货位。物品来自 `items_catalog.json`（v0.5.0 共 720 条，705 条引用已验证）。

**仓库编辑**：选仓库页 → 双击槽位换物品；「＋ 新增物品」自动找空格。可改占格、位置、清空组件、复制 / 删除槽位。

### 容器与背包（v0.5.0）

「容器与背包」页把存档里**所有带子格的容器**列出来：玩家仓库里的背包 / 回收袋 / 箱子、
以及穿戴在身上的口袋里的包（跨 `Inventory.json.gz` 与 `PlayerHubState.json.gz` 一并遍历）。

1. 左上是容器列表（位置 / 容器物品 / 外层占格 / 子格数）；选中一个容器后，左下列出它的子格
   （`grid0..5`、`GridStorage0..5`，显示编号、尺寸、物品数）。
2. 选中子格，右侧画布画出格子与物品摆放（不同物品不同颜色，越界 / 冲突的标红），
   状态栏显示 `子格 grid0：5×5，3 件物品`。
3. 「应用子格尺寸」改的是 `gridSize`（如步枪包的 4×4 子格改成 2×2）：
   - 缩小后原有物品放不下时，程序会**先尝试保留原位**，不行再整体重排到空格，
     还放不下就顺延到旧页 / 新页（视容器类型）；仍不行则**拒绝并回滚**，弹窗提示。
4. 「应用外层占格」改的是容器物品自身的占格（`contents.GridSize`，同步仓库里的 `rectSize`），
   例如把 4×4 的背包改成占 1×1 格。

> **存档层 vs 预制体层**：以上两项只改存档里的显示与占格。游戏内背包 / 回收袋真正有几个格子、
> 每格多大，是由游戏资源里的**预制体**（`GridStorage`）决定的；要让游戏里实际生效，
> 请用下面的「预制体栏位修改…」，它会同时改写 hdog 预制体并同步存档。

### 预制体栏位修改（v0.6.0）

选中容器列表里的一个容器（如大型回收袋、步枪包、胸挂口袋里的包），点页面上方
「**预制体栏位修改…**」：

1. 对话框自动读取 `footlong.base.hdog` 中该物品预制体的全部 `GridStorage` 子格
   （也可改 hdog 路径：自动查找 / 浏览… / 重新读取）。表格列出每个子格的保留状态、
   GameObject 名、编号、尺寸、位置 (X, Y)、当前启用状态和对应的存档组件（`gridN`）。
2. 选中一行 → 修改「保留（启用）/ 移除」、宽、高、位置 X / Y → 点「**更新到列表**」。
   双击行可快速切换保留 / 移除；「**自动上下排列**」把保留的子格按格距竖向排好（X 居中）。
   - 只保留 1 个子格且没手动改位置时，应用时会把 X 自动居中为 0；
   - 保留多个子格时请设置位置（或自动排列）。位置单位与预制体一致（米）。
3. 右侧画布按位置与格距**预览整个预制体布局**：蓝色实线=保留（画出格子线），
   灰色虚线=将移除，橙色=当前选中；下方日志显示读取与写入过程。
4. 点「**应用到游戏数据 + 同步存档**」：
   - 先在存档副本上试算，放不下会直接拒绝，**不会改动 hdog**；
   - 确认后改写 hdog 里该预制体：保留子格的 `gridSize`、碰撞体、网格渲染器、描边 / 阴影
     尺寸、位置，`Backpack.storageGrids` 按保留顺序重建，其余子格禁用隐藏；
   - 同时同步当前存档里**所有**该容器实例：保留子格改为新尺寸，物品保留原位优先，
     放不下的或来自被移除子格的物品自动迁移到其它保留子格空位；物品 3D `position`
     按新旧子格中心平移；外层占格（`contents.GridSize`）不变。
   - 完成后点主界面「② 保存到 Venture 存档」写回存档，**重启游戏**生效。
5. 已实机验证的配方：
   - 大型回收袋：只保留 `Grid Storage` 改为 4×8（其余 5 个移除）→ 打开后是单个 4×8 大格；
     自身占格另在「物品属性 / 批量」改 `gridSize` 为 2×2、`pocketSize=0`。
   - 步枪包：保留 `Grid Storage 1` / `2` 都改 6×12，位置 Y 设 0.35 / -0.38（或自动排列）→
     上下两个 6×12 大格，原有物品保留并自动迁移。

> 需要 Python 3.10 + UnityPy（仅补丁器需要，主程序仍零依赖）；**修改前请退出游戏**。
> 首次修改会自动备份原 hdog；想整体回滚可点「游戏数据补丁…」→「还原原始 hdog」。

### 物品属性 / 批量（v0.5.0）

物品的**静态属性**（固有占格、口袋档位等）原本写在游戏资源 `footlong.base.hdog` 的
`ItemStorableDef` 里，存档只记录每个实例当前的占格。本页把两者分开处理：

- **来源**：「当前存档中的物品」（按存档里出现的物品去重，带数量）或「完整物品表（720 条）」；
  支持关键词筛选、`Ctrl / Shift` 多选。
- **可改字段**：

| 字段 | 含义 | 取值 |
|---|---|---|
| `gridSize` | 固有占格 | 宽 × 高，1–32 |
| `pocketSize` | 可放入口袋的尺寸档 | 0 极小（弹匣类）/ 1 小（手枪 / 中型）/ 2 大（步枪 / 大型）/ 3 背包级 |
| `allowPocket` | 是否允许放口袋 | 允许(1) / 禁止(0) |
| `allowHarness` | 是否允许挂载 | 允许(1) / 禁止(0) |
| `allowSpawnLock` | 是否允许生成锁定 | 允许(1) / 禁止(0) |

  留空 / 选「不改」的字段保持原值。例：把 AK74、M4A1 的 `gridSize` 填 1 和 2、
  `pocketSize` 选「0 极小（弹匣类）」，它们就能放进原本只收弹匣的小口袋。

- **两种生效范围**（可同时勾选）：
  1. **写入当前存档已有实例**：改存档里该物品所有实例的 `contents.GridSize` 并同步 `rectSize`，
     自动重排受影响的仓库页与容器子格（放不下会顺延并写日志 / 弹窗）。
     没出现在存档里的物品不会被新建，只影响已有实例。
  2. **写入游戏数据补丁**：把覆盖写进 hdog 的 `ItemStorableDef`，对**以后新获得**的同款物品也生效，
     需要退出游戏后重新启动（详见下节）。
- **属性覆盖**保存在 `presets.json` 的 `item_overrides`，列表「当前属性覆盖」列会显示摘要
  （如「占格 1×2，口袋档 0」）；「清除选中覆盖」只删配置，不会自动还原已写入的存档或 hdog。

### 游戏数据补丁（ItemStorableDef / 容器预制体，v0.5.0 起，v0.6.0 扩展）

点「游戏数据补丁…」打开对话框：

1. **目标 hdog**：`footlong.base.hdog`。点「自动查找」会从 `%LOCALAPPDATA%\Venture\settings.json`
   的 `gamesDirectory` 与 `venture_root` 向上找；也可「浏览…」手动选（例如
   `E:\Games\h3vr2\Games\com.vzrwk...\footlong.base.hdog` 这类安装目录）。路径会记到 `presets.json`
   的 `settings.hdog_path`。
2. 「**应用全部覆盖到游戏数据**」：把当前所有物品属性覆盖写进 hdog 第 0 块根包的
   `ItemStorableDef`。首次会自动把原文件备份为 `footlong.base.hdog.h3vr2orig.bak`（同目录，
   约 2.8 GB），清单写入程序目录的 `game_patch_manifest.json`。打补丁期间会先重存根包并
   回读校验，再重建 HDOG 容器（保留文件尾最后一条「名 + tag」尾记录）并写入；写入保持
   `.obb/local` 硬链接，并自动同步 Venture 的 `plan.json`（hdog 的 `sha256` / `size`）。
3. 「**查看补丁状态**」：显示补丁时间、目标 / 备份是否存在、每件物品 before → after，
   以及每个容器预制体补丁保留的子格与尺寸。
4. 「**还原原始 hdog**」：优先用备份复制还原（校验大小后再替换）并同步 `plan.json`；
   备份丢失时按清单里的 before 值反向重写 `ItemStorableDef`（若存在预制体补丁则要求用
   备份或重新获取原始 hdog，避免只还原一半）。

容器预制体子格的补丁由「容器与背包」页的「**预制体栏位修改…**」写入（见上节），
与物品属性补丁共用同一份 `game_patch_manifest.json`，两边先后应用都会合并记录、互不覆盖。

> 补丁器需要 Python 3.10 + UnityPy（`py -3.10 -m pip install UnityPy`），主程序本身仍零依赖；
> 界面会自动挑一个能 `import UnityPy` 的解释器来跑 `tools/game_storable_patcher.py`。
> **打补丁前请退出游戏**，改完重启游戏生效。改 hdog 属于修改游戏资源文件，请自行留存原文件。

---

## 3. 预设与收藏

存档每次从设备重新导出都是设备上的新内容，之前改好的商店 / 仓库不会自动跟过来。
预设把「编辑内容」单独存到程序目录的 `presets.json`，与存档分离。

**使用流程**

1. 改好商店 / 仓库 → 点对应页的「保存当前为预设」。
2. 之后导出新存档 → 选中预设点「一键应用（替换）」还原；或在「★ 收藏与预设」页设为**自动应用**，导出完成时程序自动套用。
3. 「追加物品」用于在不删除现有货位 / 槽位的前提下批量加入预设物品。
4. 「导出预设 / 导入预设」可分享配置。

**`presets.json` 结构示例**

```json
{
  "version": 2,
  "settings": {"store_auto_preset": "我的常用商店", "store_auto_mode": "replace"},
  "store_presets": {
    "我的常用商店": {
      "store": "extref://footlong.base/Store/Store_Starter",
      "boxes": [{"item": "extref://footlong.base/M4A1", "sectionID": "basics", "price": 1}]
    }
  },
  "inventory_presets": {
    "常用补给": {"items": [{"item": "extref://footlong.base/Item/MapR", "size": [1, 1]}]}
  },
  "favorites": ["extref://footlong.base/Item/MapR"],
  "item_overrides": {
    "AK74": {"gridSize": [1, 2], "pocketSize": 0},
    "M4A1": {"gridSize": [1, 2], "pocketSize": 1, "allowPocket": 1}
  }
}
```

`item` 可填完整 `extref`，也可只填 `AssetKey`（如 `M4A1`）；`size` 是仓库占格 `[宽, 高]`。
`item_overrides` 以 AssetKey 为键，可含 `gridSize`（`[宽, 高]`）、`pocketSize`（0–3）、
`allowPocket` / `allowHarness` / `allowSpawnLock`（0 / 1），非法值读取时会被过滤。
文件写坏时程序会留 `.bad.<时间戳>` 副本并回退到默认配置。

**收藏**：在任意物品选择框点「★ 加入 / 取消收藏」或勾「只看 ★ 收藏」快速定位；收藏页可把选中（未选则全部）物品批量加入商店（左侧填统一售价）或仓库。

---

## 4. Venture 模拟器存档

[Venture](https://github.com/Villagers654/Venture) 把 Quest 游戏当普通 PC 程序跑，存档因此是**本机的普通目录**而不是头显上的 `/sdcard`：

```
%LOCALAPPDATA%\Venture\data\users\<账号 ID>\com.rustltd.h3vr2\external-data\files\SaveData\Profile0\footlong.base
```

1. 点「**查找 Venture 存档**」：程序按默认位置自动搜索（也在 Linux 的 XDG / Flatpak 位置找）；找到多份（多账号 / 多槽位）时弹列表，按「官方包名优先 + 最近写入优先」排序。
2. 载入后「来源」写明账号、槽位与目录，按钮变成「**② 保存到 Venture 存档**」——直接写回，不走 adb。
3. 保存前自动备份到 `backups/venture_<时间戳>/`，写盘后逐个回读校验。「恢复最近备份」会把最近一份备份复制回该目录。

> 模拟器与头显一样只在**启动时读档**：请先在 Venture 里退出游戏再保存。程序会提示「检测到相关进程正在运行」，但不会替你结束进程。

找不到时用「**手动选择存档目录…**」：选 `footlong.base`、`Profile0`、`SaveData`、账号目录甚至 Venture 根目录都能定位（逐层往下找，最多 8 层）。若在 Venture 数据目录内按 Venture 模式处理，否则按普通本地目录处理。也可在 `config.json` 的 `venture_root` 直接指定。

---

## 5. 包名与兼容策略

**默认且仅列出官方包名 `com.rustltd.h3vr2`。** 本仓库的源码、配置、文档与项目页面不预置、不列举、不推荐任何被修改包名后分发的第三方版本；对付费汉化及改包分发不提供支持、不鼓励、不宣传。请使用合法取得的游戏副本。

若设备通过其他渠道安装、包名与官方不同：点界面「**自动探测**」，程序枚举设备 `/sdcard/Android/data` 下真实存在的包名和存档槽（`Profile0` = Slot 1），列出后由你手动选中并「保存配置」。这是设备侧的通用兼容能力，**不是对任何第三方发行版的推荐**：

- 程序启动时**不会**静默枚举设备包名；
- 默认配置、下拉框初始值与 `package_fallbacks` 都只有官方包名；
- 配置里已指定包名时，导出 / 回传都不会在未经你操作的情况下自动切换目标。

---

## 6. 存档结构与字段

**设备端**：`/sdcard/Android/data/<包名>/files/SaveData/Profile0/footlong.base/*.json.gz`

**Venture（PC）**：`%LOCALAPPDATA%\Venture\data\users\<账号 ID>\<包名>\external-data\files\SaveData\Profile0\footlong.base\*.json.gz` —— 内容与设备端等价。

每个文件是**标准 gzip**（头 `1f8b 08 00 00000000 00 03`，即 .NET `GZipStream` 默认输出）包裹的 **UTF-8 紧凑 JSON**，统一 `{"Version":0,"Data":{...}}`。一次实测导出 18 个文件 / 7215 字节；物品引用形如 `extref://footlong.base/Item/xxx`（部分条目没有 `Item/` 中段，以物品目录里的真实引用为准）。

| 文件 | 主要内容 |
|---|---|
| `Economy.json.gz` | `Money` 货币、`Meat` 肉、`Metal` 金属、`Mustard` 芥末 |
| `Experience.json.gz` | `Experience` 经验值（等级由 XP 换算） |
| `Settings.json.gz` | 音量、血腥效果、难度倍率 `playerDamage` / `npcDamage` / `powerupDuration` 等 |
| `Stores.json.gz` | 商店货位：`item` 物品引用、`price` 售价、`sectionID` 分区 |
| `Inventory.json.gz` | 玩家仓库：`InventoryPages[]` → `items[]` 槽位 → `contents.Objects[]` 物件 |
| `PlayerHubState.json.gz` | 枢纽内玩家状态（含 `CurrentHealth`）；`Wearables[].State` 里 `Pocket_*` 组件的 `State.contents` 为口袋内物品，`Pockets[]` 为独立口袋 |
| `PlayStats.json.gz` | 游玩时长、开火、死亡等统计 |
| 其余 | 挑战、工单、扫描清单、进度标记等 |

**容器子格**：物品 `contents.Objects[]` 里每项 `{ItemDef, Components[]}`，组件的 `State` 中
`grid0..5`、`GridStorage0..5` 带 `gridSize:[宽,高]` 与 `items[]`（每项 `rectMin` / `rectSize` / `contents`）。
物品自身在网格中的占格是 `contents.GridSize`，仓库 / 容器里的摆放位置是外层的 `rectMin` / `rectSize`。
`ItemStorableDef`（占格 / 口袋档位等静态属性）不在存档里，而在游戏资源 `footlong.base.hdog`
第 0 块根包中，由 `ItemDef._propertiesList` 关联。

**容器预制体**：背包 / 回收袋 / 口袋内包的内部栏位定义在 hdog 各自独立的资源块（Unity 包）里：
每个子格是一个 `GridStorage` 组件（`gridSize`、`cellSize`、`gridCollider`、`gridMesh`，
子物体上有 `grid outline` / `shadow` 渲染器），`Backpack.storageGrids[]` 按顺序列出参与的子格，
子格 GameObject 名末尾的数字（`Grid Storage`=0、`Grid Storage (3)`=3、`Grid Storage 2`=2、
`GridStorage4`=4）对应存档里的组件 Id `gridN` / `GridStorageN`。
注意 HDOG 文件尾的块表名与块数据**错位一格**：内部包 X 的数据在块表中名字为 X 的记录的前一条；
文件尾在 `(count, footer_off)` 之前还有最后一条只有「名 + tag」的尾记录，重建时必须原样保留。

「字段说明」页按当前载入的存档动态生成全部叶子字段的中文说明，可导出 JSON（完整字段目录见程序内「导出完整字段目录」）。
**仓库与发布包均不含任何玩家存档数据。**

---

## 7. 配置项完整表

`config.json`（界面可直接改并保存）。仓库内是**脱敏模板**：`wifi_ip`、`lan_subnet` 留空，运行时自动推断本机网段 / 从 USB 读取头显 IP。

| 键 | 默认值 | 含义 |
|---|---|---|
| `adb_path` | `""` | adb 路径；留空自动查找（便携版为 `adb/adb.exe`） |
| `wifi_ip` / `wifi_port` | `""` / `5555` | 头显无线调试地址与端口 |
| `package` | `com.rustltd.h3vr2` | **官方包名**；见 [§5](#5-包名与兼容策略) |
| `package_fallbacks` | `["com.rustltd.h3vr2"]` | 设备目录枚举失败时的兜底候选 |
| `profile` / `save_subdir` | `Profile0` / `footlong.base` | 存档槽（Slot 1）与其下的目录名 |
| `lan_subnet` | `""` | 局域网扫描网段前三段；留空自动推断 |
| `lan_scan_enabled` / `lan_scan_port` / `lan_scan_timeout_ms` | `true` / `5555` / `400` | 局域网扫描开关、端口、超时 |
| `auto_backup` | `true` | 回传前先导出设备原档作回滚源 |
| `chmod_after_push` | `true` | **必须开启**，否则读档 EACCES 卡加载页 |
| `verify_after_push` | `true` | 推送后设备端 md5 校验 |
| `stop_game_before_push` | `true` | **必须开启**，否则运行中游戏写盘覆盖修改 |
| `relaunch_after_push` | `true` | 回传后冷启动重新读档 |
| `push_only_modified` | `true` | 只回传被修改过的文件 |
| `wake_before_action` / `connect_before_action` | `true` | 操作前唤醒头显 / 自动 `adb connect` |
| `export_root` / `backup_root` | `exports` / `backups` | 导出与备份根目录 |
| `items_catalog` / `presets_file` | `items_catalog.json` / `presets.json` | 物品目录 / 预设收藏文件 |
| `venture_root` | `""` | Venture 数据根目录；留空自动查 |
| `venture_auto_detect` | `true` | 启动时自动查找并载入 Venture 存档 |
| `venture_backup_on_save` | `true` | 写回 Venture 前自动备份原文件 |

> 物品属性覆盖（`item_overrides`）与补丁对话框记住的 hdog 路径（`settings.hdog_path`）
> 存放在 `presets.json`，不在 `config.json`。

---

## 8. 生效原理、风险与回滚

1. 游戏**只在启动时读档**；运行中界面数值来自内存，跑图、结算会把内存旧值写回文件。所以回传默认强制停止游戏并冷启动，请勿关闭底部开关。
2. 回传前自动备份，出问题点「恢复最近备份」回滚。**仍请自行留存完整原档**。
3. 物品请使用目录中标记为「已验证」的引用；编造不存在的 `extref` 可能导致货位读不出来或读档失败。复杂枪械建议用「复制槽位」后再换物品。
4. 游戏运行中购买、跑图、退出主菜单都会再次写盘，数值会随游戏行为变化。
5. 改背包子格 / 物品占格后若放不下原有物品，程序会重排或拒绝回滚；重排后物品可能换位置，
   请回游戏确认。只改存档层（子格尺寸 / 外层占格）不一定改变游戏内实际栏位，要让游戏内
   背包 / 回收袋真正变成新格数，请用「预制体栏位修改…」同时改写 hdog 预制体并同步存档。
6. 游戏数据补丁（改 `footlong.base.hdog`，含 `ItemStorableDef` 与容器预制体 `GridStorage`）：
   首次自动备份为 `footlong.base.hdog.h3vr2orig.bak`，清单在 `game_patch_manifest.json`，
   可一键还原；写入时保持 `.obb/local` 硬链接并同步 Venture 的 `plan.json`。
   **请先退出游戏**再打补丁，改完重启游戏。若游戏启动异常，先「还原原始 hdog」再排查；
   不要删除备份文件。
7. 修改存档与游戏资源均有风险，本工具按「现状」提供，不保证适配游戏的未来版本。

---

## 9. 常见问题

| 现象 | 处理 |
|---|---|
| 改完没效果 | 确认底部「回传前停止游戏并冷启动」已开启；游戏只在启动读档 |
| 导出报 `Not a directory` 或只出现 `footlo` 空目录 | 使用 v0.2.0 及以上版本；该版让 adb 不接触本地路径，中文路径正常 |
| 游戏卡在加载页 | 多半是权限问题，确认 `chmod_after_push=true`；用「恢复最近备份」回滚 |
| 头显待机后失联 | 点「唤醒头显」或「扫描局域网」；重启头显后需 USB 重新部署无线调试 |
| GUI 打不开 | Python 必须自带 tkinter；便携版直接用 `启动存档编辑器.bat` |
| 商店 / 仓库改了又没了 | 重新导出的是设备新存档；用预设「一键应用」或开启自动应用 |
| 包名与默认不同 | 点「自动探测」选中真实包名并「保存配置」，见 [§5](#5-包名与兼容策略) |
| 找不到 Venture 存档 | 确认在 Venture 里装过并至少运行过一次；或填 `venture_root`；或「手动选择存档目录」选到 `footlong.base` |
| Venture 里改了没生效 | 先在 Venture 里退出游戏再「保存到 Venture 存档」，然后重新启动游戏 |
| 手选目录提示没有存档 | 选到 `footlong.base` 或其上层（`Profile0` / `SaveData`）；视频/图片目录里没有 `*.json.gz` |
| 改了物品占格 / 口袋档位，游戏里没变 | 只勾「写入存档已有实例」只影响存档里已有的那几件；要让以后新获得的也生效，需勾「写入游戏数据补丁」并重启游戏 |
| 改背包子格提示放不下 | 子格缩小后原有物品排不下，程序已回滚；先把物品移走或改小占格再缩子格 |
| 预制体栏位修改后游戏里没变 | 需点「应用到游戏数据 + 同步存档」并保存存档，且**重启游戏**；只改存档层子格不会改变预制体定义的栏位 |
| 预制体对话框读不到子格 | 确认 hdog 路径正确且已退出游戏；个别物品的资源包不在标准位置（`footlong.base_<AssetKey>`）时暂不支持 |
| 预制体修改后提示放不下 | 保留的子格总容量不够，或缩得太小；调大子格或保留更多子格再试（此时 hdog 未被改动） |
| 补丁后游戏卡载入 | 确认使用 v0.6.0 及以上（修复了 HDOG 尾记录丢失）；异常时在补丁对话框点「还原原始 hdog」 |
| 补丁对话框提示缺少 UnityPy | 主程序不需要它，补丁器需要：`py -3.10 -m pip install UnityPy`；界面会自动找带 UnityPy 的 Python |
| 补丁后游戏启动异常 | 在补丁对话框点「还原原始 hdog」，或用 `footlong.base.hdog.h3vr2orig.bak` 覆盖回去 |
| 找不到 footlong.base.hdog | 在补丁对话框点「自动查找」或「浏览…」选到游戏数据目录（Venture 的 `gamesDirectory` 下） |

---

## 开发者文档

- [工具说明](../tools/README.md) —— 物品表生成器（游戏更新后读取新物品）与游戏数据补丁器（改 `ItemStorableDef` 与容器预制体子格）
- [贡献指南](../CONTRIBUTING.md) · [免责声明与 AI 辅助说明](../DISCLAIMER.md) · [更新日志](../CHANGELOG.md)
