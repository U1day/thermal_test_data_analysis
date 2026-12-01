# 分析2 步骤 04：双子图综合图——代码说明

> **2026-11-24方向纠正：** 原步骤记录基于此前给出的相反充放方向，方向性标签和结论已失效。正确顺序为第一次放电、第一次充电、第二次放电、第二次充电；阶段时间和原始数值不变。当前正式图表、统计表及方向纠正总结果说明优先于本文旧方向性叙述。


## 一、代码在本步骤中的作用

### 1. 要支持的任务结果

本步骤新增一个绘图脚本和一个独立图形验证脚本。绘图脚本读取步骤03已经验收的31行分箱表及分析元数据，同时只读重载三天十二阶段的82,054个联合有效样本，生成同一Figure中的两个主子图并原子发布SVG、PNG。验证脚本从磁盘重新读取图像和分箱输入，检查图像结构、中文、像素、数据口径和原始源文件保护。

代码不修改步骤03分箱算法，不重新执行完整原始数据审计，也不生成分日图或最终综合报告。

### 2. 涉及文件总览

| 文件路径 | 新建/修改 | 职责 | 本步变化 |
| --- | --- | --- | --- |
| `plot_compressor_power_contribution.py` | 新建 | 生成双子图SVG和PNG | 实现原始六边形密度、分位数误差线、占比柱状图和原子发布 |
| `validate_compressor_power_figure.py` | 新建 | 独立回读验证图形 | 检查SVG文本/坐标轴、PNG像素、分箱合同、占比闭合和源哈希 |

### 3. 执行流程与文件关系

`plot_compressor_power_contribution.py`首先读取`分析2_压缩机转速功率分箱统计表.csv`和分析元数据；再复用步骤03的阶段加载与滞后配对逻辑重载原始分布，要求有效样本数与元数据完全一致；随后用正式表画分位数和占比，用原始样本画密度，最后从同一Figure原子写出SVG与PNG。

`validate_compressor_power_figure.py`不使用绘图内存对象，而是重新读取磁盘上的SVG、PNG、CSV和元数据。验证通过后生成`分析2_压缩机转速功率与能量贡献_验证结果.json`。

## 二、逐文件代码解释

### 1. `plot_compressor_power_contribution.py`

#### 常量与模块配置

- `DEFAULT_OUTPUT_DIR`固定为`outputs/分析2`；
- `FIGURE_NAME`固定正式文件基名；
- 三种颜色分别用于中位数/分位数、运行时间占比和液冷耗电占比；
- Matplotlib使用`Agg`无界面后端，适合命令行重复生成。

#### `configure_matplotlib()`

- 中文字体优先使用Microsoft YaHei和SimHei，缺失时回退DejaVu Sans；
- `svg.fonttype="none"`保留SVG可编辑文字；
- 固定`svg.hashsalt`，防止SVG内部元素ID在相同输入重跑时变化；
- 固定Figure与保存DPI，并正确显示负号。

#### `_read_inputs(output_dir)`

- 检查步骤03正式CSV和元数据存在；
- CSV按`utf-8-sig`读取，JSON按UTF-8读取；
- 强制要求31行且分箱方法为`actual_level`，避免误用未验收的250 rpm表或其他版本；
- 返回DataFrame和元数据字典供`main`及`build_figure`使用。

#### `_load_plot_samples(applied_lag_s)`

- 调用步骤03的`_load_stage_frames()`只读加载T2/T3/T4十二个确认阶段；
- 若正式元数据指定非零滞后，则调用`_pair_at_lag`按相同定义重新配对；本次正式滞后为0秒；
- 只保留压缩机实际转速、液冷正向功率和四个执行器状态全部有效的样本；
- 返回两列绘图数据。执行器字段不直接画出，但参与有效样本口径，确保原始分布与正式分箱一致。

#### `_as_bool(series)`

兼容pandas把CSV布尔列读成原生bool或字符串的两种情况，统一返回布尔掩码，避免字符串`"False"`被普通`astype(bool)`误判为真。

#### `build_figure(table, metadata)`

这是绘图主函数：

1. 从元数据读取正式滞后，重载原始有效样本，并要求行数等于元数据中的82,054；
2. 按`bin_order`排序正式表，拆分达到60秒的29档与不足60秒的2档；
3. 创建上下两个共享横轴的主子图，上图高度比例较大以容纳密度和分位数；
4. 上图用`hexbin`画原始样本。`gridsize=(64,42)`、`bins="log"`、`mincnt=1`使高密度主带和稀疏离群点都可见；色条明确为六边形内样本数的对数色阶；
5. 正转速可比较档位用橙色连线、中位数圆点及不对称P10～P90误差线；0 rpm单独画点，不用连线跨越无数据的0～900 rpm区间；
6. 500 rpm和2300 rpm以灰色叉号标示，仅说明位置，不给出正式分位区间比较；
7. 下图在同一数值转速轴上左右错开两组窄柱，分别表示运行时间占比和液冷耗电占比；31个真实档位全部保留；
8. 脚注明确样本量、原始时间戳积分、0秒滞后、0 rpm基线不可比及占比分母；脚注放在下子图坐标系外，配合`tight`边界保存，避免与横轴重叠；
9. 返回Figure，不在函数内写文件，便于职责分离。

#### `_atomic_savefig(fig, output_dir)`

- 依次把同一Figure保存为SVG和PNG；
- 先写同目录隐藏`.part`文件，再用`replace`原子发布；
- SVG元数据移除动态日期并固定Creator，PNG固定Software字段；结合固定SVG哈希盐，使相同输入的两种图像能够逐字节重现；
- 两种格式全部写完后关闭Figure，释放内存。

#### `parse_args()`与`main()`

- 命令行仅接受输出目录，默认使用统一`outputs/分析2`；
- `ensure_safe_output_dir`拒绝写入原始数据目录；
- `main`按“配置→读正式输入→构图→原子保存”执行，不调用后续综合报告步骤。

### 2. `validate_compressor_power_figure.py`

#### `_require(condition, message)`

统一验收断言。任一结构或数据合同失败即非零退出，不发布`status=passed`。

#### `_as_bool(series)`

与绘图脚本相同的稳健布尔解析，用于核对29个可比较档位和0个有效基线档位。

#### `_validate_png(path)`

- 读取前24字节，核对PNG签名和IHDR宽高；
- 要求尺寸至少2400×1500；
- 使用Matplotlib重新读取像素数组，检查二维/三维结构；
- 计算RGB像素标准差并要求大于0.03，防止尺寸正常但内容空白。本次为0.1861。

#### `_validate_svg(path)`

- 使用XML解析器回读SVG，要求根节点为SVG；
- 统计Matplotlib的`axes_`组。本图有两个主图和一个色条，共3组；
- 读取文本节点，要求标题、功率单位、转速单位、两个占比图例、P10～P90和0 rpm不可比说明共7项中文文本全部存在；
- 要求至少50个文本节点，本次为60个，保证刻度和图例没有被转成不可检索路径或丢失。

#### `_validate_data_contract(output_dir)`

- 回读分箱CSV和元数据；
- 强制31行、实际档位法、0秒正式滞后和82,054个有效样本；
- 核对29个档位达到60秒、0个基线档位有效；
- 分别要求运行时间占比和液冷耗电占比在浮点容差内闭合到100%。

#### `validate(output_dir)`

检查成对SVG/PNG存在，串联SVG、PNG、数据合同和步骤02源文件哈希验证，形成统一结果字典。源文件检查复用`validate_thermal_analysis2._verify_source_hashes()`，最终要求12/12与既有审计一致。

#### `_atomic_write_json(payload, path)`

验证结果先写隐藏`.part`再替换正式JSON，避免中断时留下半写验证文件。

#### `parse_args()`与`main()`

安全解析输出目录，执行完整验证；只有全部通过才发布验证JSON并打印结果。

## 三、代码验证与审阅建议

### 1. 实际执行命令

```powershell
D:\toolProject\miniforge3\envs\bms-analysis\python.exe plot_compressor_power_contribution.py
D:\toolProject\miniforge3\envs\bms-analysis\python.exe validate_compressor_power_figure.py
```

结果：正式SVG/PNG生成成功；验证器返回`status=passed`，3个SVG坐标轴组、60个文本节点、3080×2180 PNG、31档、82,054样本、29个可比较档位、0个有效基线档位及12/12源哈希均通过。

### 2. 确定性重跑

固定SVG哈希盐和元数据后连续执行两次绘图脚本。两次结果：

- SVG SHA-256均为`C8E1819D55061BB7F85D5B0192FF8C06B36D8EB9F5561BA450A3013E2996435B`；
- PNG SHA-256均为`78A9777255A1B360DB95AC6B34427576CF3B3EB9D73148AAFE12419A10B35C8C`。

### 3. 目视与回归验证

- 使用原始分辨率回读PNG，确认中文字体、图例、密度色条、误差线、31档刻度、双柱和脚注可读；
- 首次目视发现脚注与横轴标签重叠，修改脚注坐标后重新生成并再次目视，最终无重叠；
- `validate_compressor_power_bins.py`和`validate_thermal_analysis2.py`继续通过；
- `validate_thermal_round1.py`的基础配置与T4扩展配置均通过，既有SVG/PNG/统计JSON未受影响；
- 两个新增Python文件通过AST语法解析，Matplotlib 3.11.2、pandas 3.0.3、NumPy 1.26.4导入正常。

### 4. 建议审阅顺序

1. 先看`build_figure`，确认密度、60秒准入、0 rpm单独处理和两组占比柱；
2. 再看`_load_plot_samples`，确认绘图原始样本与步骤03联合有效口径一致；
3. 查看`_atomic_savefig`，确认原子发布和确定性元数据；
4. 最后看验证器的`_validate_svg`、`_validate_png`和`_validate_data_contract`，确认图像结构与数据口径都从磁盘独立验证。

## 四、剩余代码边界

- 当前绘图脚本只生成已确认的三天合并双子图，不生成分日图、稳定样本图或额外阶段图；
- 稳定30秒样本只在四档达到60秒，因此未叠加到正式图；
- 图中没有辅助功率曲线，因为已确认综合图的主关系是压缩机转速—液冷机正向功率；辅助功率仍保留在正式分箱表；
- 当前代码不计算COP、效率或最优转速，也不读取或填补T4缺失温度；
- 最终综合结果说明属于下一步，未由绘图入口自动生成。

## 五、修订记录

| 日期 | 修订原因 | 代码或验证变化 |
| --- | --- | --- |
| 2026-11-23 | 首次实现 | 新增双子图生成器和独立图形验证器 |
| 2026-11-23 | 图面返修 | 脚注改为下子图坐标系外定位，消除横轴文字重叠 |
| 2026-11-23 | 确定性增强 | 固定SVG哈希盐，移除动态日期元数据并固定PNG软件元数据 |
| 2026-11-23 | 最终验收 | 完成专用验证、目视复核、双格式哈希重跑和既有产物回归 |
