# 抽取规则与取值优先级

> 对应代码：`scripts/mxw/extract.py`、`ledger.py`、`lexicon.py`。改行为先改这里再改代码。

## 1. 通道与置信度

| 通道 | 来源 | 置信度 | 为什么 |
|-|-|-|-|
| `log` | 训练/评估日志 | 0.92 | 记录的是**实际执行**的值，不是计划值 |
| `env` | `requirements.txt` / `environment.yml` | 0.90 | 环境清单本身即证据，能证明「有清单」 |
| `config` | yaml/json/toml/ini | 0.86 | 计划值；可能被命令行覆盖 |
| `table` | csv / markdown 表格 | 0.72 | 二手汇总，可能滞后于配置 |
| `code` | py/sh 的默认值、常量 | 0.60 | 默认值常被 config 覆盖，只在别处缺失时生效 |
| `prose` | 论文初稿正文 | 0.40 | **待核对项**，不是事实来源 |
| `derived` | 由其他条目计算 | 0.70 | 公式写在 `snippet` 里，可复核 |

同一 canonical key 命中多通道时，按 `log > env > config > table > code > prose` 取显示值，**其余全部保留**在 `sources`（最多 6 条）。

## 2. 键名归一

1. 小写 + 去非字母数字（`weight_decay` → `weightdecay`）。
2. 精确命中同义词表（`lexicon.ALIAS_INDEX`）。
3. 含 `.` 的配置键取**叶子名**再查（`train.lr` → `lr` → `train.learning_rate`）。这一步是必需的：短别名（`lr`、`wd`、`bs`）无法在模糊匹配中存活。
4. 仍不中则做后缀/前缀/包含匹配，取最长别名（≥4 字符）。

匹配不到的参数不进账本——宁缺勿错。

## 3. 各通道的识别式样

**配置**：先按扩展名整体解析再扁平化；解析失败则退化为逐行 `key = value` / `key: value`。`[section]` 作为前缀。布尔转 `true/false`，列表用 `; ` 连接。

**代码**：
- `add_argument("--lr", type=float, default=1e-4)` → `train.learning_rate`，定位到**真实行号**（整篇 `re.finditer`，不按行拼接，避免错位）。
- 全大写常量 `BATCH_SIZE = 32`。
- `manual_seed(42)` / `set_seed(42)` / `random_state=42`。
- `torch.bfloat16` → 精度；`"cuda:0"` → 设备。
- `.sh` 或含 `python `/`torchrun` 的行里的 `--flag value`。

**日志**：
- `k=v`、`k: v`（排除含 `http` 的值）。
- `NVIDIA A100-SXM4-40GB`、`Intel Xeon ...`。
- 库版本：**必须含至少一个点**且库名不能紧跟 `=` 或 `:`——否则 `device=cuda:0` 会被误读成 CUDA 0。
- `epoch 30/30` → 轮数；`total training time: 2h38m` → 秒；`best val macro_f1: 0.7734` → 指标候选；`commit: a1b2c3d`。

**表格**：管道表与 CSV，表头即参数名，行号为定位。

**正文**：`批大小为 32`、`learning rate of 1e-4`、`trained for 30 epochs`、`repeat 3 times`。只用于交叉核对，不用于取值。

## 4. 冲突分级

| 情形 | severity | 处理 |
|-|-|-|
| 同名参数两处数值不同（`lr: 1e-4` vs `lr: 2e-4`） | `conflict` | 正文不取任一值 |
| 正文数字与配置/日志不符 | `conflict` | 正文按材料取值改写，冲突留档 |
| 不同原始名的同义参数数值不同（`batch_size` vs `per_device_train_batch_size`） | `review` | 可能是合法差异（是否含梯度累积），取高优先级值并在表内标注 |

判定容差 `1e-6` 相对误差；`1e-4` 与 `0.0001` 视为相等，`87.3%` 与 `0.873` 视为相等。

## 5. 派生值

只在**证据完整**时派生，并显式标注：

- `data.size`：各子集规模齐备时求和，`source` 写成 `derived ← logs/train.txt#L4`。
- `data.split`：从 `8:1:1` 这类比例或子集规模推断，`channel` 沿用发现它的材料通道。

派生值不覆盖已有直接观测。

## 6. 不改写原则

- 单位不做换算（`2 h 38 min` 不会变成 `9480 s` 写进正文，只在账本里存秒数供比较）。
- 精度不做提升（材料写 `0.786` 就不写成 `0.7860`）。
- 拼写不统一（`AdamW` 与 `adamw`）时保留首次出现的写法，另一处记为同源。
