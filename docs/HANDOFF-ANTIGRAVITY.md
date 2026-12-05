# Antigravity 交接：raphael 上的 macOS 15.3 / UniXNU

日期：2026-12-05
设备：Redmi K20 Pro / Mi 9T Pro，代号 `raphael`，序列号 `45c2b4ec`，SM8150，Adreno 640
仓库：https://github.com/Gsjsjzhznsz/UniXNU-raphael-iOS18-K20Pro
本地可写副本：`/vol3/1000/项目/work/macos-port/repo`
原项目：`/vol3/1000/项目/hackios`（`admin:600`，当前 Harness 用户无法直接写入）

## 一、已确定的版本

选择 **macOS 15.3 Sequoia，build 24D60，Darwin 24.3.0，xnu-11215.81.4**。

原因：仓库现有 Heartwood 内核就是 xnu-11215.81.4；`.github/workflows/xnu.yml` 默认 `macos_version=15.3`；266 个 SWEET/raphael 补丁按 15.x/xnu-11215 编写。15.4+、macOS 14/13/12/11 都需要重新移植内核补丁。

官方/公开记录：

- macOS 15.3 = Darwin 24.3.0 = xnu-11215.81.4~3：https://github.com/golang/go/issues/71678
- UniXNU raphael 设备列表：https://unixnu.com/devices/models/raphael
- 同型号独立 raphael 记录：https://unixnu.com/devices/raphael-guowenye
- sheng 上 macOS 实机参考：https://unixnu.com/devices/sheng-macos

## 二、已经完成并验证的工作

### 1. macOS 15.3 BaseSystem 素材

IPSW：`UniversalMac_15.3_24D60_Restore.ipsw`

关键成员：

- `022-18354-074.dmg.aea`：822 MB，BaseSystem/Recovery
- `044-60011-069.dmg.aea`：9.26 GB，OS/System volume
- `044-59996-071.dmg.aea`：5.03 GB，SystemOS cryptex
- `044-60074-073.dmg`：23 MB，AppOS cryptex

已实测：AEA 解密、dmg 读取、APFS 解析、2.6 GB BaseSystem 树解出；`SystemVersion.plist` 为 macOS 15.3 / 24D60；`launchd`、`dyld`、`sh` 和 978 MB `dyld_shared_cache_arm64e` 存在。

### 2. HFS Recovery root CI

Workflow：`.github/workflows/macos15-root.yml`

成功 run：`46478919099`

产物：`macos15-recovery-root`，artifact id `15404934573`。

构建方式：

1. range 下载 822 MB BaseSystem AEA；
2. `ipsw fw aea` 解密；
3. 7z 读取 dmg 内 APFS；
4. 复制到 6 GiB case-sensitive HFSX 卷 `MACOSRX`；
5. 添加 `com.unixnu.macosbringup.plist`；
6. 对 HFS 中全部 Mach-O 做 arm64e PAC 指令改写和重签；
7. fsck.hfsplus 检查。

### 3. XNU kernel

Workflow：`.github/workflows/xnu.yml`

最近成功 run：`46473525185`（带 SIGILL 代码窗口 panic 诊断）

较早成功 run：`46409552849`（普通 DEVELOPMENT/SWEET kernel）

最近 kernel artifact：run `46473525185` 的 `xnu-kernel`，artifact id `15388993461`。

### 4. 手机实测结论

- Android/TWRP/fastboot 链路可用；fastboot 31.0.3 和 34.0.5 可用。
- `fastboot boot` 能启动 UniXNU；USB CDC-ECM 曾成功枚举为 `1209:0001`。
- UFS 根设备参数 `rd=ufsroot0` 实际指向 `/dev/block/sda30`（userdata），不是 `iosroot`。
- TWRP 读到 userdata 头部为 HFSX：1024 偏移是 `HX 00 05`。
- 之前写错 `iosroot` 时，内核看到 `unknown Volume Signature : 1020`；这是 F2FS/userdata 头，不是 HFS 根。
- 使用 userdata 后，根挂载成功，`launchd` exec 也成功。
- 先遇到 `EBADARCH`，原因是启动参数漏了 `sweetarm64e=1`；加上后越过该阶段。
- 后续遇到：`initproc failed to start -- exit reason namespace 2 subcode 0x4`，即 SIGILL。
- SIGILL 诊断屏幕最终读到：`pc 0x1a53ade20 insn 0xd65f0fff`；`0xd65f0fff` 是 RETAB。
- 共享缓存剥离版中 RETAB 已为 0；进一步发现原来的 `strip_tree.py` 只调用 `pacstrip.sign()`，只重签不改写指令，导致普通 Mach-O（包括 dyld）仍有 PAC。已修复为先 `process_slice()` 改写，再重签。

## 三、关键修复

最后两个重要 commit：

- `d138a20`：`strip_tree.py` 真正改写 Mach-O 指令；修正 HFS `st_ino=0` 导致文件去重跳过的问题。
- `20ab72a`：residual LDRAA/LDRAB 仅提示，不把数据区残留当失败。

相关工具：

- `tools/macos/strip_tree.py`：遍历 HFS root，真实改写 PAC 指令，然后对非 kext 重签；kext 只改写不重签，因为 ldid 拒绝 MH_KEXT_BUNDLE。
- `tools/macos/mk-kernel-swap.py`：把 CI kernel 替换进 64 MiB GUACESP FAT 的 `EFI/UniXNU/Payloads/kernel.macho`。
- `tools/macos/set-boot-args.py`：修改 `EFI/UniXNU/unixnu.toml` 的 `args` 行。
- `tools/macos/cache-symbolize.py`：根据 dyld `.map` 解析未加 slide 的地址。
- `tools/macos/flash-userdata.sh`：TWRP 下卸载 userdata 后，通过 adb exec-in 把 raw HFS 镜像写入 `/dev/block/sda30`，并回读前 64 MiB 校验。

关键启动参数必须包含：

```text
debug=0xc serial=3 cpus=8 keepsyms=1 -v -recovery rd=ufsroot0 wdt=-1
sweetusb=2 sweetusblog=1 ufsrw=1 rootrw=1 sweetlog=0
sweetfb_noconsole=0 sweetfb_mdoconsole=1 sweetpanel=0 sweetfb_hz=30 sweetgpu=0
gic_timer_irq=19 launchd_unsecure_cache=1 sweetarm64e=1
unentitled_ios_sim_launch=1 launchd_disable_all_timeouts=1
```

## 四、当前最重要的判断

下一次应使用**成功 run 46478919099 的 root artifact**，而不是早期 artifact `15374647568` / `15380416903`。早期镜像中的 `/usr/lib/dyld` 仍有 1362 个 RETAB；修复后的 `strip_tree.py` 本地测试显示 dyld RETAB 为 0，launchd/sh/xpcproxy residual 为 0。

最后一次成功构建的 root artifact 下载后，解压 zstd 分片，再转 sparse：

```bash
zstd -d macos15-recovery.img.zst.part-aa -o macos15-recovery.img
python3 tools/renegade/img2simg.py macos15-recovery.img macos15-recovery.simg
```

在 TWRP 中写 userdata：

```bash
tools/macos/flash-userdata.sh macos15-recovery.img
```

然后重新进 fastboot，使用用**最新 SIGILL/window kernel**装配的 boot image：

```bash
fastboot boot boot-macos-*.img
```

如果仍出现 SIGILL，继续使用 panic 屏里的 `w_m2/w_m1/insn/w_p1/w_p2` 五个机器字，在所有 root Mach-O 和 dyld cache 中做精确字节搜索；不要按运行时 pc 直接套 map，因为 dyld 有 ASLR slide。

## 五、注意事项

- 只操作 raphael 序列号 `45c2b4ec`；不要操作 opal `Y5V8YP8X75O75LG6`。
- 现在没有需要继续执行的刷机动作；用户决定转到本地 Antigravity。
- 不要把 GitHub token、sudo 密码或 SSH 私钥写进交接文档；凭据应由用户在本地重新配置。
- 仓库工作副本当前有未跟踪目录 `research/` 和未跟踪的 `tools/macos/set-boot-args.py`；在 Antigravity 继续前先检查 `git status`，只提交明确需要的文件。
- 用户要求目录工整，临时镜像放 `/tmp`，项目文档放 `docs/`，工具放 `tools/macos/`。

## 六、推荐 Antigravity 第一轮动作

1. 读取本文件和 `docs/MACOS15.md`。
2. 检查 `git status`、最新 `main`、run `46478919099` artifact。
3. 下载并验证最新 root，检查 `/usr/lib/dyld`、`/sbin/launchd`、`/bin/sh` 的 PAC residual。
4. 检查 `strip_tree.py` 是否在 CI 日志中输出 `stripped=985 unsigned=6 failed=0`，并确认 residual 仅为数据区 LDRAA/LDRAB。
5. 只在用户明确把手机置于 fastboot 后再刷 userdata；优先 `fastboot boot`，不要刷 boot 分区。
6. 若仍失败，先收集 panic 屏完整机器码窗口，再做一次定位。
