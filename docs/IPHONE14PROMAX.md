# iPhone 14 Pro Max 的外觀（Dynamic Island）

## 現在可以做到的：`tools/raphael/mg-identity.sh`

iOS 是看 MobileGestalt 的答案來決定機型和介面。這個工具改的是手機上的 MobileGestalt 快取
（`CacheExtra` 覆寫，鍵名是 `base64(md5("MGCopyAnswer" + 名稱))` 的混淆形式）：

| 答案 | 混淆後的鍵 | 設成 |
| --- | --- | --- |
| `ProductType` | `h9jDsbgj7xIVeIQ8S3/X3Q` | `iPhone15,3` |
| `HWModelStr` | `/YYygAofPDbhrwToVsXdeA` | `D74AP` |
| `marketing-name` | `Z/dqyWS6OZTRy10UcmUAhw` | `iPhone 14 Pro Max` |
| `ArtworkDeviceProductDescription` | `iyT2PhM5Maf/KSfL8nGzgg` | `iPhone 14 Pro Max` |
| `ArtworkTraits` → `ArtworkDeviceSubType` | `oPeik/9e8lQWMszEjbPzng` | `2796`（14 Pro Max 的介面類型，SpringBoard 會畫 Dynamic Island） |
| `DeviceSupportsDynamicIsland` | `YlEtTtHlNesRBMal1CqRaA` | `true` |

```sh
tools/raphael/usblink.sh up                # USB 連線（WSL，見 docs/IOS18.md）
tools/raphael/mg-identity.sh show
tools/raphael/mg-identity.sh iphone14promax  # 第一次會先在手機上備份原本的快取
tools/raphael/mg-identity.sh restore         # 還原成備份
tools/raphael/mg-identity.sh revert          # 刪掉快取，讓 iOS 重新產生原廠答案
```

需要 SSH：建 root 時要把**你自己的**公鑰填進 `ios18-root.yml` 的 `ssh_pubkey`。

`tools/raphael/mg-patch.py` 也改了：以前它把 `DeviceSupportsDynamicIsland` 這種明文鍵寫進 `CacheExtra`，
但 MobileGestalt 讀的是混淆後的鍵，所以 `dynamic-island.sh` 以前寫的鍵很可能沒有效果；現在會自動轉成混淆鍵
（`--raw` 可以照原樣寫）。

## 還沒做的：真正的 14 Pro Max 螢幕尺寸

核心目前把畫面假裝成 iPhone X 的邏輯尺寸 **1125 × 2436（@3x）**，再縮放到 K20 Pro 的 1080 × 2340 面板
（patch 0061、0082b、0091、0126 等，觸控座標換算也寫在裡面）。所以套用上面的覆寫後，Dynamic Island 是畫在
iPhone X 的畫面框架上，位置和大小可能有一點偏差。

要完整變成 14 Pro Max 的版面，需要：

1. 核心：把邏輯尺寸改成 **1290 × 2796**（430 × 932 pt @3x）。剛好 1290:2796 ≈ 1080:2340（比例只差 0.04%），
   縮放到面板幾乎不會變形。要改的地方分散在十幾個 patch（畫面、縮放、觸控換算），改完要在 CI 編譯、在手機上測觸控。
2. ADT：`tools/mkadt.py --board raphael` 目前把身分設成 D22（iPhone X），要改成 D74 / iPhone15,3，
   `/product` 節點的屬性最好從 iPhone 14 Pro Max 的 IPSW 裡的 DeviceTree 複製，不要用猜的。
3. 使用者空間仍然是 iPhone XR（iPhone11,8）的 iOS 18.7.8 root；有些只在 A16 機型 root 裡的資源可能沒有。

這一步會動到很多核心 patch，必須邊編譯邊在實機上測，所以還沒做。
