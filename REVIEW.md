# 臺灣法規引用複核

兩輪複核均使用同一批 2026 年 11 月 27 日的官方資料，涵蓋 11,809 部法規。最新版 99 份 Lean 檔全部編譯通過，18 項 Python 回歸測試通過。

| 引用結果 | 初版 | 第一次複核 | 最新版 |
| --- | ---: | ---: | ---: |
| 目標存在 | 238,509 | 242,846 | 243,843 |
| 缺漏候選 | 5,611 | 4,877 | 4,900 |
| 未解析 | 6,053 | 5,025 | 3,911 |
| 待查合計 | 11,664 | 9,902 | 8,811 |

第二次複核對照同一條、項、款以及片段結束位置。前次未解析中，有 957 筆的目標已能定位並在快照中找到，46 筆已定位但快照中仍缺目標，另外 111 筆在相同位置不再產生引用。其中包含清除「共同項目」「連同目錄」等文字誤判。重新抽取也會發現此前漏抓的引用。

## 第二次複核修正

- 《海難救護機構設立及管理辦法》第 19 條第 1 項第 2 款，在第 3 目中兩次引用「前目」。新版保留來源的目號，兩次都能對到同款的第 2 目。[來源條文](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=K0080013&flno=19)
- 《原住民族委員會所管特定非公務機關資通安全管理作業辦法》第 2 條的「本法施行細則第六條」，可用授權依據確認指的是《資通安全管理法施行細則》，並已核對第 1 項和第 2 項。[來源條文](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=D0130040&flno=2) · [目標條文](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=A0030303&flno=6)
- 《總統副總統選舉罷免法施行細則》第 2 條的「本法第二條」，可用母法名稱和官方資料中的制定日期註記區分新舊同名資料。新版定位到民國 84 年制定的法規代碼，並核對該法規快照的第 2 條。[來源條文](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=D0020054&flno=2) · [目標條文](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=D0020053&flno=2)

## 第一次複核案例

- 《電子簽章法》第 20 條的原第 4 條第 3 項、第 6 條第 3 項、第 9 條第 2 項，均已對到民國 90 年 11 月 14 日的官方歷史版本，並納入 Lean 檢查。整部法規 28 筆引用皆可找到目標。[第 20 條](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=J0080037&flno=20) · [歷史版本](https://law.moj.gov.tw/LawClass/LawOldVer.aspx?pcode=J0080037&ldate=20011031)
- 《民法》第 625 條的「前條第二項所列第一款至第四款」全部指向第 624 條第 2 項。新版修正了款號範圍先前被掛到來源條文的問題。[第 625 條](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=B0000001&flno=625) · [第 624 條](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=B0000001&flno=624)
- 《中華民國憲法》第 30 條第 2 項省略項號的第三款、第四款均承接第 1 項。《中華民國憲法增修條文》第 4 條也有一筆同類情況。兩部法規在新版的缺漏候選和未解析均為零。[憲法第 30 條](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=A0000001&flno=30) · [增修條文第 4 條](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=A0000002&flno=4)
- 《公務人員因公涉訟輔助辦法》第 13 條引用本法第 24 條之 1 第 1 款第 2 目，新版已查到該目。[來源條文](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=S0120002&flno=13) · [目標條文](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=S0120001&flno=24-1)
- 《中華民國刑法施行法》第 9 條引用快照中已刪除的刑法第 239 條，原文處理的是刑法施行前的法律關係。這筆已註記為過渡規定，仍須按照適用時點核對舊版。[來源條文](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=C0000002&flno=9)
- 《民法》第 1053 條的「前條第一款、第二款」仍值得查考。按條序前一條是第 1052 條之 1，該條無款，而第 1052 條第 1 項有這兩款。[第 1053 條](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=B0000001&flno=1053) · [第 1052 條之 1](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=B0000001&flno=1052-1)

## 剩餘案例

[複核清單 CSV](results/review.csv)涵蓋 8,811 筆剩餘結果，含片段、上下文、來源版本、條文網址及分類。6 個逐案複核紀錄對應 7 筆引用。其他列由程式依理由與資料狀態分類。[機器可讀統計](results/summary.json) · [Lean 編譯紀錄](results/verification.txt)

3,911 筆未解析中，2,408 筆涉及歷史版本或舊法規名稱，720 筆缺少明確的相對引用對象，其他 783 筆涉及跨法名稱、別名、引用層級或範圍。仍需依各案補足版本或上下文證據。已定位的 4,900 筆缺漏候選，也須對照原文與適用版本才能判定是否為法規引用錯誤。
