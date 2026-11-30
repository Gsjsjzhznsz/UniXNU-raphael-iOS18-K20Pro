# macOS 移植：版本决策与 M0 结果（raphael / SM8150）

日期：2026-11-30　状态：决策 + M0（素材流水线）已在本机验证一半，CI workflow 已写好

## 0. 结论

**移植 macOS 15.3 Sequoia（build 24D60，Darwin 24.3.0，xnu-11215.81.4，arm64/arm64e）。**

这是唯一不需要重开内核分支的版本：本仓库的 Heartwood 内核正是 xnu-11215.81.4（`xnu.yml` 的 `macos_version` 默认
`15.3`，README 徽章 iOS 18.7.8 同版本号）。用户态 dyld / libSystem / IOKit 类名 / 私有 KPI 与内核天然对齐，
266 个补丁直接复用。

## 1. 版本矩阵

| macOS | build | Darwin | xnu | 能否直接复用本仓库内核 |
| --- | --- | --- | --- | --- |
| 15.0 | 24A335 | 24.0.0 | xnu-11215.1.10 | 同 11215 线，补丁小改 |
| 15.1 | 24B83 | 24.1.0 | xnu-11215.41.3 | 同上 |
| **15.3** | **24D60** | **24.3.0** | **xnu-11215.81.4~3** | **完全一致（CI 就这么编）** |
| 15.4+ / 26.x | 24E… / 25… | 24.4.0+ | 新 xnu 系列 | 要重新移植 |
| 14 Sonoma | 23… | 23.x | xnu-10002.x | 重做内核分支 |
| 13 Ventura | 22… | 22.x | xnu-8792.x | 重做（归档 ios16 分支是 8796，不是 8792） |
| 12 Monterey | 21… | 21.x | xnu-8020.x | 重做 |
| 11 Big Sur | 20… | 20.x | xnu-7195.x | 重做 |
| 10.15 及更早 | — | — | 6153 及更早 | x86_64 only，SM8150 跑不了 |

依据：`.github/workflows/xnu.yml`（只有 15.x = xnu-11215.81.4 这一条线）、`xnu/patches-11215/0019-stage-libpthread.sh`
与 `0026-stage-hfs.sh`（自检 `xnu-11215 (macOS 15.x)`）、macOS 15.3 的 `uname` 样本
（[golang/go#71678](https://github.com/golang/go/issues/71678)：`Darwin 24.3.0 ... xnu-11215.81.4~3`）。

**x86_64 路线排除**：Kryo 485（Cortex-A76/A55）是 ARMv8.2，没有 PAC；只能跑 arm64/arm64e 用户态，而 arm64 版 macOS
从 11.0 起只有 Apple Silicon 用户态。

## 2. M0 已核实的事实（本机实测）

镜像 `UniversalMac_15.3_24D60_Restore.ipsw`（16,532,796,141 B）：

| 成员 | 大小 | 用途 |
| --- | --- | --- |
| `044-60011-069.dmg.aea` | 9.26 GB | OS（系统卷，APFS） |
| `044-59996-071.dmg.aea` | 5.03 GB | Cryptex1,SystemOS |
| `044-60074-073.dmg` | 23 MB | Cryptex1,AppOS |
| `022-18354-074.dmg.aea` | 822 MB | BaseSystem（恢复系统） |
| `044-60100-072.dmg` | 182 MB | RestoreRamDisk |

流水线（本机已跑通前三步，root 用户态 2.6 GB 已解出）：

```
remotezip.py 取单个成员 → ipsw fw aea 解密（key 来自 IPSW 内 BuildManifest.plist）
  → 2.46 GB dmg → dmg2img → 2.52 GB raw（GPT，一个 APFS 分区，NXSB 在 0x4420，start=34 扇区）
  → apfs-fuse/7z 读卷 → 2.6 GB macOS 恢复系统树
```

- `SystemVersion.plist`：`macOS 15.3` / `24D60`。
- `/sbin/launchd`、`/usr/lib/dyld`、`/bin/sh` 都在；`dyld_shared_cache_arm64e` 978 MB。
- 所有 Mach-O 都是 **arm64e**（cputype `0x100000c`，subtype `0x80000002`）→ `tools/renegade/pacstrip.py` 适用。
- 注意：恢复系统卷是 **APFS**（不是 HFS）。所以 M1 的 root 要么给内核补 APFS（大工程），要么把树复制进 HFS
  镜像（renegade 在做 iOS 18 根时已经这么干过）。恢复卷**没有 SSV**，这条路是通的。

## 3. 与 iOS 18 的差异（真正的工作量）

| 缺口 | iOS 现状 | macOS 15.3 需要 | 计划 |
| --- | --- | --- | --- |
| 根文件系统 | HFS+（`0026-sweet-builtin-hfs`） | 系统卷 APFS + SSV | M1 用 HFS 镜像装恢复系统树（无 SSV）；完整系统卷再决定 APFS kext 注入或扁平化 |
| 平台身份 | iPhone XR（`0059`） | Apple Silicon：`AppleARMPlatformExpert`、`AppleSMC`、`AppleAOP`、`AppleDCP`、`AppleANS`、`AppleSART` | 先沿用 iPhone 身份让 launchd 起来；再换 `MacBookPro18,3` / `VirtualMac2,1` 身份（IPSW 里 `DeviceTree.j180dap.im4p` 是真 Mac 的 DT，可作 `/product` 属性来源） |
| 显示 | `sweet_fb` = `IOMobileFramebuffer` | `IOFramebuffer` / `IOGraphics`，WindowServer 要 Metal 3 | M1 先 `-s` 单用户；图形后置 |
| 电源/热 | iowatchdog 补丁 | `powerd` / `thermalmonitord` 依赖 SMC | stub SMC |
| 内存 | 6 GB | 15.3 官方最低 8 GB（不强制） | 可跑，重 swap |

## 4. 分阶段与验收

| 阶段 | 内容 | 验收 |
| --- | --- | --- |
| M0 | 素材流水线（已通前 3 步）、CI workflow | `7z`/apfs-fuse 拿到 15.3 恢复树 |
| M1 | 恢复树 → HFS 镜像（`macos15-root.yml`）；内核 + ADT 用现有 iPhone 身份；`-recovery -s rd=ufsroot0` | 串口/UDP 日志出现 `Darwin Kernel Version 24.3.0 ... xnu-11215.81.4`，`/sbin/launchd` 起来，打印 `UNI-MACOS-BRINGUP-OK` |
| M2 | launchd / libsystem_secinit / configd / IOKit；USB ECM + SSH + 日志 | `launchctl list` 有输出，SSH 可登 |
| M3 | SMC/ANS/SART stub；完整系统卷（APFS 或扁平化 HFS）；软件 framebuffer | `sw_vers` 正确，不 panic 30 分钟 |
| M4 | `IOFramebuffer` stub → WindowServer 软件合成 | 出现 `loginwindow` 画面 |

M1 是"能不能成"的判据；M1 过了，剩下都是驱动工程量。

## 5. CI

`.github/workflows/macos15-root.yml`（新增，Ubuntu 跑，sudo 可用）：

1. 只取 822 MB 的 BaseSystem 成员（`tools/remotezip.py`），`ipsw fw aea` 解密；
2. `dmg2img` → GPT → `dd` 出 APFS 分区 → `apfs-fuse` 只读挂载；
3. 建 6 GiB HFSX 镜像（`mkfs.hfsplus -s`），`rsync -aHAX --numeric-ids` 把恢复树灌进去；
4. 加 `com.unixnu.macosbringup` LaunchDaemon（打印 `UNI-MACOS-BRINGUP-OK` + `sw_vers`）；
5. `tools/macos/strip_tree.py` 对全树 arm64e 做 PAC 剥离 + ad-hoc 重签（ldid 由 jailbreak.py 固定版本下载）；
6. `fsck.hfsplus` 检查，zstd 压缩后分片上传 artifact。

## 6. 当前阻塞

- 本机写权限：`/vol3/1000/项目/hackios` 属 `admin:600`，本会话用户 `Harness` 写不进；本文件的仓库版本在
  `/vol3/1000/项目/work/macos-port/repo`（可写副本）。合并回项目需要一次
  `sudo chown -R Harness:Users /vol3/1000/项目/hackios`。
- CI 需要把 workflow 推到仓库（当前未提交，等确认）。
- 上机需要手机（当前未连接）。

## 7. M0 产物（2026-11-30 19:47，CI run 46412332933）

- 镜像：`macos15-recovery.img`，6 GiB HFSX（case-sensitive）卷 `MACOSRX`
- sha256 `e4f99f88f4ff204078431cec53dc990060e669b0a36056a71d5b77d06d98e57d`
- 内容：2.6 GB macOS 15.3 恢复系统树 + `Library/LaunchDaemons/com.unixnu.macosbringup.plist`
- PAC：`stripped=985 unsigned=6 failed=0`（6 个 kext 只改写不重签：ldid 拒绝 MH_KEXT_BUNDLE）
- CI `fsck.hfsplus` 报 OK；本机 Debian 的 fsck 报 `HasFolderCount flag needs to be set`（Linux 写入 HFS 的
  已知装饰性问题，内核挂载不受影响，renegade 的 `hfsroot_owners.py` 可以后补）
- artifact：`macos15-recovery-root`，846,656,403 B，zstd 单块

内核：CI run 46409552849（xnu.yml, 15.3 / DEVELOPMENT / SWEET）产物 `xnu-kernel`（68 MB）。

## 8. M1 上机件（2026-11-30 19:58 备好）

| 文件 | 大小 | sha256 |
| --- | --- | --- |
| `/tmp/macroot/macos15-recovery.img` | 6 GiB HFSX | `e4f99f88f4ff204078431cec53dc990060e669b0a36056a71d5b77d06d98e57d` |
| `/tmp/boot/boot-macos-recovery.img` | 70,631,424 B（CI 内核 + 改好的 unixnu.toml） | 见下方 `sha256sum` |

启动参数（写进 FAT 的 `EFI/UniXNU/unixnu.toml`）：

```
debug=0xc serial=3 cpus=8 keepsyms=1 -v -recovery rd=ufsroot0 wdt=-1 sweetusb=2 sweetusblog=1
sweettouchdelay=20 sweettouchboard=1 ufsrw=1 rootrw=1 sweetlog=0 sweetfb_noconsole=0 sweetpanel=0
sweetfb_hz=30 sweetgpu=0 gic_timer_irq=19 launchd_unsecure_cache=1
```

刷机（手机在 fastboot）：

```bash
fastboot flash iosroot /tmp/macroot/macos15-recovery.img   # 覆盖 iOS 18 根（CI 可重建）
fastboot boot  /tmp/boot/boot-macos-recovery.img           # RAM 启动，先不碰 boot 分区
```

判读：USB CDC-ECM 在 ~9 s 出现 → `tools/raphael/usblink.sh log` 抓 UDP 5140；出现
`Darwin Kernel Version 24.3.0` 说明内核是 15.3 的；出现 `UNI-MACOS-BRINGUP-OK` 说明 launchd 已经跑起来。
