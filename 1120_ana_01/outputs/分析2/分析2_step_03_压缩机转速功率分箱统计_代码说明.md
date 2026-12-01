# 分析2 步骤 03：压缩机转速—功率分箱统计——代码说明

> **2026-11-24方向纠正：** 原步骤记录基于此前给出的相反充放方向，方向性标签和结论已失效。正确顺序为第一次放电、第一次充电、第二次放电、第二次充电；阶段时间和原始数值不变。当前正式图表、统计表及方向纠正总结果说明优先于本文旧方向性叙述。


## 一、代码在本步骤中的作用

本步骤扩展公共液冷数据加载器，使其读取执行器状态；新增分析脚本，把三天十二阶段的实际压缩机转速、液冷功率和执行器状态转换为 31 行分箱表；新增独立验证器，从磁盘回读正式产物并检查字段、统计闭合、准入门槛、基线限制、阶段覆盖和源文件哈希。

代码没有生成双子图，没有改动原始 CSV，也没有修改既有十二阶段配置。

## 二、涉及文件总览

| 文件 | 新建/修改 | 本步职责 |
| --- | --- | --- |
| `thermal_round1_data.py` | 修改 | 在既有液冷只读加载流程中增加水泵、风扇和 PCS 水泵字段 |
| `analyze_compressor_power_bins.py` | 新建 | 滞后扫描、档位选择、稳定样本判定、分箱统计及正式产物发布 |
| `validate_compressor_power_bins.py` | 新建 | 独立回读并验证 31×66 分箱表及源文件保护 |

## 三、逐文件代码解释

### 1. `thermal_round1_data.py`

#### `load_liquid(config)`

在原有时间、进出水温、环境温度和压缩机实际转速之外，新增以下只读映射：

- `sGlTm_X_BattPmpPwmSpdReq → battery_pump_request_pct`；
- `sGlTm_X_Rad1FanPwmSpdReq → fan1_request_pct`；
- `sGlTm_X_Rad2FanPwmSpdReq → fan2_request_pct`；
- `sGlPmp_X_ActuaRPM → pcs_pump_actual_feedback`。

四列沿用公共加载器的数值转换、排序、重复时间处理、审计缺失计数和 0.6 秒最近邻对齐。字段命名明确区分“请求”与“实际反馈”，避免把风扇/电池水泵请求写成实际状态。既有绘图只读取原字段，多列不会改变原图逻辑；最终基础和 T4 扩展验证均通过。

### 2. `analyze_compressor_power_bins.py`

#### 常量与 `bin_table_columns()`

固定 CSV、Markdown、元数据文件名及 66 个有序字段。字段按标识、全部样本、稳定30秒样本、执行器状态、基线/条件代理和 T2/T3/T4/充放电/循环分层组织，CSV 与验证器共享顺序。

#### `_epoch_seconds(series)` 与 `_load_stage_frames()`

- `_epoch_seconds` 显式把 `datetime64[ns]` 转成 epoch 秒，避免 pandas 时间单位漂移；
- `_load_stage_frames` 调用公共 `load_day` 读取 T2/T3/T4，再按固定 `DAY_CONFIGS` 截取 12 个阶段；写入日期、阶段、方向和循环标签，并保留原始时间戳。

#### `_pair_at_lag(frame, lag_s)` 与 `scan_power_lag(frames)`

- 对 -10～+10 秒逐秒构造转速与未来/过去液冷功率配对；正滞后定义为 `rpm(t)` 对 `power(t+lag)`；
- 每个滞后保存样本数和 Pearson 相关系数；
- 只有最佳相关比零滞后至少提高 0.002，且最佳点不在扫描边界，才应用该滞后；本次不满足，正式统计使用 0 秒。

#### `_select_binning(samples)` 与 `_apply_bins(samples, profile)`

- 检查正转速样本贴近 50 rpm 档位的比例及档位数量；
- 贴档比例足够高且档位数不超过 40 时采用实际档位，否则使用 250 rpm 分箱；
- 本次贴档比例为 100%，采用 31 个实际档位；
- `_apply_bins` 写入数值分箱键和审阅标签，无效转速保持缺失，不强制归箱。

#### `_mark_stable_samples(samples)`

按日期和阶段分别扫描连续运行段。段边界由以下任一变化触发：时间倒退/间隔超过 2.1 秒、实际转速 50 rpm 档变化、电池水泵或风扇请求 0.1% 档变化、PCS 水泵实际反馈 1% 档变化。只有距该连续段起点达到 30 秒的样本才标记为稳定样本。

PCS 水泵取 1% 档是为了容纳 90 与 90.4 的测量抖动；原值仍保留在状态范围说明中。

#### `_valid_sample_mask(samples, scope)`

统一定义全部样本和稳定样本的有效行：转速、液冷正向功率和四个执行器状态均须有限；稳定口径另外要求 `stable_30s=True`。缺失状态不会按零处理。

#### `_interval_totals(samples, scope, bin_key)`

按原始时间戳计算每个箱的有效时长与液冷耗电：

- 相邻端点都有效、同属一个阶段、时间差为正且不超过 2.1 秒才积分；
- 同箱端点把完整区间和梯形能量归给该箱；
- 跨箱端点把时长和梯形能量各 50% 分到两个端点箱；
- 稳定口径要求两个端点都为稳定样本。

初版只累计同箱端点，导致档位切换区间未进入任何箱。审阅中发现后改为端点 50/50 分配；最终分类总量与占比闭合均基于修正实现。

#### `_power_statistics(frame, prefix)`

为液冷机正向功率和可观测辅助功率计算均值、中位数、P10、P90。辅助功率只作为系统层补充，不进入压缩机效率解释。

#### `_state_summary(series)`、`_mode_state(frame)` 与 `_state_mask(frame, state)`

- `_state_summary` 输出执行器的众数和实际范围；
- `_mode_state` 对四个离散化执行器状态组成的联合状态求众数及占比；
- `_state_mask` 选取与指定联合状态一致的样本，用于严格可比的 0 rpm 基线判断。

#### `_duration_for_bin(...)`

复用原始时间戳和连续性条件计算某一分箱/状态子集的有效时长，作为 60 秒准入和基线可比时长证据。

#### `build_bin_table()`

主计算流程：

1. 加载 12 阶段并执行滞后扫描；
2. 选择实际档位或 250 rpm 分箱，标记连续稳定 30 秒样本；
3. 分别计算全部样本和稳定样本的行数、有效时长、日期/阶段数、液冷及辅助功率分布、耗电和占比；
4. 写入四个执行器状态摘要；
5. 只有有效时长至少 60 秒时才把该口径标记为可用；
6. 以 0 rpm 稳定样本的联合主导状态评估固定基线。要求主导占比至少 80%、状态时长至少 60 秒、目标档位存在同状态至少 60 秒；不满足时，基线及条件代理字段留空并记录原因；
7. 对 T2、T3、T4、充电、放电、循环1、循环2分别计算达到 60 秒门槛的液冷功率中位数；
8. 返回 66 列正式表和包含分箱、滞后、稳定规则、样本数、分类总量、区间分配及零转速基线的元数据。

#### `_format_value(...)`、`_markdown_table(...)` 与 `render_markdown(...)`

将同一 DataFrame 分组渲染为审阅用 Markdown。缺失值显示为 `NA`，表前明确说明口径、滞后决定、稳定规则、占比分母和基线限制；Markdown不是另一套计算。

#### `_atomic_write_csv(...)`、`_atomic_write_text(...)` 与 `_atomic_write_json(...)`

三个正式产物先写同目录 `.part` 再原子替换。CSV 用 `utf-8-sig`，Markdown/JSON 用 UTF-8；JSON 禁止写入非标准 `NaN`。

#### `parse_args()` 与 `main()`

默认输出目录为 `outputs/分析2`，通过公共安全检查确认输出不在原始数据目录。`main` 只构建分箱表、Markdown和元数据，不调用绘图步骤。

### 3. `validate_compressor_power_bins.py`

#### `_require(condition, message)`

统一验证断言；任何关键条件失败即以非零退出，不发布 `passed` 结果。

#### `_verify_structure(frame, metadata)`

检查 66 列及顺序、31 行、分箱键唯一递增、标签完整、0 rpm 唯一、元数据方法为 `actual_level`，并核对正式使用滞后。

#### `_verify_scope_statistics(frame)`

对全部与稳定两种口径检查：时长/能量非负、P10≤中位数≤P90、稳定量不超过全部量、各自运行时间和液冷耗电占比闭合到 100%。

#### `_verify_eligibility_and_strata(frame)`

核对 60 秒可用标记和不可用原因；检查所有日期/方向/循环分层中位数只有在相应有效时长至少 60 秒时才允许出现。

#### `_verify_baseline(frame, metadata)`

核对 0 rpm 主导状态占比与表内记录一致；若基线无效，强制所有基线扣除和条件代理字段为空且原因非空，防止无可比状态时生成伪基线。

#### `_verify_lag(metadata)`

核对 -10～+10 秒共 21 个扫描点、零滞后与最佳点、提升量和应用规则；只有满足提升阈值且最佳点不在边界时才允许非零正式滞后。

#### `_verify_classified_coverage(frame, output_dir)`

读取步骤02十二阶段总表，比较分箱分类时长/液冷耗电与阶段总量；输出已分类、未分类和覆盖率，确认未分类部分没有被补零或强制归箱。

#### `_verify_markdown(path, columns, frame)`

要求 Markdown 可读、包含全部 66 个字段名和全部转速箱标签，并包含稳定样本、基线、COP/效率限制等关键口径说明。

#### `validate(output_dir)`

从磁盘回读 CSV、Markdown和元数据，串联上述检查，再调用步骤02验证器的源哈希检查，要求 12/12 原始文件仍与审计基线一致。

#### `_atomic_write_json(...)`、`parse_args()` 与 `main()`

只有全部检查通过才原子发布 `分析2_压缩机转速功率分箱统计表_验证结果.json`，并打印完整验证摘要。

## 四、实际执行与验证

### 1. 正式分析

```powershell
D:\toolProject\miniforge3\envs\bms-analysis\python.exe analyze_compressor_power_bins.py
```

结果：生成 31 行、66 列 CSV，同源 Markdown和分析元数据。

### 2. 专用验证

```powershell
D:\toolProject\miniforge3\envs\bms-analysis\python.exe validate_compressor_power_bins.py
```

结果：`status=passed`；全部样本与稳定样本占比闭合、29/4 个可用箱、0 个有效基线箱、阶段时长/能量覆盖约 99.63%、12/12 源哈希通过。

### 3. 确定性重跑

重跑分析脚本前后分别计算 CSV、Markdown和元数据 SHA-256，三个哈希完全一致。Conda `run` 包装器曾在回显包含异常字符的数据审计文本时触发 GBK `UnicodeEncodeError`；随后直接调用同一 `bms-analysis` 环境的 `python.exe`，脚本退出码为 0。该包装器错误未作为成功证据，最终验收以直接解释器退出码、稳定哈希和独立验证器为准。

### 4. 回归和语法验证

```powershell
D:\toolProject\miniforge3\envs\bms-analysis\python.exe validate_thermal_analysis2.py
D:\toolProject\miniforge3\envs\bms-analysis\python.exe validate_thermal_round1.py --profile base --expect all
D:\toolProject\miniforge3\envs\bms-analysis\python.exe validate_thermal_round1.py --profile t4-extension --expect all --output-dir .\outputs\绘图1_T4扩展
```

结果：步骤02的 12×119 总表继续通过；T2/T3 基础 SVG/PNG/统计 JSON 和 T4 扩展 SVG/PNG/统计 JSON 均可回读。三个本步相关 Python 文件也通过 AST 语法解析。

## 五、建议审阅顺序

1. 先审阅 `_mark_stable_samples`，确认“连续30秒”和四个执行器状态定义；
2. 再审阅 `_interval_totals`，确认原始时间戳积分及切换区间 50/50 归属规则；
3. 审阅 `build_bin_table` 的 60 秒准入、0 rpm 80% 主导状态门槛和分层字段；
4. 最后审阅验证器的占比闭合、无效基线强制为空、阶段覆盖和源哈希检查。

## 六、剩余代码边界

- 当前分析脚本不生成综合图；
- 稳定样本门槛和基线门槛已记录在元数据中，后续绘图不得绕过门槛把不可用稳定值画成可靠结论；
- 后续双子图应以正式分箱 CSV 为输入，不应重新定义分箱或生成第二套统计；
- T4 第二次放电温度缺测约束仍由步骤02表继承，后续图文不得伪造末端温度。

## 七、修订记录

| 日期 | 修订原因 | 代码或验证变化 |
| --- | --- | --- |
| 2026-11-23 | 首次实现 | 公共加载器增加四个执行器字段；新增分析与验证脚本 |
| 2026-11-23 | 本步骤内修正 | `_interval_totals` 对跨箱切换区间采用端点 50/50 分配，补足分类时长与能量闭合 |
| 2026-11-23 | 最终验收 | 加入确定性重跑、专用验证、步骤02与既有绘图回归和 AST 检查 |
