# CFD 算例全流程说明（部署 → 计算 → 验证 → 批处理）

本文用一个**真实算出来的算例**，把 CFD 自动化的每一步讲透，包括前置部署工作。

两条路线，同一套流程思想：

| 路线 | 求解器 | 许可证 | 本文中的状态 |
| --- | --- | --- | --- |
| **A. auto-cfd（本机可跑）** | 本仓库自带的 SIMPLE 求解器（NumPy/SciPy） | 不需要 | ✅ 已实际计算，结果与文献基准对比通过 |
| **B. PyFluent + Ansys Fluent（生产）** | Ansys Fluent | 需要 | ⚠️ 脚本已写好，但开发机是 macOS 且无许可证，**未端到端验证** |

算例：**顶盖驱动方腔（lid-driven cavity）**——CFD 界验证新求解器的标准题，
有公开基准解（Ghia, Ghia & Shin 1982），所以"算得对不对"能被客观检验，而不是"看着挺像"。

---

# 第一部分：部署

## 1. 路线 A 部署（5 分钟，无需 Ansys）

```bash
cd 2026.07-AUTO-FAE
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .
```

依赖只有 numpy / scipy / pandas / matplotlib / pyyaml。自检：

```bash
autocfd doctor
```

```
auto-cfd 0.1.0
python   3.14.6
  numpy              2.5.1
  scipy              1.18.0
  pandas             3.0.5
  matplotlib         3.11.1
  yaml               6.0.3
  ansys.fluent.core  MISSING (optional)

backends:
  builtin : ready (SIMPLE, steady incompressible, lid-driven cavity)
  fluent  : not available — pip install ansys-fluent-core (needs a licensed Fluent)
```

> scipy 需 ≥ 1.12（用到 `bicgstab(rtol=...)` 参数）。

## 2. 路线 B 部署（PyFluent + Fluent）

### 2.1 先决条件

| 项目 | 要求 | 说明 |
| --- | --- | --- |
| 操作系统 | Windows 或 Linux | **macOS 不支持 Fluent**，只能用路线 A 或连远程服务器 |
| Ansys Fluent | 2022R2 及以上 | 2023R1+ 的 settings API 最稳定 |
| 许可证 | 可用的 Fluent 许可 | 并行核数受 HPC 许可限制 |
| Python | 3.10 ~ 3.13 | PyFluent 尚未跟进 3.14 |
| 网络 | 首次运行需联网 | 下载官方示例网格（约 1 MB），之后走缓存 |

### 2.2 安装

```bash
pip install ansys-fluent-core
```

验证安装与本机 Fluent 能否被发现：

```bash
python -c "import ansys.fluent.core as f; print(f.__version__)"
```

### 2.3 让 PyFluent 找到 Fluent

按优先级三选一：

```bash
# ① 环境变量（推荐，一次配置长期有效）
export AWP_ROOT242=/usr/ansys_inc/v242              # Linux
setx AWP_ROOT242 "C:\Program Files\ANSYS Inc\v242" # Windows
```

```python
# ② 代码里显式指定版本
launch_fluent(product_version="24.2")
```

```bash
# ③ 脚本参数
python fluent/fluent_mixing_elbow.py --version 24.2
```

### 2.4 远程 / 集群模式（服务器上没有显示器时）

服务器端启动一个常驻的 Fluent 会话：

```bash
fluent 3ddp -gu -sifile=server.txt
```

`server.txt` 里会写出 IP 和端口，客户端连过去：

```bash
python fluent/fluent_mixing_elbow.py --connect 192.168.1.50:63084
```

集群作业则把脚本连同 `-t<核数>` 一起丢给调度器即可，全程 `ui_mode="no_gui"`，不需要图形界面。

### 2.5 部署自检

```bash
python fluent/fluent_mixing_elbow.py --dry-run    # 不启动 Fluent，只打印将执行的流程
```

---

# 第二部分：算例与每一步详解（路线 A，已实际计算）

## 步骤 0：算例是什么

1 m × 1 m 方腔内充满不可压缩流体，顶盖以 U = 1 m/s 向右滑动，其余三面为静止无滑移壁面。
唯一的相似准数是雷诺数 **Re = ρUL/μ**。

为什么选它做第一个算例：

- 无进出口，边界条件干净，不会用"边界条件设错"掩盖求解器的问题；
- 有公认的基准解，可以量化"算得准不准"；
- Re 一调高就出现二次涡，能检验非线性对流项的处理是否正确。

## 步骤 1：写算例文件（对应 GUI 里点几十下的所有设置）

`cases/cavity_re100.yaml`：

```yaml
name: cavity_re100
backend: builtin

model:            # 几何
  type: cavity
  length: 1.0
  height: 1.0

fluid:            # 物性：给 Re 自动反算 μ = ρUL/Re（也可直接给 viscosity）
  density: 1.0
  reynolds: 100.0

boundary:         # 边界条件：顶盖速度，其余三面无滑移
  lid_velocity: 1.0

mesh:             # 网格：均匀交错网格 64×64
  nx: 64
  ny: 64

solve:            # 求解器控制
  scheme: central       # 对流项离散：中心差分（延迟修正）
  relax_uv: 0.7         # 动量亚松弛
  relax_p: 0.3          # 压力亚松弛
  max_iterations: 3000
  tolerance: 1.0e-6     # 缩放残差收敛判据

outputs:
  contours: true
```

字段写错、Re 和 μ 同时给、网格数不是整数……都会在**求解开始前**报错并指出字段路径。

## 步骤 2：网格与变量布置（交错网格）

`auto_cfd/grid.py`。压力在单元中心，u 在竖直面上，v 在水平面上：

```
        v(i, j+1)
    ┌───────▲───────┐
    │               │
  u(i,j)  p(i,j)   u(i+1,j)
    ►               ►
    │               │
    └───────▲───────┘
        v(i, j)
```

为什么不用同位网格：压力与速度存在同一点时，离散动量方程感受不到"棋盘状"压力振荡，
必须再加 Rhie-Chow 插值去压制。交错布置天然不存在这个问题——64×64 网格即 4096 个压力单元、
2016 个 u 未知量、2016 个 v 未知量。

## 步骤 3：组装动量方程（对流 + 扩散）

`auto_cfd/simple.py` 的 `_u_momentum` / `_v_momentum`。对每个控制体做通量平衡，得到五点格式：

```
aP·u_P = aE·u_E + aW·u_W + aN·u_N + aS·u_S + b
```

- **隐式部分用一阶迎风**：保证系数矩阵对角占优，怎么都不会发散；
- **显式部分做延迟修正**（Khosla-Rubin）：`源项 += 迎风对流 − 中心对流`，
  收敛后隐式的迎风被完全抵消，实际生效的是**二阶中心差分**。既稳又准，这也是
  Fluent 里"一阶迎风先跑通、再切二阶"这个经验做法的自动化版本。
- 壁面（顶盖/底面/侧壁）用半格距离的扩散系数，顶盖那一行额外加上 `2μΔx/Δy · U_lid` 的源项——
  这就是"顶盖拖动流体"在离散层面的样子。

## 步骤 4：压力修正方程（SIMPLE 的核心）

用当前压力解出的速度 u\* 一般不满足连续性，每个单元有质量不平衡 b'：

1. 由动量方程系数得到 `d = A_face / aP`；
2. 组装 p' 的泊松型方程 `aP·p' = Σ aNB·p'NB + b'`；
3. 速度修正 `u = u* + d·(p'_W − p'_E)`，压力修正 `p = p* + α_p·p'`。

方程全是 Neumann 边界（压力只有相对值有意义），矩阵奇异，所以固定一个单元 `p'(0,0)=0` 作参考点。
实测修正后单元质量不平衡为 **1.6e-18 kg/s**——机器精度量级，连续性是被严格满足的。

## 步骤 5：亚松弛与收敛判据

- 动量亚松弛 0.7、压力亚松弛 0.3（SIMPLE 的经典取值，两者之和 ≈ 1）；
- 残差按 Fluent 的口径**缩放**：用前 5 次迭代中的最大残差做分母，因此曲线都从 ~1 开始往下掉；
- 三个方程（连续性、x 动量、y 动量）的缩放残差都 < 1e-6 才算收敛。

> 踩过的坑：内层线性方程组（bicgstab）的容差必须比外层收敛判据**更严**。
> 一开始内层用 1e-4，外层残差就卡在 1e-3 下不去——不是物理不收敛，是被内层误差托住了。
> 现在内层容差自动取 `外层容差 × 1e-3`，同一算例从"3000 步不收敛"变成"464 步收敛"。

## 步骤 6：运行

```bash
autocfd run cases/cavity_re100.yaml
```

实际输出：

```
run directory: runs/cavity_re100_20260805-082417
cases to solve: 1 (backend: builtin, workers: 1)
[1/1] cavity_re100
  mesh 64x64 cells | Re = 100 | mu = 0.01 Pa·s | scheme = central
  ok
done: 1 ok, 0 failed in 10.14 s
```

结果目录：

```
runs/cavity_re100_.../
├── cases/cavity_re100/case.yaml                # 解析后的完整输入（可复现）
│                      velocity_streamlines.png # 速度云图 + 流线
│                      pressure.png             # 静压云图 + 流函数等值线
│                      residuals.png            # 残差曲线
│                      centrelines.png          # 中心线速度剖面
├── summary.csv / results.json                  # 指标表
├── run.json                                    # 环境、耗时、参数
└── report.html                                 # 图文报告
```

## 步骤 7：先看残差，再看云图

`residuals.png` 是 CFD 工程师的第一诊断工具。Re=1000 那个工况：三条残差光滑单调下降，
2158 步跨过 1e-6。若曲线在 1e-3 附近横盘或来回震荡，就该降亚松弛、加密网格或换离散格式——
本框架里这三件事都只是改 YAML 里的一行。

## 步骤 8：看流场

Re=1000 的速度云图与流线（`velocity_streamlines.png`）：主涡位于 (0.531, 0.563)，
左下角、右下角各有一个二次涡，顶盖和右壁附近是薄边界层——与文献中 Re=1000 的经典图一致。

## 步骤 9：与文献基准对比（这一步决定结果能不能用）

`summary.csv` 里 auto-cfd 会自动附上基准对比列（当 Re 命中 100/400/1000 时）：

| Re | 迭代步 | 本文 u_min | Ghia u_min | 偏差 | 本文主涡 | Ghia 主涡 | 质量不平衡 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 100 | 1568 | −0.21279 | −0.21090 | **−0.9%** | (0.609, 0.734) | (0.617, 0.734) | 1.6e−18 |
| 400 | 1383 | −0.32009 | −0.32726 | **+2.2%** | (0.563, 0.609) | (0.555, 0.606) | 1.7e−18 |
| 1000 | 2158 | −0.36614 | −0.38289 | **+4.4%** | (0.531, 0.563) | (0.531, 0.563) | 1.6e−18 |

（u_min = 竖直中心线上 u 的最小值，基准出自 Ghia, Ghia & Shin 1982, J. Comput. Phys. 48:387-411）

偏差随 Re 增大而增大，符合预期：Re 越高边界层越薄，64×64 的固定网格分辨不足。
这不是 bug，而是**离散误差**——下一步就是量化它。

## 步骤 10：网格无关性验证（不做这一步，前面的数都不算数）

```bash
autocfd run cases/cavity_grid_convergence.yaml --workers 4
```

Re=100，四级网格实测：

| 网格 | 单元数 | 迭代步 | u_min | 与 Ghia 偏差 | 主涡位置 | 耗时 |
| --- | --- | --- | --- | --- | --- | --- |
| 16² | 256 | 153 | −0.19546 | +7.3% | (0.625, 0.750) | 0.16 s |
| 32² | 1024 | 464 | −0.20893 | +0.9% | (0.625, 0.750) | 0.91 s |
| 64² | 4096 | 1568 | −0.21279 | −0.9% | (0.609, 0.734) | 9.9 s |
| 128² | 16384 | 5565 | −0.21373 | −1.3% | **(0.617, 0.734)** | 158 s |

结论：u_min 单调收敛到约 −0.2137，64²→128² 只变化 0.4%，说明 64² 已进入网格无关区；
128² 的主涡位置 (0.6172, 0.7344) 与 Ghia 的值**完全一致**。
网格收敛解与 Ghia 的 −0.2109 相差 1.3%，属于两种离散方法之间的正常差异（Ghia 用的是
129² 均匀网格 + 多重网格涡量-流函数法，其表列值本身也带约 1% 的不确定度）。

## 步骤 11：批处理——一次跑完多工况

这就是文章里"20 个工况 = 一个 for 循环"的位置。auto-cfd 把循环写成声明式的：

```yaml
# cases/cavity_re_sweep.yaml
study:
  name: cavity_re_sweep
  mode: grid
  parameters:
    fluid.reynolds: [100.0, 400.0, 1000.0]
base: cavity_re100.yaml
```

```bash
autocfd run cases/cavity_re_sweep.yaml --workers 3
```

实测 3 个工况并行 **16.3 秒**跑完（串行约 35 秒），自动产出：
每工况 4 张图 + `summary.csv` + 6 张扫描曲线（指标 vs Re）+ `report.html`。

扫描键是"点号路径"，可以指到任意字段：`mesh.nx`、`solve.relax_p`、`boundary.lid_velocity`、
`fluid.viscosity`……临时改一次不必编辑文件：

```bash
autocfd run cases/cavity_re100.yaml --set mesh.nx=128 --set mesh.ny=128
```

## 步骤 12：结果进入 Python 生态（后处理、拟合、优化）

```python
from auto_cfd import load_study, run_study

summary = run_study(load_study("cases/cavity_re_sweep.yaml"), workers=3)
frame = summary.dataframe()          # pandas DataFrame
print(frame[["case", "reynolds", "u_min_centreline", "benchmark_error_pct"]])
```

需要原始场数据时把 `outputs.field_data` 打开，得到 `field.npz`：

```python
import numpy as np
data = np.load("runs/.../cases/cavity_re100/field.npz")
data["u"], data["v"], data["pressure"], data["stream_function"], data["residual_history"]
```

也可以完全绕开 YAML，直接调求解器：

```python
from auto_cfd import StaggeredGrid, solve_cavity, summarise

solution = solve_cavity(StaggeredGrid(64, 64, 1.0, 1.0), density=1.0,
                        viscosity=0.01, lid_velocity=1.0)
print(summarise(solution).vortex, solution.iterations, solution.converged)
```

## 指标含义速查

| 指标 | 含义 |
| --- | --- |
| `converged` / `iterations` | 是否收敛 / 迭代步数 |
| `residual_continuity/u/v` | 三个方程的最终缩放残差 |
| `mass_imbalance` | 最大单元质量不平衡（应为机器零） |
| `u_min_centreline` / `y_at_u_min` | 竖直中心线 u 的最小值及其高度 |
| `v_max/v_min_centreline` | 水平中心线上 v 的极值 |
| `vortex_x` / `vortex_y` / `stream_extremum` | 主涡位置与强度（流函数极值） |
| `benchmark_u_min` / `benchmark_error_pct` / `vortex_offset` | 与 Ghia 基准的对比（Re 命中时自动附加） |
| `pressure_range_pa` / `n_cells` / `solve_time_s` | 压差范围 / 单元数 / 耗时 |

---

# 第三部分：路线 B —— PyFluent 生产流程

脚本：`fluent/fluent_mixing_elbow.py`（354 行，每一步都有中文注释）。
算例换成 PyFluent 官方示例网格 **mixing elbow**（冷热两股水在弯管内混合），
因为 Fluent 需要真实网格文件，而这个网格能一行代码下载，不必先装前处理软件。

```bash
python fluent/fluent_mixing_elbow.py --dry-run          # 先看流程
python fluent/fluent_mixing_elbow.py --nproc 4 --iterations 150
python fluent/fluent_mixing_elbow.py --connect 192.168.1.50:63084
python fluent/fluent_mixing_elbow.py --velocities 0.6 1.2 2.4 --outdir runs/elbow
```

## 与文章 15 步的逐条对应

| 文章步骤 | 脚本函数 | 关键 API |
| --- | --- | --- |
| 1 环境准备 | `import_pyfluent()` | `pip install ansys-fluent-core` |
| 2 导入模块 | 同上 | `import ansys.fluent.core as pyfluent` |
| 3 启动 Fluent（设核数） | `launch_solver()` | `launch_fluent(mode="solver", processor_count=4, ui_mode="no_gui")` |
| 4 下载/读取网格 | `read_mesh()` | `examples.download_file(...)` + `file.read_case()` + `mesh.check()` |
| 5 求解器设置 | `configure_solver()` | `general.solver.time="steady"`、`methods.p_v_coupling.flow_scheme="SIMPLE"` |
| 6 启动物理模型 | `configure_models()` | `models.energy.enabled=True`、`models.viscous.model="k-epsilon"` |
| 7 定义材料 | `configure_materials()` | `materials.database.copy_by_name(type="fluid", name="water-liquid")` |
| 8 赋材料到域 | `configure_materials()` | `cell_zone_conditions.fluid[zone].material=...` |
| 9 边界条件 | `configure_boundaries()` | `boundary_conditions.velocity_inlet[...]`、`pressure_outlet[...]` |
| 10 求解控制 | `configure_solver()` | 同第 5 步 |
| 11 监测量设置 | `define_reports()` | `solution.report_definitions.surface[...]` |
| 12 初始化 + 迭代 | `initialize()` / `iterate()` | `hybrid_initialize()`、`run_calculation.iterate(iter_count=...)` |
| 13 后处理云图 | `save_contours()` | `results.graphics.contour[...]`、`picture.save_picture()` |
| 14 批处理多工况 | `run_sweep()` | 一次启动，循环里只改边界条件后重新初始化迭代 |
| 15 曲线后处理 | `write_summary()` / `plot_summary()` | CSV + matplotlib |

## ⚠️ 关于这个脚本的可靠性

- 脚本**未在装有 Fluent 的机器上端到端跑过**（本机 macOS + 无许可证），语法与 `--dry-run` 流程已验证；
- PyFluent 的 settings API 名称在不同版本间**确有变动**（例如 `ui_mode` ↔ `show_gui`、
  `velocity_magnitude` ↔ `vmag`、`solver.settings.setup` ↔ `solver.setup`）；
- 因此每一步都用 `@step("…")` 单独包了错误提示：哪一步挂了会明确打印步骤名，
  改那一行即可，不影响其余流程。首次使用建议先用 `--velocities 1.2 --iterations 50` 跑单工况打通。

## 版本差异对照（遇到 AttributeError 时按此改）

| 现象 | 老版本写法 | 新版本写法 |
| --- | --- | --- |
| `launch_fluent()` 参数报错 | `show_gui=False` | `ui_mode="no_gui"` |
| 找不到 `solver.settings` | `solver.setup.models...` | `solver.settings.setup.models...` |
| 入口速度设不上 | `inlet.vmag = {"constant": 0.4}` | `inlet.momentum.velocity_magnitude = 0.4` |
| 版本参数无效 | `version="24.2"` | `product_version="24.2"` |
| 报告计算返回结构不同 | `solver.solution.report_definitions.compute(...)` | 同名但返回 `[{name: [value]}]`，脚本已按新结构解析 |

---

# 第四部分：常见问题

| 现象 | 原因与处理 |
| --- | --- |
| 残差卡在 1e-3 不下降 | 内层线性求解容差不够严（本框架已自动处理）；若自定义了 `tolerance`，检查是否 < 1e-12 |
| 残差震荡发散 | 亚松弛过大：`solve.relax_uv` 降到 0.5、`relax_p` 降到 0.2 |
| 高 Re 结果偏差大 | 网格不足：加密 `mesh.nx/ny`，或先确认 `scheme: central` |
| 结果随网格明显变化 | 尚未进入网格无关区，继续加密直到关键指标变化 < 1% |
| `not converged after N iterations` | 提高 `solve.max_iterations`（Re=1000 在 64² 需约 2200 步，128² 需约 5600 步） |
| 128² 算得慢（约 2.5 分钟） | SIMPLE 的迭代步数随网格加密增长；批量筛选用 32²/64²，定案再上细网格 |
| `--workers` 对 Fluent 无效 | 并行工况需要多份许可证；Fluent 路线请用单实例多核（`--nproc`） |
| 图里中文变方框 | matplotlib 默认字体不含中文；图内标签一律用英文，报告正文中文不受影响 |

---

# 第五部分：能力边界（务必先看）

**auto-cfd 内置求解器能做什么**

- 二维、稳态、不可压缩、层流、单一牛顿流体；
- 交错网格有限体积，SIMPLE 压力-速度耦合，一阶迎风 / 二阶中心（延迟修正）；
- 顶盖驱动方腔几何（矩形域 + 一个滑移壁面）。

**不能做什么**（这些请走 Fluent 路线）

- 湍流模型、传热与浮升力、多相流、燃烧、化学反应；
- 可压缩流、非稳态、进出口边界、复杂几何与非结构网格；
- 三维。

**关于"算得准"的诚实说明**

- 连续性满足到机器精度，Stokes 极限下对称性误差 < 1%，网格收敛单调，
  与 Ghia 基准在 Re=100/400/1000 上的偏差分别为 0.9% / 2.2% / 4.4%（64² 网格）；
- 定量结论请务必自己做一遍网格无关性验证；
- 工程决策请以 Fluent 等经过验证的商用求解器结果为准，内置求解器的定位是
  **方案筛选、流程验证、教学与回归测试**。
