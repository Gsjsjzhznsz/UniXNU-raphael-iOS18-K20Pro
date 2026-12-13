# 儲存空間與持久化（K20 Pro 256 GB）

## 手機的實際數值（2026-12-13 用 fastboot getvar 讀取）

| 項目 | 值 |
| --- | --- |
| product | raphael |
| unlocked | yes |
| userdata | `0x3499DBF000` = 225,919,627,264 B = 210.40 GiB（ext4） |
| boot / recovery | 128 MiB / 64 MiB |
| A/B | 沒有（`current-slot` 不存在） |
| max-download-size | 768 MiB |

## 儲存空間：根卷直接建成整個 userdata 的大小

原本 `ios18-root.yml` 只建 20 GiB 的 HFS+ 根卷，iOS 只看得到 20 GiB，其餘 190 GiB 用不到。

**為什麼不在手機上擴充**：HFS+ 的線上擴充（`HFSIOC_RESIZE_VOLUME` → `hfs_extendfs`）要求卷宗有 journal，
沒有就回 `EPERM`（已讀 Apple hfs-677 原始碼確認）。但 Renegade 刻意建**沒有 journal** 的根卷，因為
`hfsroot_owners.py` 要離線修改 catalog。所以只能一開始就建成大的。

**做法**：`ios18-root.yml` 的 `size` 預設改成 `215437m`（userdata 減 16 MiB，210.39 GiB）。
多出來的空間不會變成要傳的資料：

1. `hfs_trim.py` 把空閒區塊清成零；
2. `img2simg.py` 把全零區塊編成 **FILL**（手機自己寫零），不是 DONT_CARE，所以不會留下舊資料；
3. 新增：每個 FILL 區段最多 1 GiB。有些高通 bootloader 用 32 位元算「區塊數 × 區塊大小」，超過 4 GiB 會溢位；
4. `split_for_abl.py` 照樣切成 32 位元 fastboot 送得動的分片。

**順便修掉的 bug**（原作者的流程都先跑 `make_dense.py` 展開成 dense 映像，所以沒碰到）：

- `split_for_abl.py`：FILL 區段讀成 12 位元組（應該是 16，還有 4 位元組的填充值），之後每一段都錯位。
- `simulate_flash.py`：同樣的 12/16 錯誤，而且把 FILL 當成「沒寫入」（實際上是寫入填充值）。
- `verify_pieces.py`：檢查 FILL 一定是 16 位元組的零值；覆蓋表改用 bytearray（2 億個區塊的映像也不會吃光記憶體）。

## 持久化：開機映像寫進 boot 分割區

iOS 根卷本來就在 userdata 上，資料會保留；但目前每次開機都要電腦執行 `fastboot boot`。
`tools/raphael/flash-ios18.ps1` 加上 `-Persistent` 會把開機映像寫進 **boot** 分割區，手機就能自己開進 iOS：

- 系統放在 userdata，所以 Android 本來就開不起來，boot 分割區拿來放 iOS 開機映像最直接；
- **recovery 不動**：建議放 TWRP，電源＋音量上可以進去救援；
- fastboot（電源＋音量下）永遠進得去，`fastboot flash boot <原廠 boot.img>` 就能還原；
- 搭配 USB 控制（docs/USBCTL.md）：`phonectl.py bootloader` / `recovery` / `poweroff`。

## 刷機腳本 `tools/raphael/flash-ios18.ps1`（Windows）

```powershell
.\tools\raphael\flash-ios18.ps1 -Fastboot C:\path\to\platform-tools\fastboot.exe -Pieces .\pieces -BootImage .\boot-raphael-ios18.img
```

寫入前會檢查：只有一台 fastboot 裝置、product = raphael、已解鎖、根卷放得進 userdata、開機映像放得進 boot、
每個分片都是 sparse 映像、`ORDER.txt` 和檔案一致；然後要你打 `ERASE` 才會開始（`-Yes` 跳過）。
分片照倒序寫入。預設只暫時開機（`fastboot boot`），`-Persistent` 才寫 boot 分割區。

## 已測試／未測試

- 已測試（WSL，5 GiB 的稀疏替身映像）：`img2simg` 的 FILL 上限、`simg2img(img2simg(raw)) == raw`、
  `split_for_abl` → `verify_pieces` 通過，三種錯誤（少一片、改一個位元組、非零 FILL）都被 `verify_pieces` 擋下。
- 已測試（假的 fastboot）：`flash-ios18.ps1` 的倒序寫入、`-Persistent`、機型不符／少分片／沒打 ERASE 都不寫入。
- **未測試**：`simulate_flash.py` 的修改（WSL 沒有 numpy）；210 GiB 根卷的 CI 實際建置（時間、磁碟）；
  手機 bootloader 對大量 FILL 區段的寫入速度；boot 分割區不加 AVB footer 能不能開（recovery 需要，boot 應該不用，
  因為 boot 的雜湊在 vbmeta 裡，解鎖狀態下驗證失敗會放行）。
