# Chinese writing guide for 超透镜 (Hyperlens)

This guide covers all Chinese text on `/cn/hyperlens/`: the interface strings in `assets/hyperlens/i18n.js`, the intro and *About the data*, and every Chinese text an LLM writes (`why_zh`, the card's `zh` fields, `name_zh`, `description_zh`, `brief_zh`). Copy this file to `hyperlens/src/hyperlens/llm/prompts/style-zh.md` and include it in every prompt that asks for Chinese.

The Chinese strings in the prototype's `I18N.zh` dictionary already follow this guide and are the reference wording. Reuse them rather than translating the English strings again.

## 1. Write Chinese, not a translation

Write what a Chinese statistician would say to a colleague who knows the field. Work out the point from the paper, or from what an interface string has to say, and say it in Chinese. The Chinese sentence does not need to follow the order or structure of the English one.

- Prefer short sentences, with one point per clause.
- Prefer verbs to nouns made from verbs: write 比较了三种重加权方法, not 进行了三种重加权方法的比较.
- Name what was done and on what. Leave out filler such as 本文、该研究、相关、一定的、有效地.

## 2. Patterns to avoid

| Avoid | Write instead |
|---|---|
| 对模型进行估计 (进行 / 作出 / 加以 + noun) | 估计模型 |
| 该方法被用于疾病网络 (被 where the active voice works) | 把这个方法用到疾病网络上 |
| 基于……的 at the start of every phrase | Say how: 用……、借助……、从……出发 |
| 通过……的方式, 在……的情况下 | 用……, ……时 |
| Noun phrases with three or more 的 | Split the phrase, or turn part of it into a verb |
| 我们 for the paper's authors | 作者, or no subject at all |
| 其, 该, 此 used again and again | Repeat the noun, or restructure the sentence |
| 的研究 / 相关研究 at the end of a direction name | Drop it |

## 3. Voice

- The owner speaks as 我: 我的论文, 引用了我, 和我隔着 2 层合作关系.
- The visitor is 你 only in features that belong to the visitor: 上次访问以来, 你的阅读清单.
- LLM texts refer to the owner's works by their labels (LADDER, CHASE) and never use 你 or 您.

## 4. Keep these in English

Theme names (Multi-Agent System), labels of the owner's works (LADDER), paper titles, author names, venues, method, model and dataset names (IRM, HDBSCAN, GPT-4o, DomainBed), and terms without a settled Chinese translation (harness, scaffold). Do not add an English gloss in parentheses after a common Chinese term.

## 5. Fixed words

Use exactly these words for the concepts of SPEC Section 1: 我的论文, 研究主题, 透镜, 视野, 范例论文, 候选论文, 深度, 核心圈 / 邻近圈 / 外围圈, 光束, 评估, 等级, 延伸 / 竞争 / 互补 / 应用 / 无, 卡片, 方向, 同行, 势头, 前沿, 空白区, 引用了我.

Field vocabulary: 迁移学习, 多源数据, 域泛化, 分布漂移, 分布外, 不变性, 重加权, 虚假相关, 捷径学习, 潜在空间模型, 超图, 枢纽节点, 社区检测, 图模型, 多智能体系统, 去中心化, 自组织, 拒答, 失败归因, 智能体评测.

## 6. Punctuation and spacing

- Chinese text uses full-width punctuation: ，。；：？！“”（）、, the ellipsis ……, and the dash ——.
- Put a half-width space between Chinese characters and Latin letters or Arabic digits: 15 篇论文, 用 IRM 估计, 近 12 个月. Put no space next to full-width punctuation.
- Dates follow the homepage, with no spaces: 2026年12月.
- Keep half-width parentheses only inside English fragments, as in `cos 0.84`.
- Never insert line breaks or extra spaces to control wrapping; the page handles line breaking (SPEC Section 2.5).

## 7. Length

| Field | Limit |
|---|---|
| `why_zh` | One sentence, at most 60 characters |
| Deep reading in `zh` | Aim for 32 characters for the headline, 88 for the brief, and 165 each for other paragraphs |
| `name_zh` | A noun phrase of at most 12 characters |
| `description_zh` | At most 60 characters |
| Daily brief | One stand-alone two-sentence item per new reading |

## 8. Examples

These pairs show the style; they do not describe real papers.

| Stiff | Natural |
|---|---|
| 该论文提出了一种基于重加权的方法来进行域泛化。 | 用重加权做域泛化，思路接近 LADDER，但权重由因果图给出。 |
| 通过对智能体之间的通信进行建模，作者实现了对失败的归因。 | 给智能体之间的通信建模，再据此找出是哪个智能体导致了失败。 |
| 这项工作对 LUMEN 进行了扩展。 | 在 LUMEN 的时变疾病网络里加入了治疗效应。 |
| 该方向的论文数量呈现出上升的趋势。 | 这个方向的论文在增加。 |
| 基于健康记录的疾病网络相关研究 | 健康记录中的疾病网络 |
| 点击以打开该论文的档案。 | 点一下，就能打开这篇论文的档案。 |
