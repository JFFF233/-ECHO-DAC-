# FiiO 飞傲雪漫天 SNOWSKY ECHO MINI 社区增强固件（USB DAC 32bit/192kHz · 无缝播放 · VU 表 · 流畅优化）

基于官方 **V3.1.0** 的 **FiiO / SNOWSKY ECHO MINI（飞傲雪漫天）** 第三方社区增强固件（机内「设置 → 本机信息」显示 **`3.1.30`**，USB 修订号 `0x0330`）。完整保留官方 V3.1.0 全部功能与修复，新增 **32-bit/192kHz UAC2 高速 USB DAC、实时格式 HUD / 立体声 VU 表与增益滤波切换、全机操作流畅度优化、整轨 FLAC+CUE 零中断无缝播放（支持封面与同步歌词）与专辑音轨号排序修复**，并配套独立桌面整轨工具 [EchoCueStudio.exe](EchoCueStudio.exe)。

## 新增功能

### 1. USB DAC 升级至 32 位 / 192 kHz

| USB 速率 | 16 位 PCM | 24 位 PCM | 32 位 PCM |
| --- | --- | --- | --- |
| High Speed（UAC2） | 44.1 / 48 / 88.2 / 96 / 192 kHz | 44.1 / 48 / 88.2 / 96 / 192 kHz（含 `24-in-32`） | 44.1 / 48 / 88.2 / 96 / 192 kHz |
| Full Speed（UAC1 回退） | 44.1 / 48 / 88.2 / 96 kHz | 44.1 / 48 kHz | — |

- **主机音量与静音控制**：支持电脑 / 手机端调节音量（−96 至 0 dB，32 位高精度四舍五入，0 dB 逐位无损直通），与机身 DAC 音量键互不冲突。
- **播放稳定性与性能优化**：零拷贝收包与融合 DMA 路径，启动缓冲重居中与时钟漂移自适应，修复切格式左声道短暂无声、起播颗粒声与 USB 停流卡死。

### 2. DAC 实时界面与按键控制

- **顶部状态栏 HUD**：播放时实时显示当前格式、增益与滤波（如 `24bit / 192kHz  H|WBF`）及 1 秒遥控提示，零闪烁适配白 / 黑 / 星瀚绿三套主题与弹窗。
- **22 段立体声峰值 VU 表**：在 DAC 界面右侧安全区实时绘制双声道 LED 峰值表（−48 至 0 dBFS）。

| DAC 模式按键 | 功能 |
| --- | --- |
| 短按 PLAY / 切歌键 | USB HID 播放暂停 / 上下曲遥控（已修复漏键） |
| 长按 PLAY | 实时切换双 CS43198 高 / 低增益（`H` / `L`） |
| 长按 MENU | 实时循环切换 6 档数字滤波：`FLL` → `FLN` → `SLL` → `SLN` → `NOS` → `WBF`（192 kHz 宽带平直，非 192 kHz 自动回退） |
| 短按 MENU | 切换 UAC 充电模式（保留官方功能） |

### 3. 全机操作流畅度优化

- **50 Hz 按键扫描**：缩短点按与连发延迟，同时保持电源键约 2 秒长按关机防误触。
- **电池供电交互瞬时提频**：非 USB / 非播放音频且亮屏按键时瞬时提频至 200 MHz，无操作 1 秒或息屏自动回落省电。
- **界面绘制加速**：单窗口快速矩形填充，并修复开机底部画面异常与显存越界问题。

### 4. 整轨 FLAC + CUE 零中断无缝播放与本地播放修复

- **零中断整轨无缝**：整轨 `FLAC + CUE` 在分轨交界处全程不断流、零爆音，仅原子切换曲目信息与 UI；非 CUE 单曲与跨采样率切换保持 100% 原厂音频链路。
- **机内无缝开关**：在「音乐设置 → 循环设置」新增「无缝播放 / Gapless」开关（默认开启，掉电记忆）。
- **解锁 CUE 封面与同步歌词**：整轨 CUE 支持显示内嵌专辑封面及全三套主题的同名 `.lrc` 同步滚动歌词。
- **本地播放与媒体库修复**：
  - 修复原厂 CUE 首曲起播与手动跳曲偏晚 1.5 秒的 Bug。
  - 修复原厂 FLAC 解码器末尾丢帧的 Bug。
  - 叠加官方 V3.1.0 专辑分类修复，同时补全专辑内按「碟号 → 音轨号 → 文件名」数值排序并兼容 CUE 合辑顺序（刷机后请执行一次「更新媒体库」）。

### 5. 配套整轨合并工具

- **[EchoCueStudio.exe](EchoCueStudio.exe)**：Windows 独立桌面软件（零外部依赖，源码位于 [echo-cue-studio/](echo-cue-studio/)）。拖入分轨专辑文件夹（`.flac` / `.wav` / `.lrc` / 封面图）即可一键无损合并为 ECHO MINI 兼容的整轨 `.flac` + `.cue` + 同步 `.lrc`（24-bit 自动 2048 块长防选曲/快进卡死，自动转换兼容 JPEG 封面）。
- 亦提供命令行脚本 [album_to_cue.py](album_to_cue.py) 与拖拽批处理 [合并专辑为整轨CUE.bat](合并专辑为整轨CUE.bat)。

## 构建与刷机

### 构建镜像

从飞傲官网获取官方 **SNOWSKY ECHO V3.1.0**（`ECHOV310.IMG`），在仓库根目录运行：

```sh
python -m pip install keystone-engine==0.9.2
python -B patch_echo_uac_multiformat.py --high-speed-gapless ECHOV310.IMG build/ECHOV310.IMG
```

| 镜像 | SHA-256 |
| --- | --- |
| 原厂 V3.1.0 | `331434d6c14d8046b81d06581097cf25f6e56419e6ee4bd9ac1a2837d323ec60` |
| 社区版 3.1.30（0330） | `c83bc4c3c3bf311a5e7702955a8ec7f8e24e1ea93f270bf4237bf09f7b8cecbb` |

### 刷入与回退

1. 备份 ECHO 内置存储，如有插 TF 卡请先取出。
2. 将 `build/ECHOV310.IMG` 复制到 ECHO **内置存储根目录**，安全弹出后重启等待自动升级。
3. 升级完成后在「设置 → 本机信息」确认显示 `3.1.30`，并建议执行一次「更新媒体库」。
4. 如需回退原厂，使用官方 `ECHOV310.IMG` 走同一升级流程即可。

### 仿真验证

```sh
python -m pip install unicorn==2.1.4
python -B ECHOV200-analysis/evidence/verify-uac-revised.py build/ECHOV310.IMG
```

## 致谢

感谢 [REA](https://github.com/morluto/rea) 提供逆向分析自动化与 Rizin 反汇编工具链支持。

## 许可证

补丁源码采用 [Apache License 2.0](LICENSE)。
