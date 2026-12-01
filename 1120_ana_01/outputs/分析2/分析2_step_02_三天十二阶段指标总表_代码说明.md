# 分析2 步骤 02：三天十二阶段指标总表——代码说明

> **2026-11-24方向纠正：** 原步骤记录基于此前给出的相反充放方向，方向性标签和结论已失效。正确顺序为第一次放电、第一次充电、第二次放电、第二次充电；阶段时间和原始数值不变。当前正式图表、统计表及方向纠正总结果说明优先于本文旧方向性叙述。


## 一、代码在本步骤中的作用

### 1. 要支持的任务结果

本步骤代码把公共处理后的 T2/T3/T4 秒级对齐数据转换为 12 行阶段宽表，并把同一内存结果原子写为 CSV 和分组 Markdown。独立验证脚本重新读取正式产物，检查字段、主键、数值范围、T4 缺测约束、既有积分基线、四分段离散闭合、Markdown 完整性和 12 个源文件哈希。

代码不生成转速分箱表或图，不修改原始 CSV，也不改变既有阶段配置。

### 2. 涉及文件总览

| 文件路径 | 新建/修改 | 职责 | 本步变化 |
| --- | --- | --- | --- |
| `thermal/1120_ana_01/thermal_round1_data.py` | 修改 | 公共只读加载、清洗、对齐和积分 | `load_liquid` 增加环境温度字段 `sGlTm_T_AmbtT → ambient_c` |
| `thermal/1120_ana_01/analyze_thermal_stage_metrics.py` | 新建并扩展 | 计算 12 阶段指标并生成 CSV/Markdown | 实现 131 字段合同、边界规则、四分段统计和原子发布 |
| `thermal/1120_ana_01/validate_thermal_analysis2.py` | 新建 | 独立回读验证 | 验证正式产物、既有能量基线、T4 缺测及源哈希 |

### 3. 执行流程与文件关系

`analyze_thermal_stage_metrics.py` 调用 `thermal_round1_data.load_day`，依次加载 T2、T3、T4。公共模块负责 BMS UTC 转北京时间、电表 NUL 内存清理、T3 同秒聚合、BMS/液冷到电表主轴的 0.6 秒最近邻对齐和基础派生字段。分析脚本再按 `DAY_CONFIGS` 的 12 个固定阶段计算宽表，并同时渲染两种格式。

`validate_thermal_analysis2.py` 不复用分析脚本中的计算结果对象，而是从磁盘重新读取 CSV、Markdown、既有统计 JSON 和审计 JSON；只有固定字段顺序通过 `stage_table_columns` 共享，防止写出和验证使用不同字段合同。

## 二、逐文件代码解释

### 1. `thermal/1120_ana_01/thermal_round1_data.py`

#### `load_liquid(config)`

- 原职责：从液冷高频 CSV 只读加载时间、电池进出水温度和压缩机实际转速，统一转为 `datetime64[ns]` 和数值类型；
- 本步变化：在 `usecols` 中增加 `sGlTm_T_AmbtT`，重命名为 `ambient_c`，并纳入缺失数审计；
- 设计理由：开始热状态要求液冷机环温。把字段放在公共加载器中，可以继续复用既有时间解析、排序和 0.6 秒对齐，不在新脚本重复读取大文件；
- 兼容性：既有绘图函数只读取原来的列，多一列不会改变曲线或统计。实际运行后，基础绘图和 T4 扩展的两个验证配置均通过。

### 2. `thermal/1120_ana_01/analyze_thermal_stage_metrics.py`

#### 常量与 `stage_table_columns()`

- 固定输出文件名、2.1 秒连续性上限、60 秒边界窗口、结束后峰值最小 30 秒窗口和 80% 覆盖门槛；
- `QUARTERS` 明确定义 Q1～Q4 的能量进度边界，`PROGRESS_POINTS` 固定为 25/50/75/100；
- `stage_table_columns()` 按步骤01字段合同生成 131 个有序字段。模板字段在此展开，CSV 和验证器共享该顺序；
- 本步新增的 `post_stage_temperature_coverage_pct` 用于说明结束后峰值为什么可用或不可用。

#### `_epoch_seconds(series)` 与 `_finite_mask(frame, columns)`

- `_epoch_seconds` 显式把时间转为纳秒再除以 1e9，避免 pandas 3 内部时间单位变化导致积分倍率错误；
- `_finite_mask` 要求一个域的所有指定字段同时为有限数，用于温度、液冷或电表联合覆盖率及边界取值。

#### `_valid_interval_duration_s(...)` 与 `_coverage_pct(...)`

- 覆盖率按相邻时间区间累计，而不是按有效行数比例；
- 只有区间两端都有效、时间不倒退且间隔不超过 2.1 秒，才计入有效时长；
- `_coverage_pct` 用有效时长除以阶段或观察窗口实际时长，最大限制为 100%。缺测不补零。

#### `_time_weighted_mean(frame, column)`

- 使用相邻有效端点的梯形面积除以有效时长，得到时间加权平均；
- 不跨 NaN 或大于 2.1 秒的缺口；
- 用于阶段水温、四分段压缩机平均转速和液冷平均功率，避免高频/低频样本数量差异造成简单行均值偏置。

#### `_positive_energy_kwh(frame, column)`

- 对已经转成正向消费口径的功率按实际时间差做梯形积分；
- 跳过无效端点和长缺口，除以 3600 得到 kWh；
- 用于液冷和可观测辅助耗电。储能阶段积分继续调用公共 `trapezoid_energy_kwh(..., absolute=True)`，以便与既有验收统计完全一致。

#### `_runtime_pct(frame, column)`

- 把压缩机转速大于 0 转为运行指示量，用相邻端点梯形积分得到运行秒数；
- 分母是转速有效观测时长，不是行数；
- 转速切换区间按两个端点的 0/1 平均处理，避免强行把整个 1 秒区间归入单侧。

#### `_boundary_summary(...)` 与 `_apply_boundary_fields(...)`

- 按开始 `[0,60s]` 或结束 `[-60s,0]` 窗口筛选一个数据域；
- 窗口内至少两个联合有效样本时使用各字段中位数，方法记为 `median_60s`；
- 不足时只允许使用距边界不超过 2.1 秒的最近样本，记为 `nearest_valid`；更远则标记 `unavailable_long_gap`，完全无数据则为 `unavailable_no_data`；
- 无论能否取值，都记录有效样本数和最近样本相对边界的有符号秒偏移；
- `_apply_boundary_fields` 把同一结构写入温度、液冷、电表三个域的统一字段。

#### `_linear_slope_c_per_h(frame, column)`

- 删除温度缺失样本，以该 Q 内首个有效时间为零点，将实际秒转换为小时；
- 使用一元线性拟合返回 ℃/h 斜率和有效样本数；
- 斜率允许为负。少于两个有效样本或没有正时长时返回缺失。

#### `_first_peak(frame, column)`

- 返回有效样本最大值及第一次达到该最大值的时间；
- “第一次”是明确的并列峰值规则，避免相同 1℃平台每次运行随机选择不同时间。

#### `_post_stage_peak(day, stage)`

- 观察终点取下一阶段开始和结束后 15 分钟中的较早者；
- 直接使用 BMS 温度源，不借电表主轴伪造阶段外温度；
- 窗口不足 30 秒或温度时长覆盖低于 80%时，峰值和滞后返回缺失，但仍返回计划窗口时长和实际覆盖率；
- 该规则使三个第一次放电后的 8～16 秒短窗口、T3 第二次放电后的低覆盖窗口和 T4 第二次放电后的无温度窗口保持不可用。

#### `_correlation(frame, left, right)`

- 对成对有效样本计算 Pearson 描述性相关系数；
- 样本不足或任一变量无变化时返回缺失；
- 结果只表示同步关系，代码不生成效率或因果字段。

#### `_stage_note(day_code, stage_key)`

- 把既有审计中的阶段相关限制写入正式表；
- 当前覆盖 T2 第一次充电初始温度缺测、T3 电表同秒聚合及 T4 第二次放电末段温度缺测。

#### `compute_stage_row(day, stage)`

这是单阶段主计算函数，按以下顺序构造一行：

1. 调用公共 `stage_frame` 截取阶段并生成能量进度；
2. 写入主键、持续时间、储能积分、静置时间和覆盖率；
3. 计算三个数据域的开始/结束边界证据，写入开始热状态和温度结束减开始差；
4. 在 BMS 原时间轴搜索阶段内峰值和结束后峰值；
5. 调用公共 `interpolate_valid_runs` 在 25/50/75/100% 能量进度取温度，不跨 NaN 或长缺口；
6. 对 Q1～Q4 计算斜率、样本数、时长、压缩机转速/运行占比和液冷功率/耗电；
7. 计算阶段级进水温度、相对22℃偏差、出水减进水温差，并在同一Q1～Q4窗口内分别计算进水均温、进水相对22℃偏差和出水均温；
8. 计算阶段液冷/辅助耗电、能耗强度、配对覆盖率和相关系数。

T4 第二次放电结束窗口无温度时，边界函数返回不可用，温升差自然保持 `NaN`；100%温度由不外推的插值函数保持 `NaN`，代码没有专门填一个预期值。

#### `build_stage_table(day_codes)`

- 依次调用 `load_day` 加载指定日期；
- 按公共固定阶段顺序调用 `compute_stage_row`；
- 最终按 `stage_table_columns()` 重排，保证字段顺序固定。

#### `_format_markdown_value(...)`、`_markdown_table(...)`、`markdown_section_contract()` 与 `render_markdown(frame)`

- 缺失值显示为 `NA`，浮点最多显示 6 位小数并去除无意义尾零；
- Markdown 中转义竖线和换行，避免备注破坏表格结构；
- `markdown_section_contract()`为9个审阅分组分别定义行标识列和展示字段；基本信息、边界证据保留`cycle_no`/`direction`，其余用户指定分组只保留`day_code`/`stage_key`；
- `render_markdown`从同一DataFrame生成审阅版，并计算仅用于Markdown的`start_aux_minus_liquid_power_kw = start_aux_power_kw - start_liquid_power_kw`；正式CSV为131列；
- 按用户要求，Markdown隐藏`post_stage_temperature_coverage_pct`、4个温度有效样本数、4个压缩机覆盖率、4个液冷功率覆盖率和2个配对覆盖率；四分段液冷表增加对应的4个平均压缩机转速；
- 首次实现曾要求119个CSV字段全部出现在Markdown；2026-11-24改为逐分组展示合同验证，使机器完整表和人工审阅表各自承担不同职责。

#### `_atomic_write_csv(...)` 与 `_atomic_write_text(...)`

- 先写同目录隐藏 `.part` 文件，再用 `replace` 原子发布；
- CSV 使用 `utf-8-sig` 方便常用表格工具识别中文，Markdown 使用 UTF-8；
- 运行中断不会把半写文件当成正式产物。

#### `parse_args()` 与 `main()`

- 命令行接受输出目录，默认 `outputs/分析2`；新增`--markdown-only`，用于只重建审阅版而不写入或替换正式CSV；
- 输出目录先经过公共安全检查，拒绝写入 `thermal/data`；
- `main` 构建表、写两种格式并打印行列数，不启动后续分箱或绘图。

### 3. `thermal/1120_ana_01/validate_thermal_analysis2.py`

#### `_require(...)`、`_sha256(...)` 与 `_verify_source_hashes()`

- `_require` 统一以断言失败终止验收；
- `_sha256` 以 1 MiB 分块读取，不把大文件一次载入内存；
- `_verify_source_hashes` 从 T2/T3 和 T4 既有审计 JSON 取得 12 个基线哈希，逐项重算并要求全部一致。

#### `_verify_keys_and_boundaries(frame)`

- 检查两套主键唯一性和非空；
- 从公共 `DAY_CONFIGS` 独立构造 12 个期望阶段，要求日期代码、阶段键、开始和结束完全相同；
- 重新用结束减开始检查 `duration_s`。

#### `_verify_numeric_ranges(frame)`

- 所有 `_coverage_pct` 和 `_runtime_pct` 必须位于 0～100；
- 耗电字段必须非负，相关系数必须位于 -1～1；
- 阶段内峰值偏移不得大于 0，结束后滞后不得小于 0；
- 返回能量和覆盖率的实际范围写入验证 JSON。

#### `_verify_t4_missing_tail(frame)`

- 唯一定位 T4 `discharge2`；
- 强制温度结束边界方法为 `unavailable_long_gap`；
- 要求结束温升差、100%温度、结束后峰值和滞后 6 个字段全部为空；
- 要求阶段温度覆盖率小于 100%，并保存 -224 秒偏移证据。

#### `_verify_existing_energy_baseline(frame)`

- 从既有三天 `绘图统计结果.json` 读取每阶段储能绝对功率积分和液冷耗电；
- 与新表逐阶段比较，最大允许绝对差为 `1e-9 kWh`；
- 实际最大差分别为 5.68e-14 和 4.44e-16 kWh。

#### `_verify_quarter_closure(frame)`

- 合计 Q1～Q4 时长和液冷耗电，与阶段总量比较；
- 允许四分点位于相邻原始秒级样本之间形成 0～4 秒及 0～0.002 kWh 的正缺口；
- 不允许负缺口、重叠放大或超过上限；验证 JSON记录实际最小/最大值和原因。

#### `_extract_markdown_table(text, title)` 与 `_verify_markdown(path, frame)`

- `_extract_markdown_table`按二级标题提取对应表头和数据行；
- `_verify_markdown`检查标题、9个指标组、非SOC说明和`NA`标记；
- 每个分组的表头必须与`markdown_section_contract()`完全一致，每组必须为12行且日期/阶段顺序一致；
- 单独回算并逐行核对`start_aux_minus_liquid_power_kw`；
- 验证结果明确报告104个已展示CSV字段、15个有意隐藏CSV字段和1个Markdown专用派生字段。

#### `validate(output_dir)`

- 回读 CSV 和 Markdown；
- 要求 CSV 字段及顺序与字段合同完全相同、行数为 12；
- 串联主键、范围、T4缺测、既有基线、四分段闭合、Markdown和源哈希检查；
- 返回只含可 JSON 序列化值的验证字典。

#### `_atomic_write_json(...)`、`parse_args()` 与 `main()`

- 验证 JSON 同样使用 `.part` 后原子发布，并禁止 `NaN` 写入 JSON；
- 命令行输出目录通过公共安全检查；
- 只有全部检查通过才写 `status: passed` 的验证结果。

## 三、代码验证与审阅建议

### 1. 实际执行命令

```powershell
D:\toolProject\miniforge3\envs\bms-analysis\python.exe -X utf8 thermal\1120_ana_01\analyze_thermal_stage_metrics.py --output-dir D:\AI_Battery_Thermal\thermal\1120_ana_01\outputs\分析2
```

结果：生成 CSV 和 Markdown，12 行、131 列。

2026-11-24人工审阅版返修实际使用：

```powershell
D:\toolProject\miniforge3\envs\bms-analysis\python.exe analyze_thermal_stage_metrics.py --markdown-only
```

结果：只重新发布Markdown，不写入或替换正式CSV。首次尝试完整发布时，E-SafeNet占用正式CSV导致原子替换被拒绝；正式CSV未被覆盖，随后清理本次`.part`临时文件并使用明确的`--markdown-only`完成返修。CSV逻辑文件SHA-256返修前后均为`E06DA30C8B1A8742063D7A2244315B902A1067C2F1E2D07817ADFC924C68DA4F`。

```powershell
D:\toolProject\miniforge3\envs\bms-analysis\python.exe -X utf8 thermal\1120_ana_01\validate_thermal_analysis2.py --output-dir D:\AI_Battery_Thermal\thermal\1120_ana_01\outputs\分析2
```

结果：`status=passed`；CSV为12行×131列；Markdown 9个分组均为12行，Q水温字段、派生差值和12/12源哈希均通过。

既有产物回归：

```powershell
D:\toolProject\miniforge3\envs\bms-analysis\python.exe -X utf8 thermal\1120_ana_01\validate_thermal_round1.py --output-dir D:\AI_Battery_Thermal\thermal\1120_ana_01\outputs\绘图1 --expect all --profile base
D:\toolProject\miniforge3\envs\bms-analysis\python.exe -X utf8 thermal\1120_ana_01\validate_thermal_round1.py --output-dir D:\AI_Battery_Thermal\thermal\1120_ana_01\outputs\绘图1_T4扩展 --expect all --profile t4-extension
```

结果：基础 6 张图和 T4 扩展 4 张图的 SVG/PNG 均可回读，两份统计 JSON 分别覆盖 8 和 12 个阶段。

### 2. 建议审阅顺序

1. 先看 `compute_stage_row`，确认各指标与《分析2.md》定义一致；
2. 再看 `_boundary_summary`、`_post_stage_peak` 和 `interpolate_valid_runs` 的组合，重点审阅 T4 缺测不会被填充；
3. 查看 `render_markdown`，确认它只分组展示同一 DataFrame；
4. 最后查看验证器的 `_verify_t4_missing_tail`、`_verify_existing_energy_baseline` 和 `_verify_source_hashes`，确认验收证据独立于展示结论。

### 3. 剩余代码边界

- 当前脚本未读取水泵/风扇/PCS水泵字段，未实现稳定30秒样本；
- 当前脚本未做转速响应滞后和250 rpm分箱；
- 当前验证器未检查未来分箱表或双子图；这些内容必须在用户确认下一步后另行实现和说明。

## 四、修订记录

| 日期 | 修订原因 | 代码或验证变化 |
| --- | --- | --- |
| 2026-11-23 | 首次实现 | 新增阶段表分析与验证脚本，公共液冷加载器增加环境温度 |
| 2026-11-23 | 本步骤内修正 | Markdown补齐边界样本数/偏移字段；验证器增加119字段覆盖、既有积分基线和四分段闭合检查 |
| 2026-11-24 | 人工审阅版精简 | 新增分组展示合同和`--markdown-only`；隐藏用户指定字段、增加开始辅助减液冷功率列；验证器改为逐分组表头/12行/派生值检查 |
| 2026-11-25 | Q水温字段补充 | 总表增加Q1～Q4进水均温、22℃偏差和出水均温共12列；验证器增加四分段水温非空、合理范围及偏差恒等式检查 |
