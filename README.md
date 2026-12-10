# tw-law-lean

用 Lean 4 檢查臺灣法規的條、項、款、目與表格列次。工具讀取法務部全國法規資料庫的整批 JSON 或個別「所有條文」頁面，抽取本法與跨法引用，輸出可編譯的 Lean 證明和逐筆 JSON 報告。用法參考 [jp-law-lean](https://github.com/eightman999/jp-law-lean)。

資料涵蓋 **11,809 部法規、218,519 條未標記刪除的條文**。99 份 Lean 檔全數通過，核對 **250,188 筆已解析引用**。[驗證結果](RESULTS.md) · [逐案複核與修法建議](REVIEW.md)

## 重現結果

需要 Python 3.10 以上及 Lean 4.27.0。Python 部分只用標準函式庫。若使用 [elan](https://github.com/leanprover/elan)，它會從專案根目錄的 `lean-toolchain` 選擇版本。

```sh
python3 -m tw_law_lean fetch --bulk all
python3 -m tw_law_lean generate --bulk data/ChLaw.zip --bulk data/ChOrder.zip \
  --aliases examples/aliases.json --history examples/historical/links.json \
  --structure examples/structure/sources.json --batch-size 120 \
  --out build/latest --allow-missing
python3 -m tw_law_lean verify --out build/latest
python3 -m tw_law_lean audit --out build/latest \
  --findings examples/review-findings.json
```

`fetch --bulk law` 下載法律，`fetch --bulk order` 下載命令。可將已保存的官方 ZIP 或單獨解壓的 JSON 傳給 `generate --bulk`。兩個來源的所有法規都能作為引用目標，位置參數則選擇要產生哪些法規的報告。例子使用 `--allow-missing`，讓全量掃描產生結果後可接續編譯。省略時，存在缺漏候選會回傳 1，解析或資料錯誤回傳 2。

只檢查《電子簽章法》，並保留整批資料供跨法比對。

```sh
python3 -m tw_law_lean generate J0080037 \
  --bulk data/ChLaw.zip --bulk data/ChOrder.zip \
  --history examples/historical/links.json --out build/signatures
lean build/signatures/J0080037.lean
```

也可以下載個別 HTML 快照，供離線重現或比對。相同法規同時出現於整批檔案與 `--data` 時，採用 HTML 快照。`--aliases` 讀取法規別名對應表。別名可直接對應目標法規代碼，也可依來源法規代碼指定目標。[別名清單](examples/aliases.json)

```sh
python3 -m tw_law_lean fetch J0080037 --data data/html
python3 -m tw_law_lean generate J0080037 --data data/html --out build/signatures-html
python3 -m unittest discover -s tests -v
```

## 引用報告與證明

- 每部法規的 JSON 記錄來源法規版本、條項款位置、引用片段、片段在正規化文字中的字元起訖、來源與目標條文網址。HTML 的 SHA-256 對應下載原檔。整批資料的 SHA-256 對應該法規 JSON 記錄按鍵排序並移除欄位間空白後的 UTF-8 編碼。
- `exists` 表示目標存在，`missing` 表示模型中找不到指定的條、項或款，`unresolved` 包含舊版本、未載入法規或缺少明確先行詞等情況。一個範圍展開成多筆目標，統計包含每次出現的引用。
- 支援中文與阿拉伯數字、枝條、有明確起訖的範圍、部分省略列舉、前條與前項等相對引用、已載入的法規名稱及常見的「以下簡稱」。前條與次條按照未標記刪除的條號排序，款引用省略項時，明示條號下的任一項有該款即視為存在。
- `manifest.json` 彙整各部法規的版本與數量並指向對應 Lean 檔。Lean 使用 `native_decide` 重新計算已解析的引用是否存在，並核對 Python 報告的判定。引用抽取、先行詞推定與法律解釋仍須對照原文。
- 整批檔案含已廢止或部分條文尚未施行的法規。生效備註與廢止註記保留在報告中。支援阿拉伯或中文數字所標示的目。支援法規中的「目之 1」等編號。附件、附表與未取得的歷史版本列為需查資料。部分省略語或排版可能漏抓或誤判。

`--history` 接受官方歷史版本。條文明載議決或公布日期時，按法規及日期查核對應版本。明指修正公布前版本的引用可依沿革所載的版本關係核對。修正時刪除的條文可依該次修正的刪除清單核對。個案對應指定來源版本、條項與引用片段。如果引用沿革所載的舊法名稱，Lean 核對該名稱下各個收錄版本的條項位置。逐筆 JSON 的 `versions` 欄附各版本的網址與判定。使用 `audit` 產生附有條文位置、上下文與版本證據的待查清單。

`--structure` 接受官方網頁的條項切分及完整條文 PDF 的表格列次。工具核對法規名稱、版本與原文，並記錄網頁或 PDF 的 SHA-256。表格列次取自清單中的轉錄，Lean 分別檢查條文款次與表格列次。

## 法案修正指示

`lint` 讀取修正前的法務部 HTML 快照，以及由修正條文對照表轉錄的 JSON。它會檢查增訂、修正與刪除的目標，並在提供 `old` 時核對舊文字。可用整條或指定項、款，檢查以同一基準版本逐筆進行。

```sh
python3 -m tw_law_lean lint --code J0080037 \
  --base data/html/J0080037.html --bill examples/amendments.json \
  --report build/amendments.json
```

[範例指示](examples/amendments.json) 使用《電子簽章法》民國 113 年修正版本作為基準，內容為操作示範。立法院的對照表需先轉錄成以上格式。

## 來源與授權

資料來源為法務部全國法規資料庫的整批 JSON、個別條文頁面與完整條文 PDF，以及立法院法律系統的歷史版本。[中文法律整批 JSON](https://law.moj.gov.tw/api/Ch/Law/JSON) · [中文命令整批 JSON](https://law.moj.gov.tw/api/Ch/Order/JSON) · [立法院法律系統](https://lis.ly.gov.tw/lglawc/lglawkm) · [法務部政府網站資料開放宣告](https://law.moj.gov.tw/Service/Copyright.aspx)

程式以 [Apache 2.0](LICENSE) 授權。
