# 分析2 步骤 01：轻量输入准入复核与输出字段设计——结果说明

> **2026-11-24方向纠正：** 原步骤记录基于此前给出的相反充放方向，方向性标签和结论已失效。正确顺序为第一次放电、第一次充电、第二次放电、第二次充电；阶段时间和原始数值不变。当前正式图表、统计表及方向纠正总结果说明优先于本文旧方向性叙述。


## 一、本步骤解决什么问题

### 1. 与任务总目标的关系

本任务的总目标是按统一口径形成 T2、T3、T4 三天 12 阶段指标总表、压缩机转速—功率分箱统计表、双子图综合图及可重复运行的分析与验证脚本。

本步骤只完成正式计算前的准入工作：复用既有审计证据，确认 12 阶段配置、原始输入、输出隔离和已知限制仍然有效，并固定后续两张正式表的字段合同。本步骤不重新扫描原始 CSV 的采样间隔、重复时间戳和温度数组，不计算新的阶段指标，也不生成正式分析表和图。

### 2. 验收标准

本步骤的成功条件为：

1. 用户指定的 7 份审计、统计和说明文件均可按 UTF-8 或 JSON 正常读取；
2. 公共代码中的 T2/T3/T4 共 12 个阶段与既有验收统计一致；
3. 既有审计记录的 12 个原始源文件均存在，大小和 SHA-256 与审计基线一致；
4. `outputs/分析2` 不位于任何原始数据目录内；
5. T4 第二次放电末段温度缺测及其他既有限制被明确继承；
6. 两张正式表的字段、单位、缺失值和主键规则足以支撑后续实现与验收。

## 二、实际执行与结果

### 1. 执行范围

已只读检查以下对象：

- `docs/分析2.md`、`docs/绘图1.md`；
- T2/T3 与 T4 的两份数据质量说明、两份输入审计 JSON、三天绘图统计 JSON；
- `thermal_round1_data.py` 中的源路径和 `DAY_CONFIGS`；
- 三天液冷 CSV 的首行表头，用于确认执行器状态字段，不读取数据行；
- 既有审计列出的 12 个源文件的存在性、字节数和流式 SHA-256；
- 当前 Git 工作区状态，仅用于识别并避开用户已有改动。

未执行完整原始数据审计，未运行绘图脚本，未修改公共处理代码或原始 CSV。

### 2. 核心结果与结论

**结论：本步骤达到验收标准，三天十二阶段指标分析具备进入下一步的输入条件。**

- 7/7 份指定证据文件可读取，其中 3 份 JSON 均可正常解析；
- 公共配置和既有统计均覆盖 T2、T3、T4 各 4 个阶段，共 12 个阶段；日期、循环、方向、开始和结束时刻一致；
- 12/12 个审计源文件当前均存在，12/12 字节数与审计记录一致，12/12 SHA-256 与既有审计基线一致；
- 输出目录 `D:/AI_Battery_Thermal/thermal/1120_ana_01/outputs/分析2` 与三天原始目录均无父子包含关系；
- T4 第二次放电的阶段终点仍为 18:18:43，BMS 温度覆盖终点约为 18:14:59，末段约 224 秒没有温度；后续设计已规定该段不得外推、前向填充或制造 100% 温度端点；
- 两张正式表采用固定字段合同：CSV 使用机器可读 `snake_case` 字段，Markdown 使用同一逻辑数据并附中文释义，不允许改变行主键或计算口径。

### 3. 12 阶段配置复核

| 日期代码 | 日期 | 阶段键 | 循环 | 方向 | 开始时间（北京时间） | 结束时间（北京时间） | 复核结果 |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| T2 | 2026-11-18 | `charge1` | 1 | 充电 | 10:19:43 | 12:10:28 | 一致 |
| T2 | 2026-11-18 | `discharge1` | 1 | 放电 | 12:11:17 | 14:14:47 | 一致 |
| T2 | 2026-11-18 | `charge2` | 2 | 充电 | 14:15:03 | 16:06:38 | 一致 |
| T2 | 2026-11-18 | `discharge2` | 2 | 放电 | 16:21:23 | 18:25:05 | 一致 |
| T3 | 2026-11-19 | `charge1` | 1 | 充电 | 09:50:39 | 11:41:31 | 一致 |
| T3 | 2026-11-19 | `discharge1` | 1 | 放电 | 11:56:13 | 13:59:39 | 一致 |
| T3 | 2026-11-19 | `charge2` | 2 | 充电 | 13:59:47 | 15:51:25 | 一致 |
| T3 | 2026-11-19 | `discharge2` | 2 | 放电 | 16:02:05 | 18:05:45 | 一致 |
| T4 | 2026-11-20 | `charge1` | 1 | 充电 | 09:57:57 | 11:48:53 | 一致 |
| T4 | 2026-11-20 | `discharge1` | 1 | 放电 | 12:03:53 | 14:07:17 | 一致 |
| T4 | 2026-11-20 | `charge2` | 2 | 充电 | 14:07:31 | 15:59:17 | 一致 |
| T4 | 2026-11-20 | `discharge2` | 2 | 放电 | 16:15:15 | 18:18:43 | 一致 |

后续 12 行总表的唯一主键固定为 `day_code + stage_key + stage_start_bjt + stage_end_bjt`。`date + cycle_no + direction`作为业务可读的等价复核键，两组键都必须唯一且无缺失。

### 4. 输入与源文件保护复核

| 检查项 | 实际结果 | 结论 |
| --- | --- | --- |
| 指定审计、说明、统计文件 | 7/7 可读取 | 通过 |
| 审计源文件存在性 | 12/12 存在 | 通过 |
| 当前字节数与审计记录 | 12/12 一致 | 通过 |
| 当前 SHA-256 与审计基线 | 12/12 一致 | 通过，作为本任务执行前基线 |
| 新输出目录与原始目录隔离 | 对 T2/T3/T4 三个原始目录均为 `False`（不位于其中） | 通过 |
| 原始 CSV 写入 | 无 | 通过 |
| NUL 清理 | 本步骤未读取电表数据行；后续只允许内存清理 | 口径已继承 |

本步骤为满足结果说明写入要求创建了 `outputs/分析2` 目录。创建前该目录不存在；目录位于分析工程的 `outputs` 下，不位于 `thermal/data` 下。

### 5. 执行器状态字段准入

三天液冷 CSV 的首行均包含以下相同字段：

| 业务含义 | 原始字段 | 本任务内部字段 | 当前单位解释 |
| --- | --- | --- | --- |
| 电池水泵请求 | `sGlTm_X_BattPmpPwmSpdReq` | `battery_pump_request_pct` | 百分比请求 |
| 1 号风扇请求 | `sGlTm_X_Rad1FanPwmSpdReq` | `fan1_request_pct` | 百分比请求 |
| 2 号风扇请求 | `sGlTm_X_Rad2FanPwmSpdReq` | `fan2_request_pct` | 百分比请求 |
| PCS 水泵实际反馈 | `sGlPmp_X_ActuaRPM` | `pcs_pump_actual_feedback` | 项目既有字段说明记为百分比；后续必须用实际值域复核，不因字段名含 `RPM` 擅自换算 |

这四个字段与压缩机实际转速必须共同参与稳定样本判断。0 rpm 组只有在四类执行器状态与运行样本可比时，才允许形成固定基线；否则基线和增量功率代理填缺失并说明原因。

## 三、输出字段设计

### 1. 通用文件与缺失规则

- CSV：UTF-8 with BOM，首行为固定字段名，数值列不写单位字符串；
- Markdown：由同一内存结果生成，不能手工形成另一套数值；可按指标组分段展示，但必须保留相同 12 行主键；
- 时间：`YYYY-MM-DD HH:MM:SS[.ffffff]`，均为北京时间；
- 比例：字段名以 `_pct` 结尾，数值范围原则上为 0～100；
- 不可用数值：CSV 留空，Markdown 显示 `NA`；禁止用 0 代替缺测；
- 布尔值：CSV 使用 `true/false`；枚举和备注使用明确文本；
- 浮点输出保留足够精度用于复核，Markdown 再做显示舍入；验证脚本比较未舍入值；
- 所有耗电和功率使用正向消费口径；累计电量比例只能称为能量进度，不得命名为 SOC。

### 2. `分析2_三天十二阶段指标总表` 字段合同

字段按以下顺序组织。`q` 固定按 `q1`、`q2`、`q3`、`q4` 展开，`p` 固定按 `25`、`50`、`75`、`100` 展开；模板字段在 CSV 中必须展开为独立列。

#### 2.1 主键、时段和阶段能量

| 字段 | 类型/单位 | 定义 |
| --- | --- | --- |
| `day_code` | 字符串 | T2、T3、T4 |
| `date` | 日期 | 试验日期 |
| `stage_key` | 字符串 | `charge1/discharge1/charge2/discharge2` |
| `cycle_no` | 整数 | 1 或 2 |
| `direction` | 枚举 | `charge/discharge` |
| `stage_start_bjt`、`stage_end_bjt` | 时间 | 已确认边界 |
| `duration_s` | 秒 | 结束减开始 |
| `storage_abs_energy_kwh` | kWh | `abs(储能有功功率)`按原始时间戳积分 |
| `rest_since_previous_stage_s` | 秒 | 距当天上一阶段结束；当天第一次充电为缺失 |
| `known_condition_or_anomaly_note` | 文本 | 已知工况差异、缺测或异常 |

1. 主键、阶段时间和阶段能量
典型字段：
- day_code：T2、T3、T4；
- stage_key：charge1、discharge1、charge2、discharge2；
- cycle_no：循环1或循环2；
- direction：充电或放电；
- stage_start_bjt、stage_end_bjt：阶段北京时间边界；
- duration_s：阶段持续时间；
- storage_abs_energy_kwh：阶段储能功率绝对值积分；storage_abs_energy_kwh用于统一衡量阶段规模，不是SOC。
- rest_since_previous_stage_s：距上一阶段结束的静置时间；
- known_condition_or_anomaly_note：已知缺测或特殊情况。

这组字段回答：

这是哪一天、哪个循环、哪个阶段，持续了多久，处理了多少电量，进入该阶段前休息了多久？

#### 2.2 覆盖率与边界可复核字段

| 字段模板 | 类型/单位 | 展开与定义 |
| --- | --- | --- |
| `{domain}_coverage_pct` | % | `domain ∈ {temperature, liquid, meter}`；按阶段有效观测时长计算，不以简单行数替代 |
| `{domain}_{side}_boundary_method` | 枚举 | `side ∈ {start, end}`；`median_60s`、`nearest_valid`、`unavailable_long_gap`、`unavailable_no_data` |
| `{domain}_{side}_valid_samples` | 个 | 对应 60 秒窗口内有效样本数 |
| `{domain}_{side}_nearest_offset_s` | 秒 | 距目标边界最近的有效样本时间减边界时间；仅记录证据，不授权跨长缺口取值 |

T4 第二次放电的温度结束边界必须为 `unavailable_long_gap`，所有依赖真实阶段终点温度的结束值和 100% 温度值为空；不得把约 18:14:59 的末次温度冒充 18:18:43 的阶段结束温度。

这组字段不直接描述热性能，而是回答：后面的温度、功率和耗电结果是否有足够数据支持？

三个数据域分别是：
- temperature：BMS电芯温度；
- liquid：液冷机、水温、压缩机数据；
- meter：储能功率和AC箱功率。

| 边界方法 | 含义 |
| --- | --- |
| `median_60s` | 使用边界附近60秒有效数据的中位数 |
| `nearest_valid` | 60秒窗口不足，使用足够接近边界的最近有效值 |
| `unavailable_long_gap` | 最近数据离边界太远，结果不可用 |
| `unavailable_no_data` | 没有任何可用数据 |

边界方法的用途是：在阶段开始或结束时，用什么规则取得代表该边界的温度、功率、水温等数值。
因为数据来自多个CSV，假设某个充电阶段在10:00:00开始，但不同数据源可能出现以下情况：
- 电表恰好有10:00:00的数据；
- BMS温度只有09:59:59或10:00:01的数据；
- 液冷数据采样频率更高，有很多相邻样本；
- 边界附近存在缺测；
- 最后一个温度距离阶段结束已经有几分钟。
因此，边界方法就是明确记录：最后到底怎样取得这个“开始值”或“结束值”。

#### 2.3 阶段开始热状态

| 字段 | 单位 |
| --- | --- |
| `start_cell_mean_c`、`start_cell_max_c`、`start_cell_min_c`、`start_cell_delta_c` | ℃ |
| `start_ambient_c` | ℃ |
| `start_batt_inlet_c`、`start_batt_outlet_c` | ℃ |
| `start_compressor_rpm` | rpm |
| `start_liquid_power_kw`、`start_aux_power_kw` | kW |

典型字段：
- start_cell_mean_c：开始平均电芯温度；
- start_cell_max_c：开始最高电芯温度；
- start_cell_min_c：开始最低电芯温度；
- start_cell_delta_c：开始最大温差；
- start_ambient_c：开始环境温度；
- start_batt_inlet_c、start_batt_outlet_c：开始进出水温度；
- start_compressor_rpm：开始压缩机转速；
- start_liquid_power_kw：开始液冷机功率；
- start_aux_power_kw：开始可观测辅助功率。

这组是比较阶段结果前最应该先看的字段，因为它回答：各阶段是不是从相近条件开始？

如果第二次充电开始时电芯已经高出十几摄氏度，那么第二次充电的峰值、温升和液冷耗电不能脱离这个初始差异解释。

#### 2.4 阶段整体热响应

| 字段模板 | 单位/定义 |
| --- | --- |
| `delta_end_start_cell_mean_c`、`delta_end_start_cell_max_c` | ℃；结束 60 秒中位数减开始 60 秒中位数；任一边界不可用则为空 |
| `stage_cell_max_peak_c` | ℃；仅在阶段内搜索 |
| `stage_cell_max_peak_offset_to_end_s` | 秒；峰值时刻减阶段结束，必须小于等于 0 |
| `post_stage_cell_max_peak_c` | ℃；结束后观察窗口峰值 |
| `post_stage_peak_lag_s` | 秒；相对阶段结束的滞后，必须大于等于 0 |
| `post_stage_window_duration_s` | 秒；下一阶段开始与结束后 15 分钟中较早者决定 |
| `stage_cell_delta_max_c` | ℃；阶段内最大电芯温差 |
| `p{p}_cell_max_c`、`p{p}_cell_mean_c` | ℃；在能量进度 25/50/75/100% 处计算，不跨 NaN 或长缺口插值 |
| `{q}_cell_mean_slope_c_per_h` | ℃/h；该四分段平均电芯温度对实际时间的一元线性斜率，允许为负 |
| `{q}_temperature_valid_samples` | 个；对应斜率有效样本数 |
| `{q}_duration_s` | 秒；对应四分段实际持续时间 |


##### （1）阶段整体热响应
- delta_end_start_cell_mean_c：结束平均温度减开始平均温度；
- delta_end_start_cell_max_c：结束最高温度减开始最高温度；
- stage_cell_max_peak_c：阶段内最高电芯温度；
- stage_cell_max_peak_offset_to_end_s：峰值相对阶段结束的时间；
- post_stage_cell_max_peak_c：阶段结束后观察窗口内的最高温度；
- post_stage_peak_lag_s：阶段结束后多久达到峰值；
- stage_cell_delta_max_c：阶段内最大电芯温差。

这一组回答：整个阶段温度升了多少、最高到多少、峰值是在阶段内还是结束后出现、最大温差多大？

注意：stage_cell_max_peak_c是阶段内峰值；post_stage_cell_max_peak_c是阶段结束后的热滞后峰值；
两者不是同一个指标。

##### （2）能量进度温度

典型字段：
- p25_cell_mean_c、p25_cell_max_c；
- p50_cell_mean_c、p50_cell_max_c；
- p75_cell_mean_c、p75_cell_max_c；
- p100_cell_mean_c、p100_cell_max_c。

这里的p25不是时间经过25%，而是阶段累计积分电量达到25%。（能量进度不是实测SOC；）

这些字段回答的是：随着该阶段处理的电量逐步增加，温度处于什么水平？

##### （3）四分段温度变化速率

典型字段：
- q1_cell_mean_slope_c_per_h；
- q2_cell_mean_slope_c_per_h；
- q3_cell_mean_slope_c_per_h；
- q4_cell_mean_slope_c_per_h；
- 对应的temperature_valid_samples和duration_s。

Q1～Q4按照阶段累计电量分成四段：
- Q1：0%～25%；
- Q2：25%～50%；
- Q3：50%～75%；
- Q4：75%～100%。

斜率含义：它是分段线性趋势，单位是℃/h，不是瞬时发热率。

- 正值：该分段温度总体上升；
- 负值：该分段温度总体下降；
- 接近0：温度总体平稳。
  


#### 2.5 冷却响应、分段功率和耗电

| 字段模板 | 单位/定义 |
| --- | --- |
| `batt_inlet_mean_c`、`batt_inlet_min_c`、`batt_inlet_max_c` | ℃ |
| `batt_inlet_signed_bias_to_22c_c` | ℃；阶段平均进水温度减 22℃ |
| `batt_inlet_mae_to_22c_c` | ℃；相对 22℃的平均绝对偏差 |
| `water_delta_mean_c`、`water_delta_p95_c`、`water_delta_max_c` | ℃；出水减进水，负值保留 |
| `{q}_batt_inlet_mean_c` | ℃；Q1～Q4各分段按原始时间戳加权的电池进水平均温度 |
| `{q}_batt_inlet_signed_bias_to_22c_c` | ℃；对应Q分段进水平均温度减22℃ |
| `{q}_batt_outlet_mean_c` | ℃；Q1～Q4各分段按原始时间戳加权的电池出水平均温度 |
| `{q}_compressor_mean_rpm`、`{q}_compressor_max_rpm` | rpm |
| `{q}_compressor_runtime_pct` | %；以有效观测时长加权 |
| `{q}_compressor_coverage_pct` | % |
| `{q}_liquid_power_mean_kw`、`{q}_liquid_power_max_kw` | kW；正向消费功率 |
| `{q}_liquid_energy_kwh` | kWh；按原始时间戳积分 |
| `{q}_liquid_power_coverage_pct` | % |
| `liquid_energy_kwh`、`aux_energy_kwh` | kWh；阶段总耗电 |
| `liquid_energy_per_storage_energy`、`aux_energy_per_storage_energy` | 无量纲能耗强度；不得称为效率 |
| `rpm_liquid_pair_coverage_pct`、`rpm_aux_pair_coverage_pct` | %；有效配对覆盖率 |
| `rpm_liquid_corr`、`rpm_aux_corr` | 无量纲描述性相关系数；只表示同步关系 |


##### （1） 进水和进出水温差
典型字段：
- batt_inlet_mean_c、min、max；
- batt_inlet_signed_bias_to_22c_c；
- batt_inlet_mae_to_22c_c；
- water_delta_mean_c、p95、max。
其中：
- signed_bias_to_22c：平均进水温度减22℃，正数表示高于22℃，负数表示低于22℃；
- mae_to_22c：偏离22℃的平均绝对程度，不区分高低方向；
- water_delta：出水温度减进水温度，保留正负号。
- 2026-11-25补充：除阶段级统计外，进水平均温度、相对22℃偏差和出水平均温度均按Q1～Q4分别统计，以支持阶段内部水温变化对比。

这组回答：
液冷机送入电池的水温如何，经过电池后水温变化多大？

它能描述冷却液状态，但因为缺少实际流量，不能直接计算换热功率或COP。

##### （2） 四分段压缩机和液冷响应

压缩机字段按Q1～Q4展开：
- q1_compressor_mean_rpm；
- q1_compressor_max_rpm；
- q1_compressor_runtime_pct；
- q1_compressor_coverage_pct。
  
液冷字段同样按Q1～Q4展开：
- q1_liquid_power_mean_kw；
- q1_liquid_power_max_kw；
- q1_liquid_energy_kwh；
- q1_liquid_power_coverage_pct。

这两组需要配对看。例如：
Q1温度上升，同时压缩机运行比例较低；到Q2压缩机持续运行，液冷功率增加，温度斜率转负。

但这只能描述时间上的共同变化，不能单独证明是压缩机动作导致温度下降。

#### （3） 阶段总耗电和同步关系
典型字段：
- liquid_energy_kwh：液冷机阶段耗电；
- aux_energy_kwh：可观测辅助耗电；
- liquid_energy_per_storage_energy；
- aux_energy_per_storage_energy；
- rpm_liquid_pair_coverage_pct；
- rpm_liquid_corr；
- rpm_aux_corr。
其中：
- liquid_energy_per_storage_energy：表示每处理1 kWh阶段电量对应的液冷耗电强度； 它不是效率；
- aux_energy_kwh 是当前电表边界内可观测部分；
- rpm_liquid_corr表示转速和液冷功率是否同步变化，不表示因果、COP或压缩机效率。


### 3. `分析2_压缩机转速功率分箱统计表` 字段合同

每个实际转速档或 250 rpm 箱只占一行。全部有效样本和连续稳定 30 秒样本使用两组并列字段，避免同一转速箱因样本口径变成两行。

#### 3.1 分箱标识

| 字段 | 类型/单位 | 定义 |
| --- | --- | --- |
| `bin_order` | 整数 | 绘图和输出顺序 |
| `binning_method` | 枚举 | `actual_level` 或 `250rpm` |
| `rpm_bin_label` | 字符串 | `0 rpm`、实际档位或区间标签 |
| `rpm_lower_inclusive`、`rpm_upper_exclusive` | rpm | 区间边界；0 rpm 单独成组 |
| `rpm_actual_median` | rpm | 箱内实际转速中位数 |
| `applied_power_lag_s` | 秒 | 经滞后检查后用于配对的功率偏移；不能默认严格同秒 |

#### 3.2 全部样本与稳定样本并列字段

以下模板分别以 `scope=all` 和 `scope=stable30s` 展开：

| 字段模板 | 单位/定义 |
| --- | --- |
| `{scope}_sample_count` | 个 |
| `{scope}_valid_duration_s` | 秒；小于 60 秒的箱不进入正式比较，但保留并标注样本不足 |
| `{scope}_date_count`、`{scope}_stage_count` | 个 |
| `{scope}_liquid_power_mean_kw`、`{scope}_liquid_power_median_kw` | kW |
| `{scope}_liquid_power_p10_kw`、`{scope}_liquid_power_p90_kw` | kW |
| `{scope}_aux_power_mean_kw`、`{scope}_aux_power_median_kw` | kW |
| `{scope}_aux_power_p10_kw`、`{scope}_aux_power_p90_kw` | kW |
| `{scope}_runtime_share_pct` | %；相对同一 scope 的有效总时长 |
| `{scope}_liquid_energy_kwh` | kWh；按原始时间戳积分 |
| `{scope}_liquid_energy_share_pct` | %；相对同一 scope 的液冷总耗电 |

`stable30s` 要求压缩机转速、电池水泵请求、两个风扇请求和 PCS 水泵实际反馈连续 30 秒没有超出后续脚本中显式记录的变化判据；判据不得隐藏在图形代码中。

#### 3.3 执行器、基线和分层稳定性字段

| 字段 | 类型/单位 | 定义 |
| --- | --- | --- |
| `battery_pump_state_summary`、`fan1_state_summary`、`fan2_state_summary`、`pcs_pump_actual_state_summary` | 文本 | 箱内状态取值/范围/主导状态摘要 |
| `actuator_state_comparable_to_0rpm` | 布尔或缺失 | 与 0 rpm 组是否可比 |
| `baseline_valid`、`baseline_invalid_reason` | 布尔、文本 | 是否允许固定基线及原因 |
| `baseline_liquid_power_kw` | kW | 仅基线有效时填写 |
| `compressor_incremental_power_proxy_kw` | kW | 箱内液冷功率中位数减可比基线；不是压缩机独立功率或效率 |
| `{stratum}_valid_duration_s`、`{stratum}_liquid_power_median_kw` | 秒、kW | `stratum ∈ {t2,t3,t4,charge,discharge,cycle1,cycle2}`；不足 60 秒则为空 |
| `cross_day_median_range_kw` | kW | 有效日期中位数最大值减最小值 |
| `stratified_stability_note` | 文本 | 跨日、方向和循环的一致/差异摘要，只作描述性判断 |

分箱 Markdown 与 CSV 为同一逻辑表。双子图只使用该表中通过最小 60 秒准入的总体分箱；图 1 叠加 `all_liquid_power_median_kw` 及 P10～P90，图 2 使用 `all_runtime_share_pct` 和 `all_liquid_energy_share_pct`。

## 四、结果如何理解

### 1. 对任务目标的意义

本步骤没有产生任何新的热性能结论。它解决的是后续结果是否可追溯的问题：12 阶段边界、源文件身份、缺失规则、执行器状态字段和最终表结构已经固定，后续计算不需要重新设计总体方案，也不能静默改变 T4 缺测处理或效率表述边界。

字段合同明确区分实测字段、计算派生量和不可用值。尤其是：能量进度不是实测 SOC；液冷功率不是压缩机独立功率；辅助功率不是站内全部辅助功率；相关系数、功率/转速比和增量功率代理都不能解释为 COP 或压缩机效率。

### 2. 产物及其用途

| 产物路径或对象 | 类型 | 用途 | 与核心结论的关系 |
| --- | --- | --- | --- |
| `outputs/分析2/分析2_step_01_轻量输入准入复核与输出字段设计_结果说明.md` | 步骤结果说明 | 保存准入证据、字段合同、限制和下一步门槛 | 本步骤唯一新增文件 |
| `outputs/分析2` | 输出目录 | 隔离后续正式表、图、验证结果 | 已验证不位于原始数据目录 |

本步骤未修改代码、配置、SQL 或脚本，因此按 `plan-review-task` 规则不生成代码说明。

### 3. 与预期的差异

总体无阻断性差异。发现并保留一项单位核验事项：既有项目说明将 `sGlPmp_X_ActuaRPM` 解释为 PCS 水泵实际反馈百分比，但字段名含 `RPM`。后续正式计算前必须用三天实际值域确认输出单位；在确认前内部字段不写死 `_pct` 后缀，也不把它当设定值。

## 五、继承的限制、风险与未决事项

- T4 第二次放电末约 224 秒没有 BMS 温度；结束温度、100% 温度和结束后峰值若缺少合法覆盖必须为空，不得外推或前向填充；
- T2 第一次充电开始后约 17.6 秒没有 BMS 温度，开始边界必须记录实际取值方式和偏移；
- T3 电表存在 1,861 个同秒重复组，后续沿用既有“瞬时字段取同秒均值、累计字段保留一致值”的聚合结果；
- 多源对齐沿用电表秒级主轴、最近邻 0.6 秒容差；不跨 NaN 或大于 2.1 秒的已识别空档插值；
- 温度原始分辨率为 1℃，峰值时刻和短窗口斜率具有离散性；
- 放电功率积分与正向累计电能约有既有差异，后续保留功率积分口径并报告，不能静默修正；
- 现有液冷功率是机组总功率，`P_aux` 只含 AC 箱和液冷机可观测部分；缺少流量、压缩机独立功率及制冷剂焓值，不能评价效率或最优转速；
- 三天初始温度、环境、负荷和阶段间隔并非完全一致，只能做描述性重复性比较；
- 本步骤的 12/12 SHA-256 一致是执行前基线。完成正式产物后仍须再次计算 12 个源文件哈希并逐项比较，当前结果不能替代最终复核；
- 工作区存在其他目录的用户已有修改和未跟踪文件，本任务不得修改、回滚或纳入这些无关内容。

## 六、当前状态与下一步准入条件

- 当前步骤状态：**已完成，等待用户审阅**；
- 整体任务完成度：已完成输入准入、源文件执行前哈希基线和两张正式表字段合同；尚未计算 12 阶段指标、转速分箱统计或综合图；
- 下一步准入条件：用户明确回复“确认”“继续”或“下一步”，且未要求修改本字段合同；
- 建议下一步：只实现并验证“12 阶段指标总表”分析逻辑，生成对应 CSV、Markdown、验证结果说明；若修改脚本，另生成该步骤代码说明。下一步不同时开展转速分箱或综合图。

## 七、修订记录

| 日期 | 修订原因 | 结果或证据变化 |
| --- | --- | --- |
| 2026-11-23 | 首次生成 | 完成 7 份证据读取、12 阶段复核、12 个源文件哈希复核、输出隔离检查和字段合同设计 |
