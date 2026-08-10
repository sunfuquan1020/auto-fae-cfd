# auto-fae / auto-cfd 使用说明

把「设边界条件 → 调参数 → 求解 → 导云图 → 换个工况再来一遍」的重复点击，
浓缩成一份 YAML 和一条命令。技术路线来自 PyFluent 的 CFD 自动化流程，本仓库有两套应用：

| 包 | 领域 | 命令 | 生产求解器 | 免许可证求解器 |
| --- | --- | --- | --- | --- |
| `auto_fae` | 结构有限元 | `autofae` | Ansys MAPDL（PyMAPDL） | 内置线弹性平面应力 |
| `auto_cfd` | 计算流体 | `autocfd` | Ansys Fluent（PyFluent） | 内置 SIMPLE 求解器 |

两者共用同一套编排设施：参数扫描、并行、汇总表、扫描曲线、HTML 报告。

- 本文 = 上手 + 常用操作 + 速查
- FEA 详细字段与 MAPDL 接入 → **[USAGE.md](USAGE.md)**
- CFD 部署与算例每一步详解 → **[CFD_USAGE.md](CFD_USAGE.md)**

---

## 1. 安装（5 分钟，不需要 Ansys）

```bash
cd 2026.07-AUTO-FAE
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .
```

自检（会列出依赖版本和两个后端是否可用）：

```bash
autofae doctor
autocfd doctor
```

依赖只有 numpy / scipy / pandas / matplotlib / pyyaml（scipy 需 ≥ 1.12）。
接生产求解器时再按需安装：`pip install ansys-mapdl-core` 或 `pip install ansys-fluent-core`。

## 2. 第一次运行

**结构分析**——左端固定的带孔支架，右端 2 kN 向下载荷：

```bash
autofae run examples/bracket.yaml
```

```
[1/1] bracket
  ok  max_von_mises_mpa=94.27  max_displacement_mm=0.1983  safety_factor=2.493
done: 1 ok, 0 failed in 0.18 s
```

**CFD 分析**——顶盖驱动方腔 Re=100（64×64 网格）：

```bash
autocfd run cases/cavity_re100.yaml
```

```
[1/1] cavity_re100
  mesh 64x64 cells | Re = 100 | mu = 0.01 Pa·s | scheme = central
  ok
done: 1 ok, 0 failed in 10.14 s
```

打开报告：

```bash
open runs/*/report.html          # Windows: start runs\...\report.html
```

## 3. 命令速查

两个 CLI 的子命令完全一致：

| 命令 | 作用 |
| --- | --- |
| `autofae run <file>` / `autocfd run <file>` | 运行单工况或参数扫描（文件里有 `study:` 即为扫描） |
| `... report <run_dir>` | 对已完成的结果目录重新生成 `report.html` |
| `... doctor` | 环境与后端自检 |
| `... init [dir]` | 释放示例算例模板到指定目录 |

`run` 的选项：

| 选项 | 说明 |
| --- | --- |
| `-o, --outdir DIR` | 结果父目录，默认 `runs`（每次运行生成带时间戳的子目录） |
| `--backend NAME` | 覆盖 YAML 里的后端（FEA: `builtin`/`mapdl`；CFD: `builtin`/`fluent`） |
| `--workers N` | 并行进程数，**仅内置求解器支持**（商用求解器每进程要独占许可证） |
| `--set PATH=VALUE` | 临时覆盖任意字段，可重复使用 |
| `--dry-run` | 只列出展开后的工况清单，不求解 |
| `--no-report` | 不生成 HTML 报告 |
| `-v` | 详细日志 |

退出码：`0` 全部成功 · `2` 有工况失败（批处理不中断，失败信息进报告）· `1` 输入或环境错误。

常用组合：

```bash
autofae run examples/bracket.yaml --set model.thickness=12 --set mesh.size=1.0
autocfd run cases/cavity_re100.yaml --set mesh.nx=128 --set mesh.ny=128
autofae run examples/bracket_sweep.yaml --dry-run     # 先看要跑哪些工况
autofae run examples/bracket.yaml --backend mapdl     # 换生产求解器
```

## 4. 结果目录与指标

```
runs/<名称>_<时间戳>/
├── cases/<工况名>/case.yaml        # 解析后的完整输入，可直接再跑一次
│                  *.png            # 该工况的云图/曲线
├── charts/*.png                    # 指标随扫描参数变化的曲线
├── summary.csv                     # 一行一个工况：工况名、状态、扫描参数、全部指标
├── results.json                    # 同样的数据 + 产物路径，便于二次开发
├── run.json                        # 运行元信息：来源文件、参数表、耗时、Python/平台
└── report.html                     # 图文报告（相对路径引图，整个目录可打包发送）
```

每工况出图：

| FEA | CFD |
| --- | --- |
| `contour_von_mises.png` 应力云图 | `velocity_streamlines.png` 速度云图+流线 |
| `contour_displacement.png` 位移云图 | `pressure.png` 静压云图+流函数等值线 |
| `mesh.png` 网格 | `residuals.png` 残差曲线 |
| | `centrelines.png` 中心线速度剖面 |

**FEA 指标**（单位制 mm-N-MPa，密度输入 kg/m³）

| 指标 | 含义 |
| --- | --- |
| `max_von_mises_mpa` / `max_von_mises_elem_mpa` | 最大 von Mises 应力（节点平均 / 单元中心） |
| `max_displacement_mm` / `max_disp_x_mm` / `max_disp_y_mm` | 最大合位移 / 各方向极值（保留符号） |
| `safety_factor` | 屈服强度 ÷ 最大应力（填了 `yield_strength` 才有） |
| `mass_kg` / `compliance_nmm` | 质量（填了 `density`）/ 柔度 F·u，可作优化目标 |
| `reaction_x_n` / `reaction_y_n` | 约束边总反力 —— **与外载对比是最快的建模自检** |
| `n_nodes` / `n_elements` / `solve_time_s` | 规模与耗时 |

**CFD 指标**（单位制 SI）

| 指标 | 含义 |
| --- | --- |
| `converged` / `iterations` | 是否收敛 / 迭代步数 |
| `residual_continuity` / `residual_u` / `residual_v` | 三个方程的最终缩放残差 |
| `mass_imbalance` | 最大单元质量不平衡（应为机器零，实测 ~1e-18） |
| `u_min_centreline` / `y_at_u_min` | 竖直中心线 u 极小值及其高度 |
| `v_max_centreline` / `v_min_centreline` | 水平中心线 v 极值 |
| `vortex_x` / `vortex_y` / `stream_extremum` | 主涡位置与强度 |
| `benchmark_u_min` / `benchmark_error_pct` / `vortex_offset` | 与 Ghia 基准对比（Re 命中 100/400/1000 时自动附加） |
| `pressure_range_pa` / `n_cells` / `solve_time_s` | 压差范围 / 单元数 / 耗时 |

## 5. 写自己的算例

### FEA：`examples/bracket.yaml`

```yaml
name: bracket
backend: builtin              # builtin | mapdl

model:
  type: plate                 # plate=参数化平板 | cdb=导入网格 | macro=APDL 宏（后两者仅 mapdl）
  length: 200.0               # mm
  height: 60.0
  thickness: 8.0
  hole: { diameter: 24.0, x: 70.0, y: 30.0 }    # 可选

mesh:
  size: 2.0                   # 单元边长；不填默认 min(length,height)/20

material:
  youngs_modulus: 210000.0    # MPa
  poissons_ratio: 0.3
  density: 7850.0             # kg/m³，可选 → 输出 mass_kg
  yield_strength: 235.0       # MPa，可选 → 输出 safety_factor

boundary:
  fixed_edge: left            # 单边；多边写 fixed_edges: [left, bottom]

loads:                        # 至少一条
  - { type: force, edge: right, fy: -2000.0 }       # 合力，N
  # - { type: pressure, edge: top, value: 0.5 }     # 法向压力，MPa，正值压入表面

outputs:
  contours: true
  field_data: false           # 打开则额外输出 field.npz
```

### CFD：`cases/cavity_re100.yaml`

```yaml
name: cavity_re100
backend: builtin

model: { type: cavity, length: 1.0, height: 1.0 }   # m

fluid:
  density: 1.0                # kg/m³
  reynolds: 100.0             # 与 viscosity 二选一，给 Re 自动反算 μ = ρUL/Re

boundary:
  lid_velocity: 1.0           # m/s，顶盖向 +x 滑动，其余三面无滑移

mesh: { nx: 64, ny: 64 }

solve:
  scheme: central             # central=二阶中心（延迟修正）| upwind=一阶迎风
  relax_uv: 0.7               # 动量亚松弛
  relax_p: 0.3                # 压力亚松弛
  max_iterations: 3000
  tolerance: 1.0e-6           # 缩放残差判据（与 Fluent 残差定义一致）

outputs: { contours: true, field_data: false }
```

> 字段拼错、缺必填项、孔跑到板外、泊松比越界、Re 与 μ 同时给……都会在**求解开始前**报错并指出字段路径，
> 不会等跑完几十个工况才发现输入错了。

## 6. 参数扫描（把 for 循环写成声明）

```yaml
# examples/bracket_sweep.yaml
study:
  name: bracket_sweep
  mode: grid                  # grid=全因子组合 | zip=按序号一一对应
  parameters:                 # 键是「点号路径」，值是取值列表
    model.thickness: [6.0, 8.0, 10.0, 12.0]
    loads.0.fy: [-1000.0, -2000.0, -3000.0]

base: bracket.yaml            # 基准工况文件（相对本文件）；或用 case: 内联整个工况
```

```bash
autofae run examples/bracket_sweep.yaml --workers 4     # 12 个工况，实测 1.3 s
autocfd run cases/cavity_re_sweep.yaml --workers 3      # Re=100/400/1000，实测 16.4 s
```

路径可指向任意字段，包括列表下标：

| 目的 | 扫描参数 |
| --- | --- |
| 选板厚 / 载荷谱 | `model.thickness` / `loads.0.fy` |
| 孔径影响 | `model.hole.diameter` |
| 雷诺数 | `fluid.reynolds` |
| 网格无关性验证 | `mesh.size`（FEA）/ `mesh.nx` + `mesh.ny`（CFD，用 `mode: zip`） |
| 求解参数敏感性 | `solve.relax_p`、`solve.scheme` |

扫描完自动产出 `charts/<指标>__vs__<参数>.png`，工况名带上参数值（`bracket__thickness=8_fy=-2000`）。

现成模板：

```
examples/bracket.yaml              单工况（带孔支架）
examples/bracket_sweep.yaml        厚度 × 载荷 全因子 12 工况
examples/mesh_convergence.yaml     FEA 网格无关性
examples/mapdl_bracket.yaml        MAPDL 后端配置示例
cases/cavity_re100.yaml            CFD 单工况
cases/cavity_re_sweep.yaml         雷诺数扫描
cases/cavity_grid_convergence.yaml CFD 网格无关性
```

## 7. Python API

```python
from auto_fae import load_study, run_study          # CFD 换成 from auto_cfd import ...

summary = run_study(load_study("examples/bracket_sweep.yaml"), workers=4)
frame = summary.dataframe()                          # pandas DataFrame

# 选型：满足安全系数的最轻方案
best = frame[frame["safety_factor"] >= 2.0].nsmallest(1, "mass_kg")
print(best[["case", "model.thickness", "mass_kg", "max_von_mises_mpa"]])
```

直接调求解器（跳过 YAML）：

```python
from auto_cfd import StaggeredGrid, solve_cavity, summarise

solution = solve_cavity(StaggeredGrid(64, 64, 1.0, 1.0),
                        density=1.0, viscosity=0.01, lid_velocity=1.0)
print(solution.iterations, solution.converged, summarise(solution).vortex)
```

原始场数据：把 `outputs.field_data` 打开，读工况目录下的 `field.npz`
（FEA：nodes/elements/displacement/stress；CFD：x/y/u/v/pressure/stream_function/residual_history）。

完整示例：`python examples/python_api.py`（批量求解 → 按安全系数选最轻方案 → 出图）。

## 8. 接生产求解器

**Ansys MAPDL（结构）**——同一份 YAML 加 `backend: mapdl`：

```yaml
backend: mapdl
backend_options:
  mode: launch        # launch=本机启动 | connect=连远程实例（ip/port）
  nproc: 4
  version: "252"
```

支持三种建模方式：参数化 `plate`、导入 `cdb` 网格、执行 APDL `macro`。详见 [USAGE.md](USAGE.md) 第 7 节。

**Ansys Fluent（CFD）**——Fluent 需要真实网格文件，所以走独立脚本而非方腔 YAML：

```bash
python fluent/fluent_mixing_elbow.py --dry-run                  # 先看流程
python fluent/fluent_mixing_elbow.py --nproc 4 --iterations 150
python fluent/fluent_mixing_elbow.py --connect 192.168.1.50:63084
```

脚本按文章的 15 步组织：启动/连接 → 读网格 → 求解器设置 → 物理模型 → 材料 → 边界条件 →
监测量 → 初始化 → 迭代 → 云图 → 保存 → 批处理扫描 → 汇总出图。
部署（许可证、版本、远程 gRPC、API 版本差异对照表）见 [CFD_USAGE.md](CFD_USAGE.md)。

## 9. 常见问题速查

| 现象 | 原因与处理 |
| --- | --- |
| `unknown field(s) ['thicknes']` | 字段拼写错误，报错会列出允许的字段名 |
| `hole is smaller than one element` | 网格太粗，`mesh.size` 调到 ≤ 孔径/8 |
| `model has no constraints` | 没有固定边，检查 `boundary` |
| `solution contains non-finite values` | 模型欠约束或被切成不相连的几块 |
| 反力和外载对不上 | 载荷边或约束边选错，先看 `mesh.png` 与云图确认 |
| CFD 残差震荡发散 | 亚松弛过大：`relax_uv` 降到 0.5、`relax_p` 降到 0.2 |
| `not converged after N iterations` | 提高 `solve.max_iterations`（Re=1000 在 64² 约需 2200 步） |
| 加密网格后应力还在涨 | 存在应力奇异（尖角、点约束），看趋势而非峰值 |
| `--workers` 对商用求解器报错 | 并行工况需多份许可证；改用单实例多核（`nproc`） |
| 图里中文变方框 | matplotlib 默认字体不含中文，图内标签一律英文；报告正文中文不受影响 |
| `backend 'mapdl' needs PyMAPDL` | `pip install ansys-mapdl-core` |

## 10. 能力边界与验证状态

**内置 FEA 求解器**：线弹性、静力、二维平面应力（Q4 单元，等价 PLANE182 KEYOPT(3)=3）。
圆孔用单元剔除近似，孔边台阶状，峰值应力仅作筛选。三维、接触、非线性、模态、热 → 走 `mapdl`。

**内置 CFD 求解器**：二维、稳态、不可压缩、层流、方腔几何（交错网格有限体积 + SIMPLE）。
湍流、传热、多相、三维、进出口边界、复杂网格 → 走 Fluent。

**已验证**（109 项测试全部离线运行，`pytest` 约 25 秒）：

| 求解器 | 验证内容 | 实测 |
| --- | --- | --- |
| FEA | 悬臂梁挠度 vs Timoshenko 理论 | 1 mm 网格误差 < 5% |
| FEA | 均匀拉伸 σ=F/A、反力平衡、网格单调收敛、孔边应力集中 | 通过 |
| CFD | 连续性 | 质量不平衡 ~1e-18（机器精度） |
| CFD | Ghia et al. (1982) 方腔基准，64² 网格 | Re=100/400/1000 偏差 0.9% / 2.2% / 4.4% |
| CFD | 网格无关性（Re=100，16²→128²） | u_min 单调收敛，128² 主涡位置与文献值完全一致 |
| CFD | Stokes 极限对称性、迎风 vs 中心差分数值扩散 | 通过 |

**未验证**（开发机是 macOS，Ansys/Fluent 均不支持，且无许可证）：

- MAPDL 后端：命令时序与指标提取用记录式假求解器覆盖，**未在装有 Ansys 的机器上端到端跑通**。
  首次接入请先用 `examples/mapdl_bracket.yaml` 跑单工况，核对反力与最大应力后再批量使用。
- PyFluent 脚本：仅验证语法与 `--dry-run` 流程。PyFluent 的 settings API 名称跨版本有变动，
  脚本每步都带独立错误提示（哪一步挂了会打印步骤名），版本差异对照表见 CFD_USAGE.md 第三部分。
  建议先用 `--velocities 1.2 --iterations 50` 跑通单工况。

任何定量结论前，请先自己做一遍网格无关性验证。

## 11. 项目结构与测试

```
auto_fae/        FEA：config / validation / study / runner / results / report / plotting / cli
  backends/      base（后端接口）· mapdl（PyMAPDL）· builtin（mesh/elements/solver）
auto_cfd/        CFD：config / grid（交错网格）/ simple（SIMPLE 算法）/ postprocess /
                 reference（Ghia 基准）/ plotting / backends / runner / cli
fluent/          PyFluent 全流程脚本
examples/ cases/ FEA / CFD 示例算例
tests/           109 项测试
```

编排层（参数扫描、并行、汇总、报告）在 `auto_fae/runner.py`，CFD 侧通过注入
`case_factory` / `backend_factory` / `case_loader` / `chart_metrics` 四个接缝复用，不重复实现。

```bash
pip install pytest
pytest                                        # 全部
pytest tests/test_cfd_solver.py -q            # 只跑 CFD 物理校验
pytest tests/test_solver.py -k cantilever     # 单个测试
```
