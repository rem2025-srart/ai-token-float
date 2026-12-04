# AI Token 浮窗

桌面右侧的置顶浮窗，用来看每天在各 AI 平台用了多少 token。柱状图在窗口里动画显示。用量和密钥都只存在本机。

## 怎么启动

需要 Windows 10/11、Python 3.10 或更高版本，以及系统里的 Edge WebView2（一般已经自带）。

双击 `run.bat`。没有装过依赖时，它会自动执行 `pip install`。

也可以自己运行：

```
pip install -r requirements.txt
python app.py
```

窗口没有边框，按住顶部日期和合计数字可以拖动。右上角可以收起、打开账号、记一笔、最小化、关闭。最小化后缩进任务栏，点任务栏图标再显示，位置和收起状态都还在。收起后变成窄条，只留今日总数。如果双击后没有窗口，看 `data\startup.log`。

## 自动同步

点右上角「账号」。能自动的平台各有一行：保存密钥后可以马上同步。启动后会同步一次，之后每 10 分钟一次，失败只显示中文错误，不关掉窗口。

密钥写在 `data/accounts.json`，和 `data/usage.json` 分开。不要把密钥发给别人。

| 平台 | 要填什么 | 写入哪里 |
| --- | --- | --- |
| OpenAI API | 组织 Admin Key，不是普通 `sk-` | OpenAI 列，今天的 completions + embeddings token |
| Claude API | 组织 Admin Key（`sk-ant-admin…`） | Claude 列 |
| Claude Code | 不用密钥，勾选读取本机日志 | Claude 列。和 API 同时开着时两份相加；有一份失败就不改这一列 |
| OpenRouter | Management Key，不是普通调用 Key | 只有 UTC 日期等于本机今天时写入 token；旁边显示剩余额度 |
| Cursor 团队 | 团队 Enterprise 的 Admin API Key（dashboard → API Keys，范围 `admin:*`） | Cursor 列的近 7 天 token，外加按需花费额度条 |
| Cursor 本机登录 | 不用填密钥。账号里勾选「使用本机已登录的 Cursor」 | 读本机已登录状态，向 `api2.cursor.sh` 查当前用户。按天柱子只来自事件时间戳；本账期合计和套餐额度只显示在 Cursor 专区，并写明「本账期，不是今天」。和团队 Key 同时开时，柱子以团队为准 |
| DeepSeek | API Key | 只显示余额，不改柱子。官方没有按天 token |
| DeepSeek Harness | 不用密钥，勾选读取本机日志 | 单独的 DS Harness 列。只统计本机日志里真实出现的 usage，按事件时间的本机日期写入。没有额度上限，不画消耗比例 |
| Kimi | 国内站 API Key | 只显示余额，不改柱子 |
| 火山方舟 | Access Key ID 和 Secret Access Key，不是推理 API Key | 豆包列，北京时间今天的推理 token |

参考过这些开源做法，但没有把浮窗换成它们：ccusage 读本机 Claude Code 日志；new-api、one-api、LiteLLM 是在自己的代理网关里记账。

## 只能手记

- ChatGPT 网页、豆包网页：网页产品没有用量接口。
- Gemini：没有按天用量接口，单次回复里的 token 数不能当成今天的合计。
- 通义：控制台能看用量，没有用 API Key 查询按天 token 的公开接口。

点「记一笔」仍然可以追加或改今天的数。同一列如果后来自动同步成功，会用这次同步结果盖掉该列今天的手记，其他列不动。Cursor 和 DeepSeek Harness 会连同近 7 天一起写入。第一次真实同步成功后，示例数据会被清掉。

Cursor 和 Harness 在总柱状图下面各有一块，两套数据不会写进同一天。

Cursor 个人用量走 `POST https://api2.cursor.sh/aiserver.v1.DashboardService/`，登录态来自本机 `state.vscdb`，不把 token 写进 `usage.json`。`GetFilteredUsageEvents` 的 `timestamp` 是 Unix 毫秒（也兼容秒），按本机日期计入当天柱子；`inputTokens`、`outputTokens`、`cacheReadTokens`、`cacheWriteTokens` 相加，为零的模型不画消耗。`GetCurrentPeriodUsage` 的 `billingCycleStart` / `billingCycleEnd` 和 `planUsage`（套餐已用、上限，单位是美分）只表示本账期。`GetAggregatedUsageEvents` 不传日期时是本账期按模型合计，同样只放在 Cursor 专区，文案写明「本账期，不是今天」，不会记到周期开始那天。套餐上限画在额度条的轨道上；已用为 0 就不画消耗。团队 Admin API 是 `https://api.cursor.com` 的 `/teams/filtered-usage-events` 和 `/teams/spend`，时间也是毫秒。近 7 天柱子：团队 Key 开着时用团队的；只有本机登录、且事件能对上本地日期时，才用个人的。同步失败不改上次成功且日期正确的数字。登录失效时界面用中文说明，不编造今天的数。

DeepSeek 云端只有 `GET https://api.deepseek.com/user/balance`，返回余额，没有按天、按模型的额度。DSH 的用量在本机日志：没设 `DSH_HOME` 时是 `%USERPROFILE%\.dsh\sessions`，设了就是该目录下的 `sessions`。文件是 `session.vN.jsonl` 或 `.jsonl.zstd`。只计 `assistant/message`（以及同一步的最后一次 usage）里的 `inputTokens`、`outputTokens`、`cacheReadTokens`、`cacheWriteTokens`；`reasoningTokens` 已含在输出里，不重复加。日期用事件的 `time`（毫秒）换成本机日。没有额度上限，不画消耗比例。默认日志是 zstd，Python 3.14 才能直接解开；解不开就报错并保留旧数。

Claude Code 和 ccusage 读的是本机 `.claude/projects` 里的 jsonl，只进 Claude 列。Codex 若另有本机会话日志，也不并进 Cursor 或 DSH 的某一天。组织级 pooled usage 需要另一把 Organization API Key 和组织 ID，这里不接。

第一次打开不再把示例数字写进某一天。旧的示例日如果还标着示例、又没有手记，启动时会从 `usage.json` 清掉，避免它看起来像某一天的真实消耗。

## 数据文件在哪

`data/usage.json` 是每天的 token，`data/accounts.json` 是密钥和上次同步结果。日期键是本机日期，格式 `YYYY-MM-DD`。删掉 `usage.json` 再启动，会重新生成一份示例数据。
