# Stack5 移植、建置與備鏈｜2026-11-26

- 桌機 `DESKTOP-LKMLUPC` 的 live API 全程維持 PID 22180，最後 `/health` 為 loaded。兩個排程均未觸發。桌機工作目錄為 `C:\Users\User\Strata-Adrian-control\runs\stack5-20261126`。
- 從 exp8attn 的獨立 copy 移植。三個 env 預設關閉，啟用值均為 1，沿用原 dispatch 條件與既有 EXP8 優先順序。
- CUDA 修改 1／2，`src/kernels/cuda/native_mmvq.cu` 新檔 1258–1414、1422–1438、1441–1457。B6 移植 Q6_K／Q4_K／Q5_K／IQ4_XS 兩列路徑，沿用基線 Q6_K 的 scale 位置。Q80_ROWS1 重用既有一列 kernel，尊重 NO_MMVQ_ROWS2。上游 v0.2.20 的此 env 讀取限定 sm_120，本版依任務讓它可在 sm_89 明確開啟。
- CUDA 修改 2／2，`src/kernels/cuda/iq_kernels.cu` 新檔 1536–1664、2803–2833、3577–3591、3663–3670、3687–3708、3761–3767。GU_SWIGLU 帶入雙列點積 helper，保留基線支援的格式與表格配置。未引入基線沒有的 NVFP4/TQ 新格式依賴。
- 三個新路徑計數器隨既有 `STRATA_CNT` 退出輸出。最終版 opt-in parity 4／4 通過，B6=30、Q80=6、GU=16 及 168（不同測試程序）；STK 實際 smoke 設為記錄計數結果。
- 最終 `exe/strata.exe` 54,964,224 bytes，SHA-256 `90924161F6256B989EF14416229AC410D5360EC7D2757738E8E2A5224D464AC4`。
- `stack5.patch` SHA-256 `B86B0A571E9879C76618E7C01E8A8BE76952374D77D0D8C8A81A0D80E57A7C1B`，本機和桌機相同。
- 沿用 exp8attn 工具鏈、flags 和 sm_89。初版模板 CTest 7／7。最終版 `RC_STRATA=0`、`RC_BUILD=0`，完整 CTest 49／50、`RC_CTEST=8`。排程包裝器的腳本與 log 路徑失敗均已改正。
- 唯一失敗 `ple_parity` 開不到原測試要求的 `../../Q2_0/Qwen3.8-Flash-Next-GSQ-RCO-Q2_0-00002-of-00002.gguf`，另缺 `bench/micro/ple_in.bin`、`ple_out.bin`。需補原始測試資料後重跑。完整輸出見 `ctest-all.txt`。
- 速度臂共用 live cfg 5EC59F2C，明確指定 EXP_MODE=8、ATTN_DAILY=1、ROUTE_PRIOR=1.0、ROUTE_TAIL_SKIP=7。BOTH 用 live exe，STK 用新 exe，加三個 env=1 與 GDN_CONVL2=2，STKX4 再加 `--mtp-max-t 4`。
- 依 RPKL 先排 STK smoke 與 REF／FLOOR／STK 的 KL。13 prompts × 220，FLOOR/STK 用 REF token IDs 做 teacher forcing，輸出 `kl/kl_summary.json`。速度採 12 輪輪轉，每種順序 4 次，共 36 blocks，MQC 每塊 10 requests。
- 還原、watchdog、硬限從開始計 85／95／100 分鐘。還原目標 exe `F076A69645C00CE20F81240371365F6F4EE8A35963B11996F80DA33C35F031CB`、cfg `5EC59F2CC7693CC10F3F35BDBD9E703DCB80EC5E75A7FD2CF669A6FFF4D9FD2F`。120 秒做第二次核對，成功停用本鏈 WDOG 並寫 `chain_done.txt`。
- `chain_clone` 複製 66 檔，另複製四支 harness 與 13 個 RPKL prompt IDs。執行檔案修改範圍：`chain/arms.json:1–53`、兩份 `limits.json:1–7`、`chain/controller_stack5.py:1–81`、`chain/stack5_kl.py:1–68`、`chain/spboth_summary.py:1–63`。
- 其餘作用檔案修改範圍：`chain/controller_lookupchain.py:25–28`、`chain/controller_routekl.py:133–140`、`chain/register_routekl.ps1:1–21`、`chain/wdog_routekl.ps1:1–120`、`tools/stack5_build.cmd:1–49`、`tools/stack5_full.cmd:1–19`、`tools/stack5_switch_parity.cmd:1–8`。
- 51 支 Python 全數 py_compile，3 支 PowerShell 通過 parser，36-block dry-run 通過。合成資料確認 KL 每臂 2,860 rows、smoke 計數為 0 時繼續、12 輪速度摘要可產出。最終 exe 帶 52 個 live/臂參數後加 `--help` 回傳 0。
- `Strata-STACK5-PIPE`／`Strata-STACK5-WDOG` 皆 Ready，priority 2，無自動觸發，Next Run Time 空白。完整 Strata-* 清單見 `tasks-listing.txt`。`speed/`、`state.json`、`chain_started.txt`、`chain_done.txt` 均不存在。
- 檢查範圍包含兩個 CUDA 修改檔、全部 50 項 CTest、全部 51 支鏈 Python 與作用排程。建置 log 逐行掃描，大型模型未讀取；PLE capture 只搜尋桌機三個 Strata 工作根目錄的檔名，略過 Git metadata、虛擬環境與快取。實際 STK/KL/MQC 與還原留待手動觸發後驗證。
- 提交範圍為 patch、作用鏈程式與輸入、建置命令與驗證報告。桌機 main 已分岔，使用以 origin/main 為基底的 `stack5-20261126` 分支。

BLOCKED: 完整 CTest 49／50，ple_parity 缺原始 Q2_0 GGUF shard 2 與兩個 PLE capture 檔。
