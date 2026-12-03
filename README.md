# 桂桥口述史试听剪辑台

桂桥社区文化站从走访录音中选段、排片、审听和冻结展陈试听件。工作台使用 Python 3.11 标准库、SQLite 和普通浏览器表单。录音拍值是有限的合成试听数据。讲述者、具名录段和登记卡出处随占位拍保留。

## 启动与验证

在项目目录运行 `python3 -B -m web.server --db var/workspace.sqlite3 --port 8000`，打开 `http://127.0.0.1:8000/`。重复启动保留该数据库里的目录、编辑、审核和固定件。服务只在回环地址监听。

完整正常回归通过平台提供的 `python3 -B check_project.py` 执行。运行 `python3 -B -m tests.test_http` 可用独立临时库演示实际网页表单、试听及固定件领取。演示退出后临时库随测试清理。

## 一天的工作

1. 在主页登记 `examples/walk.json` 的录音 O。按顺序逐行填 `beats`，录段输入 `0:5:桥边旧景` 和 `4:8:码头回忆`，填写样例的讲述者、保管处和出处。同号同材料可重试，材料有冲突时保留原件。
2. 建一份试读稿，取 O 的 `[2,5)`，目标起拍 `3`。试听长度为六拍。前三拍缺拍，之后依次是渡口、铜铃、米船。用逐拍表核对原拍与具名录段，试一下 `[6,8)` 和越界的 `[6,9)`。
3. 另建一份取 `[0,8)` 且目标起拍为 `0` 的稿。甲标签打开本稿，填写审听起拍 `1` 和止拍 `6`。保留甲页，暂不提交。
4. 乙标签打开同稿当前页。在 `1-A` 的第 `4` 拍剪开。选择目标 `[4,8)` 的右子片，把它移到 `8`。再选该子片，把副本放到 `4`。每次提交后进入该次产生的新修订。
5. 从甲页提交静音。检查结果中的 `[1,4)` 与 `[8,10)` 为静音，并播放仍有声的 `[4,8)` 副本。另建一稿重做，在甲页提交前将已移片段从目标第 `9`、`10` 拍两处分开并删除 `[9,10)`。这次提交会保留甲页 r1 与 `[1,6)` 供核对，当前试听保持原状。
6. 在成功静音的版本播放试听，点击“确认已试听本版”。审核针对这一正式修订。更新稿有自己的审核状态。
7. 点击“冻结本版”，查看领取号及出处清单。空轨可以预览，有审核记录仍不可冻结。有占位的全静音稿可以冻结。
8. 继续编辑活稿。从主页填入旧领取号重新领取，核对固定试听和出处。使用同一数据库重开后可继续领取。

## 拍坐标与编辑规则

拍从零起算，区间左闭右开。源区间 `[s,e)` 从目标 `t` 放置后覆盖 `[t,t+e-s)`，目标拍 `p` 的原拍号是 `s+p-t`。单轨同一拍只允许一个片段，端点可以相接。剪开需在片段内部，移动避开其他片段，复制需要空闲落点。普通编辑根据所提交的当前版执行，过时请求保留正式稿。删去最后一个片段得到零拍试听。

静音以原表单所见版解释选区，原片的拍可以分落多处。剪开传递相应原拍，移动传递原片，副本独立。正式静音随片段剪开、移动和删除。复制带上复制时已有的静音，此后各自变化。原圈选中有缺拍，或任何所圈原拍已被删除，则整笔拒绝并回显原版和坐标。一个成功提交只追加一个正式修订和一个静音记录。

试听从目标第零拍展开到最后一个占位的终点。缺拍和静音都输出零样本，静音保留原拍出处。有声拍以拍值 UTF-8 编码的 SHA-256 前两字节确定整数周期，按固定相位产生同振幅的信号。每拍 1600 样本，单声道 16 位 PCM，采样率 8000 Hz。同版的覆盖汇总、试听和出处使用同一拍序。固定件中的声音和出处共同保存后才发放领取号。

## HTTP 与 Python 入口

| 方法 | 路径 | 输入和结果 |
| --- | --- | --- |
| GET | `/` | 目录、建稿、活稿和领取表单 |
| POST | `/recordings` | `recording_id`、`beats`、`speaker`、`archive`、`reference`、`excerpts` |
| GET | `/recordings?recording_id=O` | 固定录音的 JSON 数据 |
| POST | `/drafts` | `title`、`recording_id`、`source_start`、`source_end`、`target_start` |
| GET | `/drafts/<稿号>` | 工作页。可用 `rev` 选择正式修订，省略时读取稿头 |
| GET | `/drafts/<稿号>/preview.json` 与 `/drafts/<稿号>/audio.wav` | 支持相同的 `rev` 参数，分别返回逐拍数据和试听 WAV |
| POST | `/drafts/<稿号>/edit` | `revision`、`verb`、`clip_id`、`at`。动作取 `split`、`move`、`copy`、`delete`，删除省略 `at` |
| POST | `/drafts/<稿号>/mute` | `viewed_revision`、`start`、`end` |
| POST | `/drafts/<稿号>/review` 与 `/drafts/<稿号>/freeze` | `revision`。审核返回该版，冻结返回领取地址 |
| GET | `/receipts/<领取号>` | 固定件页面。其 `/audio.wav` 和 `/manifest.json` 子路径提供保存好的资源 |

POST 使用 `application/x-www-form-urlencoded`。登记成功回到目录，其余提交成功用 303 跳转到正式版或领取页。非法区间或表单返回 400，缺稿、缺版、缺录音或未知件返回 404，目标占用、过时普通编辑、原选区不完整、未审核及空轨冻结等业务冲突返回 409。

Python 入口可用 `web.server.initialize_workspace` 初始化持久库，用 `web.server.connect_workspace` 打开单个操作会话。`sources.intake.register_recording` 注册原件，`edit.drafts.create_draft` 创建初稿，`edit.revisions.get_revision` 和 `apply_edit` 读写正式稿，`edit.mutes.apply_mute` 提交按所见版解释的选区。`audition.sequence.build_sequence` 和 `audition.playback.render_wave` 提供有序试听。`publish.review.confirm_review`、`publish.freeze.freeze_revision`、`publish.receipts.read_frozen_sample` 依次确认、冻结和读取固定件。`edit.store.list_edit_facts` 与 `list_mute_records` 可核对正式变更。调用方可直接处理这些入口返回的业务异常。

## 叠化校样（三片双接缝）

固定修订上恰好三片首尾相接、全部有声的片段可开办叠化校样，契约见 `CROSSFADE.md`。实现位于 `crossfade/`（`engine.py` 帧几何/精确权重/PCM 复算，`store.py` 校样与版本持久化，`service.py` 开办、改窗冲突保护、逐窗确认与签发）和 `web/crossfade.py`（网页与 HTTP 处理）。

- 开办：原稿页的“叠化校样”表单，或 `POST /drafts/<稿号>/crossfades`（`revision`、`overlap1`、`overlap2`）。每窗为 ≥2 帧整数且不超过相邻两片较短者；成品帧长 = 三片帧长之和 − 两窗重叠量，首片起点与片内顺序保留，首片之前的空帧仍为空。
- 权重口径：窗内线性梯度过渡（`W` 帧、分母 `W-1`，窗首后片权重 0、窗末前片权重 0，内部两片皆正）；两窗重叠的共享帧把各窗原始权重按覆盖窗数归一，得到非负且合计为 1 的有效权重；每个共享帧只出一个混合样本，清单 `frames` 逐帧列出 `clip_id`、`recording_id`、`source_frame`、精确字符串 `weight`，`rule` 说明混合与取整口径，凭原录样本与权重可复算 WAV。
- 流程：`GET /crossfades/<id>` 校样页（整轨与两窗播放、帧位、逐帧贡献表、确认表单）；`state.json` 给出当前 `view` 与每窗 `start/end/heard/confirmed`；`audio.wav?view=`、`window.wav?window=&heard=`、`manifest.json?view=` 提供资源，旧 `view/heard` 地址仍交付其所指听样。
- 规则：改窗只针对未确认窗；候选新版本若改变任一已确认窗的帧位、声音或逐帧贡献，整笔 `409` 并回显当前校样与确认，原记录不变；过期 `heard` 确认返回 `409`；两窗均确认后 `POST .../freeze`（`view`）才 303 到 `/receipts/<领取号>`，固定清单另含两份 `confirmations`，领取 WAV 与所见校样同字节，重开库可续办、可按号复领、重复签发返回同一领取号。
- 校验：`python3 -B -m unittest tests.test_crossfade -v` 覆盖 `CROSSFADE.md` 三条夹具剧本与状态码矩阵；`python3 -B -m examples.crossfade_proof_demo` 用临时库走完整网页链并打印三条剧本证据；`python3 -B check_project.py` 运行全部 30 个回归测试。
