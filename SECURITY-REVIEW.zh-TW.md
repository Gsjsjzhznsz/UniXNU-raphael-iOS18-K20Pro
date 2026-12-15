# 安全審查與修改紀錄

- 對象：`Gsjsjzhznsz/UniXNU-raphael-iOS18-K20Pro` 的 `main` 分支，2026-12-13 下載的原始碼壓縮檔（488 個檔案，沒有 git 歷史）。
- 這份副本：從上游原始碼壓縮檔匯入（沒有上游的 git 歷史），下面列的修改都在這個 repo 裡。

## 發現

| 等級 | 發現 | 處理 |
| --- | --- | --- |
| **高** | `tools/raphael/chlorophyll/prebuilt/id_ed25519.pub` 是作者的 SSH 公鑰（`raphael-ios-key-20261123`）。`ios18-root.yml` 和 `macos15-desktop-root.yml` 會把它寫進 root 的 `/var/root/.ssh/authorized_keys`，dropbear 以 root 在 port 22 監聽。**持有對應私鑰的人可以用 root 登入任何用這個 CI 建出來的系統。** | 檔案已刪除；兩個 workflow 都改成**只**放你在 `ssh_pubkey` 輸入的公鑰，沒填就完全沒有 `authorized_keys`。 |
| 高 | `root_tweaks18.ssh()` 會把新金鑰**附加**到舊的 `authorized_keys`，舊金鑰會一直留著；在 CI 上還會拿 runner 自己的 `~/.ssh/*.pub`。 | 改成只寫一把金鑰（取代，不附加）；沒有金鑰時刪掉 `authorized_keys` 和 dropbear 的 launchd 工作，port 22 沒有人監聽；CI 上不再拿 runner 的金鑰；拒絕私鑰。 |
| 中 | `tools/raphael/flash-rec-auto.sh` 預設下載作者 release 裡**未簽署**的 recovery 映像，用 root `dd` 寫進 recovery 分割區。 | 改成必須自己指定 `IMG_URL` 和 `IMG_SHA256`（只刷你自己 CI 建的映像）。 |
| 中 | 不是從原始碼建置的二進位：`prebuilt/` 的三個 Chlorophyll dylib、`berga_tools.py` 從 `ry-diffusion/Bergamota` release 下載的 dropbear/dash/toybox、越獄用的 Procursus/Sileo/TrollStore/ldid。 | 沒有改。越獄元件有釘選 SHA-256、來自官方來源；其他的無法從這裡驗證，見下方建議。 |
| 低 | `jailbreak.py` 寫死作者電腦路徑 `/Users/zesmoi/.ssh/known_hosts_ios18`。 | 改成 `~/.ssh/known_hosts_ios18`。 |
| 資訊 | `docs/HANDOFF-ANTIGRAVITY.md` 是作者交接給另一個 AI 工具的筆記，有作者機器的路徑和裝置序號 `45c2b4ec`。 | 沒有金鑰或 token，保留。 |

**沒有找到**：私鑰、GitHub token、API key、`curl | sh`、反向 shell、遙測或回傳資料的程式。
核心 log 走 USB 送到 `192.168.7.1:5140`（你的電腦）；USB 網路預設 DNS 是 1.1.1.1 / 8.8.8.8，預設路由經過電腦。

## 新增功能

| 功能 | 檔案 | 測試狀態 |
| --- | --- | --- |
| 核心層封鎖中國大陸 IP 進出（IPv4/IPv6、NAT64/6to4） | `xnu/patches-11215/sweet_geoblock*.{c,h}`、`0302-*`、`tools/geoblock/`、`xnu.yml`；說明 `docs/GEOBLOCK.md` | 產生器與比對邏輯 37 項通過；patch 能乾淨套用；核心編譯與實機**未測** |
| iPhone 14 Pro Max 身分 + Dynamic Island（MobileGestalt） | `tools/raphael/mg-identity.sh`、`mg-patch.py`；說明 `docs/IPHONE14PROMAX.md` | 用假的快取 plist 測過；實機**未測** |
| 透過 USB 重開機／進 fastboot／進 recovery／關機，以及 halt 時真正關機 | `xnu/patches-11215/sweet_usbctl.{c,h}`、`0303-*`、`tools/raphael/phonectl.py`；說明 `docs/USBCTL.md` | patch 鏈能套用、語法檢查通過、`phonectl` 對假手機測過；核心編譯與實機**未測**。需要開機參數 `sweetctl=<金鑰>`，只接受 ue0 上來自 192.168.7.1 的指令 |

## 其他要求的現況（老實說）

- **越獄環境**：原本就有。`mkroot-full.py` 的 `jb` 階段預設開啟：Procursus rootless bootstrap + Sileo 2.5.1 + TrollStore 2.1.1，
  都有釘選 SHA-256。沒有改。
- **Wi-Fi**：還不能用，沒有修。作者的紀錄（`docs/DUALBOOT-STATUS-20261119.md`）顯示射頻和驅動已經能掃到 14 個網路、`wifid` 有在跑，
  但「設定」的 Wi-Fi 頁面還是灰的，卡在 iOS 18 要的 `IO80211SkywalkInterface` 介面和 CoreWiFi 的能力判斷。這需要在實機上反覆測試，沒辦法在沒有手機開機的情況下修好。
- **儲存空間**：根卷改成直接建成整個 userdata 的大小（`size` 預設 `215437m`，這支手機 userdata 是 210.40 GiB）；
  順便修了 `split_for_abl.py` / `simulate_flash.py` 處理 FILL 區段的 bug，FILL 區段上限 1 GiB。手機上線上擴充不可行（根卷沒有 journal）。
  說明 `docs/STORAGE-AND-PERSISTENCE.md`。CI 實際建 210 GiB 根卷還沒跑過。
- **持久化**：`tools/raphael/flash-ios18.ps1 -Persistent` 把開機映像寫進 boot 分割區，手機就能自己開進 iOS；recovery 留給 TWRP 救援。
  腳本用假的 fastboot 測過；實機還沒刷。
- **刷機**：**還沒刷**。這個專案沒有可以直接刷的完整映像：核心要在 macOS CI 編譯，iOS root 要用 Apple IPSW 在 Linux CI 建，都需要你自己的 GitHub fork 跑 workflow。
  這台電腦目前也沒有 `fastboot`/`adb`/`git`。

## 建議的下一步

1. 把這份副本推到**你自己的** GitHub repo（私人的也可以），依序跑 `xnu.yml` → `firmware-only.yml` → `ios18-root.yml`（`ssh_pubkey` 填你自己的公鑰）。
2. 刷機前：備份 `persist`、`modem`、`efs`/`fsg` 等分割區（Wi-Fi MAC、校正資料），先用 `fastboot boot` 測試，不要一開始就刷進 boot。
3. 第一次開機檢查 `sysctl kern.sweet_geoblock`，照 `docs/GEOBLOCK.md` 做實機測試。
4. 想信任 `prebuilt/` 的 dylib 的話，先跟上游 `bgmtl-20261025` release 的壓縮檔比對 SHA-256。
