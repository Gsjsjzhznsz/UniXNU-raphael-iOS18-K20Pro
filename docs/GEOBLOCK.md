# 封鎖中國大陸 IP（核心層 geoblock）

## 做了什麼

`xnu/patches-11215/sweet_geoblock.c`（patch 0302）在 XNU 核心裡註冊兩個 IP 過濾器（`netinet/kpi_ipfilter.h`），
開機時在 `bsd_init` 掛上，比任何網路介面和使用者程式都早：

| 方向 | 規則 | 效果 |
| --- | --- | --- |
| 進來 | 來源 IP 在中國大陸網段 | 封包在送到任何 socket 前就丟掉：中國 IP 連不進手機（包括 SSH），也回不了封包 |
| 出去 | 目的 IP 在中國大陸網段 | 封包丟掉，送出的程式收到 `EPERM`（Operation not permitted）：手機連不到中國 IP |

IPv4 跟 IPv6 都有。IPv6 位址如果夾帶 IPv4（NAT64 `64:ff9b::/96`、6to4 `2002::/16`），也會拿夾帶的 IPv4 去比對。

網段表在**編譯核心時**由 `tools/geoblock/mk_geoblock_cn.py` 產生：

- 來源：APNIC delegated 統計檔（`https://ftp.apnic.net/stats/apnic/delegated-apnic-latest`），透過 HTTPS 下載，
  再用 APNIC 一起發布的 MD5 檢查。
- 只收國碼 `CN`、狀態 allocated/assigned 的紀錄。**香港（HK）、澳門（MO）、台灣（TW）是不同國碼，不在表裡。**
- 合併、排序後寫成 `sweet_geoblock_cn.h`，核心用二分搜尋比對。
- 有合理範圍檢查（IPv4 位址總數、網段數），下載不完整或格式變了的話 **CI 會直接失敗**，
  不會產生一個沒有過濾功能的核心。

## 開關與狀態

- 預設開啟。開機參數 `geoblock=0` 可以關掉（console 會印出 `SWEET GEOBLOCK: OFF`）。
- 狀態（手機上用 root）：

```sh
sysctl kern.sweet_geoblock               # 1 = 兩個過濾器都掛上了
sysctl kern.sweet_geoblock_dropped_in    # 丟掉的進來封包數
sysctl kern.sweet_geoblock_dropped_out   # 丟掉的出去封包數
sysctl kern.sweet_geoblock_v4_ranges kern.sweet_geoblock_v6_ranges kern.sweet_geoblock_source
```

開機 log（UDP 5140）會有一行 `SWEET GEOBLOCK: active (...)`。

## 在手機上驗證（還沒做過，第一次開機請照做）

```sh
sysctl kern.sweet_geoblock                       # 應該是 1
nc -z -w 3 114.114.114.114 53; echo $?           # 中國大陸的公共 DNS：應該立刻失敗（Operation not permitted）
nc -z -w 3 1.1.1.1 53; echo $?                   # 非中國：應該成功（有網路的話）
sysctl kern.sweet_geoblock_dropped_out           # 數字應該增加
```

## 限制（請一定要知道）

- **還沒在實機上跑過。** 已測試的是：網段表產生器、比對邏輯（`tools/geoblock/tests/run_tests.sh`，37 項）、
  patch 能乾淨套用（`git apply`、`patch -p1`）、核心檔案對著替身標頭的語法／型別檢查。真正的 xnu-11215 編譯
  要在 macOS CI（`xnu.yml`）跑。
- 過濾器掛在 `ip_input`/`ip_output`、`ip6_input`/`ip6_output`，一般 BSD socket 的流量都會經過。
  iOS 的 Skywalk 使用者空間網路堆疊有沒有可能繞過這兩層，在這個移植上**還沒驗證**；上面的實機測試就是用來確認的。
- 以 IP 封鎖本來就有極限：透過非中國 IP 的 VPN、代理、CDN 轉送的連線擋不到；網段表只在編譯核心時更新。
- 這只防網路連線。真正的保護是**不要讓任何人有登入金鑰**：作者的 SSH 金鑰已經移除，
  見 `SECURITY-REVIEW.zh-TW.md`。
