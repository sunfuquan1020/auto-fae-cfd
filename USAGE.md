# auto-fae 使用说明

> 单位制全程 **mm-N-MPa**：长度 mm，力 N，应力/弹性模量 MPa，压力 MPa，位移 mm，
> 密度按工程习惯输入 kg/m³（内部换算，仅用于输出质量）。

---

## 1. 安装与自检

```bash
cd 2026.07-AUTO-FAE
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .
```

```bash
autofae doctor
```

`doctor` 会打印 Python 版本、依赖版本、两个后端是否可用，以及本机检测到的 Ansys 安装。
只用 `builtin` 后端时不需要任何 Ansys 相关组件。

想在别的目录起步：

```bash
autofae init my-cases          # 把示例 YAML 复制过去当模板
```

---

## 2. 命令速查

| 命令 | 作用 |
| --- | --- |
| `autofae run <file>` | 运行单工况或参数扫描（文件里有 `study:` 就是扫描） |
| `autofae report <run_dir>` | 对已完成的结果目录重新生成 `report.html` |
| `autofae doctor` | 环境与后端自检 |
| `autofae init [dir]` | 释放示例 YAML 模板 |

`run` 的选项：

| 选项 | 说明 |
| --- | --- |
| `-o, --outdir DIR` | 结果父目录，默认 `runs`（每次运行生成带时间戳的子目录） |
| `--backend {builtin,mapdl}` | 覆盖 YAML 里的后端 |
| `--workers N` | 并行进程数，**仅 `builtin` 支持**（MAPDL 每个进程要独占一份许可证） |
| `--set PATH=VALUE` | 临时覆盖任意字段，可重复：`--set model.thickness=12 --set loads.0.fy=-5000` |
| `--dry-run` | 只列出展开后的工况清单，不求解 |
| `--no-report` | 不生成 HTML 报告 |
| `-v` | 详细日志 |

退出码：`0` 全部成功；`2` 有工况求解失败（批处理不会中断，失败信息写进报告）；`1` 输入或环境错误。

```bash
autofae run examples/bracket.yaml
autofae run examples/bracket_sweep.yaml --workers 4
autofae run examples/bracket.yaml --set model.thickness=12 --set mesh.size=1.0
autofae run examples/bracket_sweep.yaml --dry-run
```

---

## 3. 工况文件（case YAML）字段参考

```yaml
name: bracket                 # 工况名，决定结果子目录名
backend: builtin              # builtin | mapdl
description: 可选说明

backend_options:              # 仅 mapdl 后端使用，见第 7 节
  mode: launch
  nproc: 4

model:
  type: plate                 # plate=参数化平板 | cdb=导入网格 | macro=APDL 宏（后两者仅 mapdl）
  length: 200.0               # X 向长度（type: plate 必填）
  height: 60.0                # Y 向高度
  thickness: 8.0              # 板厚
  hole:                       # 可选圆孔
    diameter: 24.0
    x: 70.0
    y: 30.0
  # file: ./mesh/part.cdb     # type: cdb / macro 时的文件路径
  # parameters: { THK: 8.0 }  # 注入 MAPDL 的标量参数（*SET），供宏使用

mesh:
  size: 2.0                   # 单元边长；不填时默认 min(length,height)/20

material:
  name: Q235
  youngs_modulus: 210000.0    # MPa
  poissons_ratio: 0.3         # 必须在 (-1, 0.5) 内
  density: 7850.0             # kg/m³，可选 → 输出 mass_kg
  yield_strength: 235.0       # MPa，可选 → 输出 safety_factor

boundary:
  fixed_edge: left            # 单条边；或 fixed_edges: [left, bottom]。约束全部自由度

loads:                        # 至少一条
  - type: force               # 合力，按边界节点从属长度分配到该边
    edge: right               # left | right | top | bottom
    fx: 0.0                   # N
    fy: -2000.0               # N（负号向下）
  - type: pressure            # 法向压力
    edge: top
    value: 0.5                # MPa，正值指向表面内部（压）

solve:
  analysis: static
  apdl:                       # 仅 mapdl：SOLVE 之前插入的原生 APDL 命令
    - "NSUBST,1"

outputs:
  contours: true              # 云图与网格图
  field_data: false           # 额外保存 field.npz（节点坐标/位移/应力，供二次开发）
```

**校验是严格的**：字段拼错、缺必填项、厚度为负、孔跑到板外、泊松比越界、载荷为零，
都会在求解前直接报错并指出字段路径 —— 不会等算完几十个工况才发现输入错了。

---

## 4. 参数扫描（study YAML）

```yaml
study:
  name: bracket_sweep
  mode: grid                  # grid=全因子组合 | zip=按序号一一对应
  parameters:                 # 键是「点号路径」，值是取值列表
    model.thickness: [6.0, 8.0, 10.0, 12.0]
    loads.0.fy: [-1000.0, -2000.0, -3000.0]

base: bracket.yaml            # 基准工况文件（路径相对本文件）
# case: { ... }               # 或者内联写一个完整工况，二选一
```

- 路径可以指到任意字段，包括列表下标：`loads.0.fy`、`model.hole.diameter`、`mesh.size`、`material.yield_strength`。
- `grid` 生成 4 × 3 = 12 个工况；`zip` 要求各列表等长，按位置配对（用于沿一条设计路径走）。
- 工况名自动带上参数值：`bracket__thickness=8_fy=-2000`。
- 每个工况的取值会进 `summary.csv` 的独立列，也会成为扫描曲线的横轴。

常用套路：

| 目的 | 扫描的参数 |
| --- | --- |
| 选板厚 | `model.thickness` |
| 载荷谱 | `loads.0.fy` |
| 孔径影响 | `model.hole.diameter` |
| 网格无关性验证 | `mesh.size`（见 `examples/mesh_convergence.yaml`） |

---

## 5. 结果目录与指标含义

```
runs/<study>_<时间戳>/
├── cases/<工况名>/case.yaml                 # 解析后的完整输入，可直接再次运行
│                  contour_von_mises.png     # 应力云图（变形已放大显示）
│                  contour_displacement.png  # 位移云图
│                  mesh.png                  # 网格
├── charts/<指标>__vs__<参数>.png
├── summary.csv        # 一行一个工况：工况名、状态、扫描参数、全部指标
├── results.json       # 同样的数据 + 产物路径，便于二次开发
├── run.json           # 运行元信息：来源文件、参数表、耗时、Python/平台
└── report.html        # 图文报告（相对路径引用图片，整个目录可打包发送）
```

| 指标 | 含义 | 单位 |
| --- | --- | --- |
| `max_von_mises_mpa` | 最大 von Mises 应力（节点平均） | MPa |
| `max_von_mises_elem_mpa` | 最大单元中心 von Mises 应力（未平滑） | MPa |
| `max_displacement_mm` | 最大合位移 | mm |
| `max_disp_x_mm` / `max_disp_y_mm` | 各方向最大位移（保留符号） | mm |
| `safety_factor` | 屈服强度 / 最大应力（填了 `yield_strength` 才有） | - |
| `mass_kg` | 模型质量（填了 `density` 才有） | kg |
| `compliance_nmm` | 柔度 F·u，可作拓扑/尺寸优化的目标函数 | N·mm |
| `reaction_x_n` / `reaction_y_n` | 约束边总反力 —— **和外载对比是最快的建模自检** | N |
| `n_nodes` / `n_elements` / `solve_time_s` | 规模与耗时 | - |

---

## 6. Python API

```python
from auto_fae import load_study, run_study

summary = run_study(load_study("examples/bracket_sweep.yaml"), outdir="runs", workers=4)
frame = summary.dataframe()                      # pandas DataFrame

light = frame[frame["safety_factor"] >= 2.0].nsmallest(1, "mass_kg")
print(light[["case", "model.thickness", "mass_kg", "max_von_mises_mpa"]])
```

其他常用入口：

```python
from auto_fae import load_case, create_backend, load_run

case = load_case("examples/bracket.yaml")        # 校验后的 CaseSpec
backend = create_backend("builtin")
result = backend.solve(case, workdir="tmp")      # 直接拿 CaseResult
print(result.metrics, result.artifacts)

summary = load_run("runs/bracket_20260804-234351")   # 复用历史结果
```

要拿原始场数据（节点、单元、位移、应力）做二次开发，把 `outputs.field_data` 打开，
读取工况目录里的 `field.npz`；或者直接调 `auto_fae.backends.builtin.solve_static()`。

完整示例见 `examples/python_api.py`（批量求解 → 按安全系数选最轻方案 → 出图）：

```bash
python examples/python_api.py
```

---

## 7. 接入 Ansys MAPDL（生产计算）

### 7.1 前置

```bash
pip install ansys-mapdl-core
```

本机需装 Ansys 2021R1+（Windows / Linux），或有一台跑着 MAPDL gRPC 服务的机器。

### 7.2 本机启动求解器

```yaml
backend: mapdl
backend_options:
  mode: launch
  nproc: 4                    # 并行核数
  version: "252"              # 可选，指定 Ansys 版本（2025R2 → "252"）
  # exec_file: "C:/Program Files/ANSYS Inc/v252/ansys/bin/winx64/ANSYS252.exe"
  run_location: ./mapdl_run   # 求解工作目录
```

### 7.3 连接已有实例 / 远程服务器

```yaml
backend_options:
  mode: connect
  ip: 192.168.1.50
  port: 50052
```

服务器端先起服务（无界面）：

```bash
ansys252 -grpc -port 50052 -smp
```

### 7.4 三种建模方式

| `model.type` | 做法 | 适用 |
| --- | --- | --- |
| `plate` | auto-fae 用 `RECTNG`/`CYL4`/`AMESH` 参数化建模，单元 PLANE182 + KEYOPT(3)=3 | 与 `builtin` 完全同构，可直接对拍 |
| `cdb` | `CDREAD` 导入既有网格，材料按材料号 1 赋予，边界/载荷按模型包围盒的边选取节点 | 已有网格文件 |
| `macro` | `/INPUT` 执行你的 APDL 宏（宏负责建模+网格+边界+载荷），auto-fae 只负责注入参数、SOLVE 和后处理 | 复杂模型、已有成熟宏 |

`macro` 方式下 YAML 的 `boundary` / `loads` 不再生效；参数通过 `model.parameters` 注入为 APDL 标量：

```yaml
model:
  type: macro
  file: ./macros/build_bracket.mac
  parameters: { THK: 8.0, HOLE_D: 24.0 }
```

配合扫描即可：`study.parameters: { model.parameters.THK: [6, 8, 10] }`。

### 7.5 MAPDL 后端注意事项

- **一个 study 只启动一次求解器**，工况之间用 `CLEAR` 复位，省时间也省许可证。
- `--workers > 1` 对 MAPDL 会直接报错拦截（每个进程需要独立实例与许可证）。
  要并行请在多台机器上各起一个服务，用不同的 study 文件分片。
- 云图导出依赖 pyvista/VTK；导不出时只跳过图片，不会让已算好的工况失败。
- 首次接入务必先跑单工况，核对 `reaction_y_n` 与外载是否相等、最大应力是否与 `builtin` 同量级。

---

## 8. 常见问题排查

| 报错 / 现象 | 原因与处理 |
| --- | --- |
| `unknown field(s) ['thicknes']` | 字段拼写错误，按提示改；允许的字段名会一并列出 |
| `hole ... must lie fully inside` | 孔超出板边界，检查 `hole.x/y/diameter` |
| `hole is smaller than one element` | 网格太粗，把 `mesh.size` 调到 ≤ 孔径/8 |
| `mesh size ... gives N elements (limit 400000)` | 网格过密，放大 `mesh.size` |
| `model has no constraints` | 没有固定边，检查 `boundary` |
| `solution contains non-finite values` | 模型欠约束或被孔切成了不相连的几块，检查几何与约束 |
| 反力和外载对不上 | 载荷边或约束边选错，先看 `mesh.png` 与云图确认 |
| 加密网格后应力还在涨 | 存在应力奇异（尖角、点约束），看趋势而非峰值，或改用圆角/分布约束 |
| `backend 'mapdl' needs PyMAPDL` | `pip install ansys-mapdl-core` |
| `could not start an MAPDL session` | 本机无 Ansys 或许可证不可用；改用 `mode: connect` 指向服务器 |
| 图里中文变方框 | matplotlib 默认字体不含中文字形；图上标签请用英文（报告正文的中文不受影响） |

---

## 9. 精度与适用范围

- `builtin` 是**线弹性静力、二维平面应力（含板厚）**求解器，Q4 单元 + 2×2 高斯积分，
  与 ANSYS PLANE182（KEYOPT(3)=3）同族。不支持三维、接触、非线性、模态、热 —— 这些用 `mapdl`。
- Q4 位移单元偏刚，网格越粗位移越小；测试中 200×20×10 悬臂梁在 1 mm 网格下
  与 Timoshenko 理论解相差 < 5%。**任何定量结论前先做网格无关性验证**
  （`examples/mesh_convergence.yaml`）。
- 圆孔是单元剔除近似，孔边是台阶状边界，孔边峰值应力**只作趋势与筛选**，定量以 MAPDL 为准。
- 固定边约束全部自由度，clamped 端附近会有局部应力升高，这是约束理想化的固有效应，不是 bug。
