# 桂桥叠化校样

原工作台的录音登记、建稿、剪开以及普通审核和领件见 README.md。叠化校样绑定开办时所选的正式修订，普通活稿继续编辑时仍可打开该校样。原工作页可开办，校样页可播放、改窗、逐窗确认和签发，并显示当前帧范围及已确认状态。

## 帧与出处

WAV 沿用 8000 Hz 单声道 16 位 PCM，每帧是一个采样。帧号从零起，区间左闭右开。首片之前已有的空拍仍为空。相邻片在成品中重叠的区间就是对应的接缝窗。每窗首帧对应后片的权重为零，末帧对应前片的权重为零。窗除首末帧外的每一帧，对应该窗的两片都须有正贡献。单片区逐样本保留声音。清单列每个实际参与的片段、录音、录音内原帧号及有效权重，并说明混合及取整口径。凭原样本与清单权重的加权和，按该口径取整，应能得到实际成品样本。

## 网页和资源地址

提交沿用原工作台的 `application/x-www-form-urlencoded`。以下 `id` 是校样号，`window` 取 `1` 或 `2`。修改只针对未确认窗。`view` 和 `heard` 由页面或状态资源提供，分别对应当前整轨所见及本校样指定窗的听样所见。确认使用 `heard`，改窗和签发使用 `view`。已经失效的资源地址若仍可读取，交付的是该地址所指听样。无法交付原听样时返回 409。

| 方法 | 地址 | 表单或结果 |
| --- | --- | --- |
| POST | `/drafts/<稿号>/crossfades` | `revision`、`overlap1`、`overlap2`。成功后 303 到校样页 |
| GET | `/crossfades/<id>` | 校样页，含整轨和两处听样的播放地址及当前确认 |
| GET | `/crossfades/<id>/state.json` | `draft_id`、`revision`、`length_frames`、`view` 和两项 `windows`。每项有 `window`、`start`、`end`、`heard`、`confirmed` |
| GET | `/crossfades/<id>/audio.wav?view=…` | 整轨 WAV |
| GET | `/crossfades/<id>/window.wav?window=…&heard=…` | 对应接缝窗 WAV |
| GET | `/crossfades/<id>/manifest.json?view=…` | 对应整轨的出处清单 |
| POST | `/crossfades/<id>/overlap` | `view`、`window`、`frames`。成功后 303 到校样页 |
| POST | `/crossfades/<id>/confirm` | `window`、`heard`。成功后 303 到校样页 |
| POST | `/crossfades/<id>/freeze` | `view`。成功后 303 到 `/receipts/<领取号>` |

签出的 `/receipts/<领取号>/audio.wav` 和 `/receipts/<领取号>/manifest.json` 供复领。叠化出处 JSON 包含 `draft_id`、`revision`、`length_frames`、`rule` 和 `frames`。`rule` 说明混合及取整口径，`frames` 按输出帧号排列，从第零帧起每帧一项。每项为贡献记录数组，空拍为 `[]`。贡献记录含 `clip_id`、`recording_id`、`source_frame` 和 `weight`。`weight` 是精确权重字符串，可用 `"1"` 或 `"1/4"` 这样的值。固定件清单另含 `confirmations`，每条列出 `window`、`start`、`end` 与所确认的 `heard`。普通固定件沿用原清单。

## 三片夹具

在原网页登记录音 O，拍值按行填 A、B、C，任选合法的讲述者、保管处及出处。建稿取源 `[0,3)` 放在目标第 0 拍，在第 1 和第 2 拍各剪一次。`python3 -B -m examples.crossfade_seed` 可通过普通网页链办理同样的素材。普通固定件为 4800 帧。

- 两窗均填 1200 帧。整轨 2400 帧，首窗 `[400,1600)`，次窗 `[800,2000)`。整轨第 1000 帧有三条贡献，对应原录第 1000、2200、3400 帧。两窗在同一整轨位置的样本与整轨相同。只确认首窗时签发返回 409。两窗确认后可领取同一声音和出处，重开后可复领。
- 另开校样，首窗 1200、次窗 400。确认首窗后把次窗改为 200，首窗确认保留。此前次窗的听样已失效。把次窗改成 1200 则返回 409，回显仍在用的校样与确认。
- 将录音三行拍值都换成 `9` 并另开一份相同布局的稿。首窗 1200、次窗 400 时确认首窗。次窗扩大为 1200 后，首窗声音会碰巧相同，但末片在首窗内新增了贡献，仍须拒绝这笔修改。
