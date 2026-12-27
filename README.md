# ElkRDA（坦克世界信息广播模组）

ElkRDA 是《坦克世界》客户端模组（Python 2.7，适用于《坦克世界》所有版本），定位为**信息广播**：把战斗中的关键事件通过本地屏幕提示和团队/本地广播呈现给玩家，不提供瞄准辅助、装甲面板等独立 HUD。

## 分支说明

本仓库包含两个分支：

| 分支 | 定位 | 版本 | 说明 |
|---|---|---|---|
| `branch1` | 维护版 | v2.10.0_7 | 停止新增功能，仅维护现有功能与修复 bug；**不含**“敌方装填数秒”功能 |
| `branch2` | 开发版 | v2.10.4 | 后续新功能开发主线；**包含**“敌方装填数秒”（实测装填）功能 |

当前你查看的是 **branch2 开发版**，它在 `branch1` 功能基础上额外包含“敌方装填数秒”实测装填逻辑，并作为后续新功能与修改的唯一主线。

## 主要功能

- 敌方受击 / 造成伤害广播与本地提示（车型、伤害、装填时间、距离等，可配置模板与阈值）
- 敌方火炮开火提示与弹道反推来向格子广播（`$spg_dir`）
- 黑枪广播：不再依赖内置白名单文件，改为按车辆属性自动判定（百米精度 <0.29、弹速 ≥1000 m/s、非坦歼、非 SPG 四项全满足才排除；自己用车库含配件/乘员的有效参数，观战队友回退基础数据）；含距离门槛、滑动窗口累计，窗口按每发重新计时，弹匣/弹鼓/自动炮按短装填计时
- 大口径广播：对敌伤害达到 400 显示完整信息，不足 400 只显示装填时间
- 低血量预警、特殊死亡判定、连发伤害压缩；装填 ≤6 秒的单发炮连续发射 6 秒间隔伤害合并（装填 >6 秒立即显示）、造成伤害累计达阈值立即广播、受到伤害按攻击者预估装填分开结算（慢装填保持 3 秒合并，≤7 秒快装填取消 3 秒并按停止开火/下一发未击穿结算）
- **敌方装填数秒**：结合客户端装填回调实测并显示装填秒数（branch2 独有）
- 多语言：自动跟随游戏客户端语言（简体中文 / 繁体中文 / 英文；其他语言统一使用英文），切换语言时同步更新配置中的广播语句，并带有游戏内设置界面

## 仓库目录

- `configs/`：默认/当前配置文件（`ElkRDA.json`）
- `源代码/`：模组 Python 源代码（`res/scripts/client/gui/mods/`）
- `ElkRDA.zip`：安装包，包含 `ElkRDA.wotmod`、依赖模组（`aslain.modmenu`、`net.openwg.gameface`）和 `configs/`
- `README.md`：本说明

## 安装

1. 退出游戏。
2. 解压 `ElkRDA.zip`。
3. 将压缩包内 `mods/` 下的 `.wotmod` 文件（`ElkRDA.wotmod` 和两个依赖模组）复制到游戏目录的 `mods/<当前游戏版本号>/`。
4. 将 `configs/ElkRDA/` 复制到 `mods/configs/ElkRDA/`。
5. 启动游戏，在模组设置中按需调整。

> 若使用完整发布包中的 `ElkRDA.bat`：把它与 `ElkRDA.zip` 放在游戏根目录（与 `mods` 文件夹同级），运行脚本即可自动安装并保留较新的依赖版本。

## 配置与日志

- 游戏内配置：`mods/configs/ElkRDA/ElkRDA.json`（缺失配置项会自动回填默认值）
- 日志：`mods/configs/ElkRDA/ElkRDA.log`

## 版本说明

- `branch2` 为开发主线，版本号当前为 `v2.10.4`。
- 更详细的结构与模块说明见本地项目文档 `项目结构.md`。

## 许可证

- ElkRDA 原创代码与资源采用 [MIT License](LICENSE)。
- `ElkRDA.zip` 内附带的第三方模组不在 MIT License 覆盖范围内，仍遵循各自许可证，详见 [NOTICE](NOTICE)。

---

# ElkRDA (World of Tanks Battle Information Mod)

ElkRDA is a World of Tanks client mod (Python 2.7, compatible with all World of Tanks versions) built around **information broadcasting**: it presents key battle events through on-screen local hints and team/local broadcasts. It does not provide aiming assistance, armor panels, or other separate HUDs.

## Branch Overview

| Branch | Role | Version | Notes |
|---|---|---|---|
| `branch1` | Maintenance | v2.10.0_7 | No new features; maintenance and bug fixes only. Does **not** include enemy reload measurement ("reload seconds"). |
| `branch2` | Development | v2.10.4 | Main development branch for future features. **Includes** enemy reload measurement ("reload seconds"). |

This is **branch2 (development)**, the only mainline for new features and ongoing changes. It builds on `branch1` and additionally includes the enemy reload measurement logic.

## Features

- Incoming / outgoing damage broadcasts and local hints (vehicle, damage, reload time, distance, etc., with configurable templates and thresholds)
- Enemy artillery fire alerts and ballistic back-calculation to a direction/grid broadcast (`$spg_dir`)
- Black-gun (camper) broadcast: no built-in whitelist file; automatically excludes targets meeting all four criteria (100 m dispersion < 0.29, shell speed >= 1000 m/s, non-tank-destroyer, non-SPG; your own vehicle uses garage values including equipment and crew skills, while spectated allies fall back to base values); includes distance threshold and sliding-window accumulation, with the timer restarting on every hit and magazine/drum/autocannon guns using their intra-clip/short reload
- Big-gun broadcast: full details for damage >= 400; reload time only below 400
- Low-HP warnings, special-destruction detection, burst damage compression; single-shot continuous-fire 6-second interval merge, instant outgoing broadcast once accumulated damage reaches the threshold, and incoming broadcast switching between 3-second aggregation and conditional settlement based on the attacker's estimated reload
- **Enemy reload measurement**: records and shows actual reload seconds using client reload callbacks (branch2 only)
- Multi-language: automatically follows the game client language (Simplified Chinese / Traditional Chinese / English; any other language falls back to English), updates broadcast messages in the config on language change, and includes an in-game settings UI

## Repository Layout

- `configs/` — default/current configuration (`ElkRDA.json`)
- `源代码/` — mod Python source (`res/scripts/client/gui/mods/`)
- `ElkRDA.zip` — install package containing `ElkRDA.wotmod`, dependencies (`aslain.modmenu`, `net.openwg.gameface`), and `configs/`
- `README.md` — this file

## Installation

1. Exit the game.
2. Extract `ElkRDA.zip`.
3. Copy the `.wotmod` files from `mods/` in the archive (`ElkRDA.wotmod` and the two dependencies) into the game's `mods/<current game version>/`.
4. Copy `configs/ElkRDA/` into `mods/configs/ElkRDA/`.
5. Launch the game and adjust settings as needed.

> If using `ElkRDA.bat` from the full distribution: place it in the game root folder (next to the `mods` directory) together with `ElkRDA.zip`, then run it to install automatically while keeping the newer dependency versions.

## Configuration and Logs

- In-game config: `mods/configs/ElkRDA/ElkRDA.json` (missing keys are filled with defaults automatically)
- Log: `mods/configs/ElkRDA/ElkRDA.log`

## Versioning

- `branch2` is the development mainline; the current version is `v2.10.4`.
- For detailed module documentation, see the local `项目结构.md`.

## License

- ElkRDA original code and assets are licensed under the [MIT License](LICENSE).
- Third-party mods bundled in `ElkRDA.zip` remain under their own licenses; see [NOTICE](NOTICE).