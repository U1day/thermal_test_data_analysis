# 步骤 02：公共处理与绘图基础代码——代码说明

> **2026-11-24方向纠正：** 原步骤记录基于此前给出的相反充放方向，方向性标签和结论已失效。正确顺序为第一次放电、第一次充电、第二次放电、第二次充电；阶段时间和原始数值不变。当前正式图表、统计表及方向纠正总结果说明优先于本文旧方向性叙述。


## 一、代码在本步骤中的作用

### 1. 要支持的任务结果

本步代码把《绘图1.md》和步骤1确认的口径实现为可重复执行的数据流。输入是T2、T3原始液冷、BMS单体和电表CSV；输出在正式运行时是6张主图的SVG/PNG、`绘图统计结果.json`和可复核的验证结果。`--check-only`只执行加载和计算，不写任何文件，供步骤2验证使用。

### 2. 涉及文件总览

| 文件路径 | 状态 | 职责 | 本步变化 |
| --- | --- | --- | --- |
| `thermal/1120_ana_01/thermal_round1_data.py` | 新建 | 公共数据定义、只读加载、时间统一、温度/PACK统计、对齐、积分和插值 | 将步骤1口径固化为函数 |
| `thermal/1120_ana_01/plot_thermal_round1.py` | 新建 | 绘制3类共6张主图，保存SVG/PNG和统计JSON，提供只检查模式 | 实现《绘图1.md》的布局和命令行入口 |
| `thermal/1120_ana_01/validate_thermal_round1.py` | 新建 | 回读PNG、SVG及统计JSON | 为步骤3～5提供机器验收 |

### 3. 执行流程与文件关系

`plot_thermal_round1.py`是主入口。它调用`thermal_round1_data.load_day()`逐日读取原始文件，得到电表主时间轴、BMS统计、液冷通道和统一对齐表；随后按`--only`调用全景、对比或PACK绘图函数。正式运行通过临时文件保存图片和统计JSON，再原子替换目标文件。`validate_thermal_round1.py`独立回读这些产物，不参与计算，避免“生成成功”与“文件可用”混为一谈。

数据流为：

`原始CSV（只读） → 字段清洗与时区统一 → T3同秒聚合 → 140点/PACK统计 → 0.6秒最近邻对齐 → 阶段积分/累计电量比例 → SVG/PNG与统计JSON → 独立回读验证`

## 二、逐文件代码解释

### 1. `thermal/1120_ana_01/thermal_round1_data.py`

该模块不绘图、不写产物，只负责计算。路径以脚本所在目录推导，输入固定指向`thermal/data`，没有引用`thermal/pick_data`。

#### `Stage`、`DayConfig`、`DayData`

- `Stage`保存阶段键、中文名称、充放电类型、循环序号及北京时间起止点。
- `DayConfig`把一天的日期、3个实际使用的CSV和4个固定阶段绑定在一起。
- `DayData`保存加载后的电表、BMS、液冷、对齐表和审计字典，供绘图与统计共享。
- `_stage()`只是减少固定配置重复书写；`DAY_CONFIGS`逐项记录《绘图1.md》确认的T2、T3文件和8个阶段，没有自动识别或重新划分阶段。

#### `_require_source(path)`与`ensure_safe_output_dir(output_dir)`

- `_require_source()`在读取前检查输入是否存在，缺失时立即报出具体路径。
- `ensure_safe_output_dir()`解析绝对路径并拒绝`thermal/data`本身或其子目录，防止误把图片、统计或临时文件写进原始数据目录。

#### `load_meter(config)`

- 以UTF-8 BOM兼容方式流式读取电表文件，每行只在内存中移除`\x00`，不回写源文件。
- 先检查7列表头和行结构，再解析时间；非目标日期记录不进入内存表，因此历史空字段不会被误算为目标日无效数据。
- 目标日6个数值字段转换为浮点数。T3同秒重复记录按业务类型聚合：3个瞬时功率取均值，3个累计电能取该秒最后一条。
- 时间列显式转换为`datetime64[ns]`，避免pandas 3把不同文件推断成不同时间精度。
- 返回聚合后的秒级电表表和审计信息，包括全文件行数、结构/时间畸形行、NUL数量、目标日聚合前后行数及重复数。

#### `_parse_temperature_array(value)`与`load_bms_single(config)`

- `_parse_temperature_array()`用JSON解析`signalTemp`，强制长度等于140；非有限值、`<=-40℃`和`>100℃`转为`NaN`。
- `load_bms_single()`按5,000行分块读取，避免一次保留144 MB原始数组字符串。
- BMS末尾`Z`按UTC解析，再转换到`Asia/Shanghai`并移除时区标记，得到可与本地时间CSV对齐的北京时间。
- 每行计算全柜最高、平均、最低温度和最大温差；按用户确认的连续切片`[0:28]`至`[112:140]`计算5个PACK的平均温度和最高温度。
- 审计记录无效数组、少于140点的行、每PACK少于28点的行、时间和温度范围。本批数据这些计数均为0。

#### `load_liquid(config)`

- 只读取`Time[s]`、电池进水温度、出水温度和压缩机转速4列，避免把26列高频文件全部保留在内存。
- 时间按本地北京时间解析，数值转换失败保留为`NaN`，不平滑、不前后填充。
- 时间统一为纳秒dtype并检查重复，返回原始高频通道及缺失统计。

#### `_align_sources(meter, bms, liquid)`、`_epoch_seconds(time_series)`与`load_day(code)`

- `_align_sources()`以同秒聚合后的电表为主轴，分别对BMS和液冷执行最近邻`merge_asof`，容差固定0.6秒。超过容差的点保持`NaN`。
- 对齐后计算`water_delta_c = water_out_c - water_in_c`、`liquid_consume_kw = max(-liquid_power_kw, 0)`和电表可观测辅助功耗`max(ac_power_kw, 0) + liquid_consume_kw`。
- `_epoch_seconds()`先显式转成`datetime64[ns]`再换算Unix秒，避免pandas内部微秒/纳秒单位变化造成1000倍积分错误。
- `load_day()`按电表→BMS→液冷顺序加载并对齐，统一返回`DayData`；不认识的日期代码会报错，只允许T2、T3。

#### `trapezoid_energy_kwh(frame, power_column, absolute=False, consume_negative=False)`

- 输入必须含北京时间`time`和kW功率列；使用相邻真实时间差换算小时，按梯形公式求和，输出kWh。
- `absolute=True`用于储能阶段累计电量，充放电均取绝对值；`consume_negative=True`用于液冷负功率转正向消耗。
- 只有相邻两点功率均有限且时间差非负时才计入，不把固定1秒当作隐含常数。

#### `stage_frame(day, stage)`

- 按人工确认的闭区间截取对齐表。
- 对`abs(storage_power_kw)`按真实时间戳逐段积分，形成从0到阶段总电量的累计序列，再除以阶段总量得到0%～100%的`energy_progress_pct`。
- 该字段在代码注释、图标题和统计定义中都明确不是BMS实测SOC；阶段无有效电量时直接报错。

#### `interpolate_valid_runs(frame, value_column, grid, max_time_gap_seconds=2.1)`

- 将阶段曲线插值到默认0%～100%、0.5%步长网格。
- 仅在连续有效片段内部插值；遇到`NaN`或相邻时间超过2.1秒即切断片段，输出保留`NaN`，不会跨越T2开头缺口或液冷空档补线。
- 同一累计进度若重复，只取该有效片段中第一次出现的位置，保证`np.interp`横轴严格递增。

#### `stage_statistics(day)`与`check_day(code)`

- `stage_statistics()`对4个固定阶段输出储能绝对功率积分、液冷消耗积分、储能累计表计增量、样本数和未匹配数；这些数据用于全景图耗电标注和`绘图统计结果.json`。
- `check_day()`组合加载和阶段统计，但不调用任何写文件函数，是单日只读验证接口。

### 2. `thermal/1120_ana_01/plot_thermal_round1.py`

该文件使用Matplotlib的`Agg`无界面后端，负责图形结构和产物发布，不重新实现数据清洗。

#### `configure_matplotlib()`

配置微软雅黑/黑体回退、负号显示、SVG文本保留、屏幕和保存DPI。`svg.fonttype = none`使中文标题和图例以文本节点保留，便于回读和后续编辑。

#### `_combined_legend()`与`_stage_background()`

- `_combined_legend()`合并双y轴两侧的句柄和标签，避免右轴变量不在图例中。
- `_stage_background()`按固定阶段添加低透明度充/放电背景，并在第二次充电开始处画循环2边界；同一规则复用于全景和PACK图。

#### `_nice_limits()`与`_shared_limits()`

忽略`NaN`后计算数据范围并留6%边距；`_shared_limits()`同时使用已加载日期的数据，保证T2、T3同类图尽量使用相同纵轴尺度，降低视觉尺度误导。

#### `_atomic_savefig()`与`_write_json_atomic()`

- `_atomic_savefig()`分别生成隐藏的`.part` SVG和PNG，保存成功后再替换正式文件；一个格式保存失败时不会留下同名半成品。
- `_write_json_atomic()`以UTF-8和中文不转义方式写统计JSON，同样先写`.part`再替换。

#### `plot_overview(day, output_dir, shared)`

- 创建5个共享北京时间横轴的子图：储能功率；最高/平均/最低电芯温度；电芯最大温差；进出水温度和出水减进水温差；压缩机转速和液冷消耗功率。
- 水温和功率子图使用双y轴及合并图例；温度、水温、温差、转速和液冷功率接受跨日共享范围。
- 4个阶段结束线旁标注本阶段液冷瞬时功率积分值，不使用液冷累计表计替代。
- 文件名严格采用`T2_2026-11-18_运行全景图`或T3对应名称，并同时保存SVG和PNG。

#### `_scenario_label()`与`plot_comparison(days, kind, output_dir)`

- `_scenario_label()`统一生成“月-日 循环序号”标签。
- `plot_comparison()`根据`kind`生成四次充电或四次放电对比图。日期和循环使用固定颜色/线型；3个子图依次为最高温度、电芯温差/水温差双轴、压缩机/辅助功耗双轴。
- 每个变量通过`interpolate_valid_runs()`映射到共同累计电量网格，缺口仍为断线。标题和横轴显式写明“不是实测SOC”。
- 只有同时加载T2和T3才允许生成对比图。

#### `plot_pack(day, output_dir, shared_limits)`

创建2个共享北京时间横轴的子图，分别绘制5个PACK平均温度和最高温度；PACK1～PACK5颜色在日期和子图间固定，使用与全景图相同的阶段背景和循环边界，并接受跨日共享纵轴。

#### `_build_statistics()`、`parse_args()`与`main()`

- `_build_statistics()`汇总口径文字、逐日审计和8个阶段统计，明确时间、积分、辅助功耗和非SOC定义。
- `parse_args()`支持`--days`、`--only all/overview/comparison/pack`、`--output-dir`和`--check-only`。
- `main()`先加载数据；`--check-only`只向标准输出打印JSON并立即返回。正式模式才创建安全输出目录，按图组调用绘图函数，最后原子写入`绘图统计结果.json`并打印产物路径。

### 3. `thermal/1120_ana_01/validate_thermal_round1.py`

该脚本只读正式产物，不依赖原始CSV。

#### `validate_png(path)`与`validate_svg(path)`

- `validate_png()`读取前24字节，核对PNG签名和IHDR宽高，拒绝尺寸小于100像素或截断文件。
- `validate_svg()`使用标准库XML解析器，检查SVG根元素、Matplotlib `axes_`组和文本节点；文本节点检查依赖绘图端保留SVG文字。

#### `validate_statistics(path)`

回读UTF-8 JSON，检查同时存在T2、T3，阶段总数为8，并确认累计电量定义含`not measured SOC`约束。

#### `validate_output(output_dir, expect)`

按`overview`、`comparison`、`pack`或`all`选择预期图组，要求每张图的SVG和PNG成对存在，然后调用格式验证并回读统计JSON，返回结构化结果。

#### `parse_args()`与`main()`

解析输出目录和预期图组，执行只读验证并将结果以UTF-8 JSON打印到标准输出；任一文件缺失或结构错误时以异常终止，便于步骤报告据此判断失败。

## 三、代码验证与审阅建议

实际验证包括：

1. `py_compile`：3个文件均通过。
2. 合成计算：真实时间差梯形积分、NaN断段插值和源目录写入保护通过。
3. `--check-only`：先在`mlflow_hoy`中建立可用基线，再在修复后的`bms-analysis`中读取T2、T3全部相关数据；两者均复现步骤1的8个阶段积分。
4. 临时真实图：T2全景PNG为3260×3620，SVG可解析且含7个坐标轴组、87个文本节点；临时目录退出后自动删除。
5. 环境检查与返修：`mlenv`和初始`bms-analysis`的最小Matplotlib保存均触发`0xC06D007F`。以可用的`mlflow_hoy`为基准，将`bms-analysis`对齐为Matplotlib 3.11.2、NumPy 1.26.4、Pandas 3.0.3的pip wheel后，最小PNG/SVG、真实T2临时图和两天`--check-only`全部通过；`pip check`无冲突。

建议审阅顺序：先看`thermal_round1_data.py`中的`load_meter()`、`load_bms_single()`、`_align_sources()`和`trapezoid_energy_kwh()`，确认数据口径；再看`plot_thermal_round1.py`的3个公开绘图函数；最后看验证脚本如何独立回读产物。充放电对比图和PACK图的实际视觉效果尚未在本步生成，应分别在步骤4、5审阅。

## 四、修订记录

| 日期 | 修订原因 | 代码或验证变化 |
| --- | --- | --- |
| 2026-11-20 | 首次实现 | 新增数据、绘图和验证三层代码 |
| 2026-11-20 | 合成测试发现时间整数单位不固定 | 新增显式`datetime64[ns]`到秒的转换 |
| 2026-11-20 | 真实数据对齐发现时间dtype不一致 | 三个加载器出口统一为`datetime64[ns]` |
| 2026-11-20 | 审计复核发现历史空字段计数混淆 | 区分全文件结构/时间畸形与目标日数值无效 |
| 2026-11-20 | 用户要求修复绘图环境 | 以`mlflow_hoy`为依赖基准修复`bms-analysis`并完成真实数据复测；项目代码未因此改动 |
