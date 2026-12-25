# lhc-prospective

澳门六合彩固定模型的**纸面前瞻验证**。这里不是投注建议，也不承诺盈利或必中。

手机仪表盘（启用 GitHub Pages 后）：  
https://lucklonglong.github.io/lhc-prospective/

## 这个仓库在验证什么

- 多条固定尾数、7码内生肖、六肖押特码候选，用同一批未来开奖分别记分。
- 每条记录在开奖前登记，开奖后只填 `hit` / `miss`，不改公式或窗口。
- 六肖押特码的理论基准上限为 `25/49 = 51.0204%`；7码内一个四码生肖组或0尾的理论基准为 `47.1719%`；7码内一个五码生肖组或1–9尾的理论基准为 `55.3896%`。
- 目标、基准、样本量以 [`prospective/protocol.md`](prospective/protocol.md) 为准。

此前的大样本搜索没有得到经多重检验、跨期和跨市场稳定复现的高准确率模型。此仓库用于未来数据的严格验证，不用于自动下注。

## 自动运行

[`.github/workflows/daily.yml`](.github/workflows/daily.yml) 在 GitHub 云端定时运行：

- 北京时间每天 **00:25** 主运行；
- 北京时间每天 **00:55** 幂等补跑；
- 也可在 Actions 页面手动 `Run workflow`。

每次运行 `prospective/run_daily.py`：

1. 从公开接口抓取澳门最新开奖；
2. 校验号码、特码、期号与日期连续性；
3. 结算 `prospective/forecast_log.csv` 中同一期的待定行；
4. 用冻结的8个模型登记下一期；
5. 更新 `prospective/status.json` 和手机页面 `docs/index.html`；
6. 把结果提交回仓库。

数据异常或网络失败时，脚本记录 `error` 并停止结算，不会猜结果、修改预测或自动下注。

## 首次启用 GitHub Pages

1. 打开仓库 **Settings → Pages**。
2. **Build and deployment → Source** 选 **Deploy from a branch**。
3. **Branch** 选 `main`，目录选 `/docs`，点 **Save**。
4. 等 Actions 完成一次运行后，打开：  
   https://lucklonglong.github.io/lhc-prospective/

免费账号的 Pages 需要公开仓库，因此这个仓库和其中的验证记录都是公开的，不含密码或访问令牌。

## 数据与状态

- `prospective/forecast_log.csv`：唯一预测与结算台账，开奖前登记。
- `prospective/macau_history.json`：从已核验历史数据初始化，后续只追加通过校验的新开奖。
- `prospective/status.json`：最近一次自动运行的状态。
- `prospective/automation_log.jsonl`：运行事件日志。
- `prospective/protocol.md`：冻结的验证协议与多重比较说明。
- `docs/index.html`：由脚本根据台账自动生成的手机页面。

**重要：** 这里记录的是验证过程，不是对开奖的可靠预测。不要把历史命中率或短期领先当作下注依据。
