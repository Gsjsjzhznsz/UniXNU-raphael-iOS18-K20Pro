# 透過 USB 控制手機：重開機、進 bootloader、進 recovery、關機

給無人值守測試用：電腦可以叫手機重開機、回到 fastboot、進 recovery 或關機，不需要 SSH，
也不需要碰手機。

## 組成

| 部分 | 檔案 | 作用 |
| --- | --- | --- |
| 核心 | `xnu/patches-11215/sweet_usbctl.c`（patch 0303） | 在 USB 網路（ue0）的 UDP 5141 收指令；關機時發 PSCI SYSTEM_OFF |
| 電腦 | `tools/raphael/phonectl.py` | 送指令；手機在 fastboot 時改用 fastboot 指令 |
| 已經有的 | `sweet_reboot.c`（patch 0137） | 重啟原因（bootloader / recovery / normal）＋ PS_HOLD 重置 |

## 開機參數（加進開機映像的 boot-args）

| 參數 | 意思 |
| --- | --- |
| `sweetctl=<金鑰>` | 開啟 USB 控制。金鑰 8 到 64 個字元，只能用 `A-Z a-z 0-9 . _ -`。**沒有這個參數就不會開** |
| `sweetpoweroff=0` | 不要在 halt 時關機（預設會關機） |
| `sweetreboot=bootloader` | （0137 本來就有）核心 panic 時自動重啟回 fastboot，方便連續測試 |

產生金鑰（在電腦上，存在你自己的環境變數，不要放進 repo）：

```sh
python3 -c "import secrets; print(secrets.token_urlsafe(24))"
export SWEETCTL_KEY=<上面印出來的值>
```

## 使用（在有 USB 網路的地方跑，也就是 WSL + usbipd，見 docs/IOS18.md）

```sh
tools/raphael/usblink.sh up
python3 tools/raphael/phonectl.py status        # ios / fastboot / not found
python3 tools/raphael/phonectl.py ping
python3 tools/raphael/phonectl.py bootloader    # 重開機進 fastboot
python3 tools/raphael/phonectl.py wait fastboot
python3 tools/raphael/phonectl.py reboot        # 手機在 fastboot 時會改用 fastboot reboot
python3 tools/raphael/phonectl.py recovery
python3 tools/raphael/phonectl.py poweroff      # 關機（fastboot 模式下小米 bootloader 沒有關機指令）
```

`FASTBOOT` 環境變數可以指定 fastboot 的路徑（WSL 裡可以用 Windows 的 `fastboot.exe`）。

## 安全設計

只有**全部**符合才會執行：

1. 開機參數有 `sweetctl=<金鑰>`；
2. 封包是從 USB 介面 `ue0` 進來的（`IP_RECVIF`），來源是電腦端的 `192.168.7.1`；
3. 金鑰正確（固定時間比對）。

所以 Wi-Fi 上的其他裝置、手機上自己跑的程式，都觸發不了。不符合的封包完全不回應。
另外 geoblock 也會先把中國大陸 IP 的封包擋掉。

重開機走正常的關機流程（通知程式、同步並卸載檔案系統），再用 0137 的 PS_HOLD 重置，
所以不會像拔電那樣傷到 HFS 根卷。

## 關機的改變

這個板子原本**沒有關機**：halt 只會停在那裡空轉（螢幕還亮著、繼續耗電）。
現在 `sweet_usbctl_init()` 會設定 `PE_halt_restart`，平台在 halt 最後一步會呼叫它，
發出 PSCI SYSTEM_OFF。這也讓 iOS 的「滑動來關機」真的會關機。`sweetpoweroff=0` 可以恢復舊行為。

## 已測試／未測試

- 已測試：patch 0302 → 0303 用 `git apply` 和 `patch -p1` 都能依序套上；`sweet_usbctl.c` 對著替身標頭的語法／型別檢查
  （arm64 路徑，smc 組語另外替換）；`phonectl.py` 對一個講同樣協定的假手機（狀態、bootloader、poweroff、錯誤金鑰不回應、等待逾時）。
- **未測試**：真正的 xnu-11215 編譯（macOS CI）、手機上的實際行為。特別是 SM8150 的 TrustZone 對 PSCI SYSTEM_OFF 的反應
  只能在實機上確認；如果它沒有關機，log 會印 `PSCI SYSTEM_OFF returned`，然後跟以前一樣停住。
