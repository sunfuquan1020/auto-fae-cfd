"""PyFluent 全流程脚本：混合弯管（mixing elbow）稳态传热/流动 + 批处理扫描。

对应公众号文章里 PyFluent 的 15 个步骤，用一个真实算例串起来：
启动 → 读网格 → 求解器设置 → 物理模型 → 材料 → 边界条件 → 监测量 →
初始化 → 迭代 → 后处理云图 → 批处理多工况 → 汇总数据出图。

运行前请先读 CFD_USAGE.md 的“部署”一节。快速自检（不启动 Fluent）：

    python fluent/fluent_mixing_elbow.py --dry-run

真正计算（本机已装 Ansys Fluent 且许可证可用）：

    python fluent/fluent_mixing_elbow.py --nproc 4 --iterations 150

连接远程/已启动的 Fluent 会话：

    python fluent/fluent_mixing_elbow.py --connect 192.168.1.50:63084

⚠️ 本脚本在 macOS 开发机上无法端到端验证（Fluent 不支持 macOS，且此处无许可证）。
   PyFluent 的 settings API 名称随版本有变动，脚本对每一步做了单独的错误提示：
   若某一步抛 AttributeError/RuntimeError，会打印出该步骤名与建议，按 CFD_USAGE.md
   第 8 节对照你的 PyFluent 版本改这一行即可，其余流程不受影响。
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

# 工况：冷入口固定，热入口速度做批处理扫描（对应文章里的“不同放电倍率”）
HOT_INLET_VELOCITIES = (0.6, 1.2, 2.4)      # m/s
COLD_INLET_VELOCITY = 0.4                    # m/s
COLD_INLET_TEMPERATURE = 293.15              # K
HOT_INLET_TEMPERATURE = 313.15               # K
DEFAULT_ITERATIONS = 150
OUTPUT_DIR = Path("runs/fluent_mixing_elbow")


# ==========================================================================
# 步骤 0：环境检查
# ==========================================================================
def import_pyfluent():
    """步骤 0：确认 PyFluent 可用，并打印版本（排查 API 差异的第一手信息）。"""
    try:
        import ansys.fluent.core as pyfluent
    except ImportError:
        sys.exit(
            "未找到 PyFluent。请先执行：\n"
            "    pip install ansys-fluent-core\n"
            "并确认本机安装了 Ansys Fluent 2022R2+（或准备好可连接的远程会话）。"
        )
    print(f"[0] PyFluent {getattr(pyfluent, '__version__', '?')}")
    return pyfluent


def step(name: str):
    """给每一步加统一的日志与错误提示，方便定位 API 版本差异。"""

    def decorator(function):
        def wrapper(*args, **kwargs):
            print(f"[{name}] ...")
            try:
                return function(*args, **kwargs)
            except Exception as exc:
                raise RuntimeError(
                    f"步骤『{name}』失败：{type(exc).__name__}: {exc}\n"
                    "  多半是 PyFluent 版本间的 settings 路径差异，"
                    "请对照 CFD_USAGE.md 第 8 节调整这一步。"
                ) from exc

        return wrapper

    return decorator


# ==========================================================================
# 步骤 1-2：启动求解器 / 连接已有会话，读入网格
# ==========================================================================
@step("1 启动 Fluent")
def launch_solver(pyfluent, nproc: int, version: str | None, connect: str | None):
    """launch_fluent 拉起本机求解器；connect_to_fluent 接管远程实例。"""
    if connect:
        ip, _, port = connect.partition(":")
        print(f"    连接已有会话 {ip}:{port}")
        return pyfluent.connect_to_fluent(ip=ip, port=int(port))

    kwargs = dict(
        mode="solver",          # 求解器模式（另有 meshing 模式做前处理）
        precision="double",     # 双精度
        processor_count=nproc,  # 并行核数
        ui_mode="no_gui",       # 无界面：服务器/集群/批处理都靠它
        cleanup_on_exit=True,
    )
    if version:
        kwargs["product_version"] = version
    print(f"    launch_fluent({', '.join(f'{k}={v!r}' for k, v in kwargs.items())})")
    return pyfluent.launch_fluent(**kwargs)


@step("2 读入网格")
def read_mesh(pyfluent, solver, mesh: str | None) -> str:
    """用官方示例网格，或 --mesh 指定自己的 .msh/.cas 文件。"""
    if mesh:
        mesh_file = str(Path(mesh).expanduser().resolve())
    else:
        from ansys.fluent.core import examples

        # 首次运行会联网下载（约 1 MB），之后走本地缓存
        mesh_file = examples.download_file("mixing_elbow.msh.h5", "pyfluent/mixing_elbow")
    print(f"    mesh: {mesh_file}")
    solver.settings.file.read_case(file_name=mesh_file)
    solver.settings.mesh.check()
    return mesh_file


# ==========================================================================
# 步骤 3-6：求解器设置、物理模型、材料、边界条件
# ==========================================================================
@step("3 求解器设置")
def configure_solver(solver) -> None:
    """稳态、压力基求解器、SIMPLE 压力-速度耦合。"""
    solver.settings.setup.general.solver.time = "steady"
    solver.settings.setup.general.solver.type = "pressure-based"
    solver.settings.solution.methods.p_v_coupling.flow_scheme = "SIMPLE"


@step("4 物理模型")
def configure_models(solver) -> None:
    """打开能量方程 + k-epsilon 湍流模型（弯管内为湍流混合）。"""
    solver.settings.setup.models.energy.enabled = True
    solver.settings.setup.models.viscous.model = "k-epsilon"
    solver.settings.setup.models.viscous.k_epsilon_model = "realizable"


@step("5 材料")
def configure_materials(solver) -> None:
    """从材料库复制 water-liquid，并赋给流体域。"""
    solver.settings.setup.materials.database.copy_by_name(type="fluid", name="water-liquid")
    fluid_zones = solver.settings.setup.cell_zone_conditions.fluid
    for zone_name in fluid_zones.get_object_names():
        fluid_zones[zone_name].material = "water-liquid"
        print(f"    流体域 {zone_name} -> water-liquid")


@step("6 边界条件")
def configure_boundaries(solver, hot_velocity: float) -> None:
    """两个速度入口（冷/热）+ 一个压力出口。"""
    inlets = solver.settings.setup.boundary_conditions.velocity_inlet
    _set_velocity_inlet(inlets["cold-inlet"], COLD_INLET_VELOCITY, COLD_INLET_TEMPERATURE)
    _set_velocity_inlet(inlets["hot-inlet"], hot_velocity, HOT_INLET_TEMPERATURE)

    outlet = solver.settings.setup.boundary_conditions.pressure_outlet["outlet"]
    outlet.momentum.gauge_pressure = 0.0
    print(f"    cold-inlet {COLD_INLET_VELOCITY} m/s @ {COLD_INLET_TEMPERATURE} K | "
          f"hot-inlet {hot_velocity} m/s @ {HOT_INLET_TEMPERATURE} K")


def _set_velocity_inlet(inlet, velocity: float, temperature: float) -> None:
    """速度入口：速度大小、湍流强度/水力直径、总温。"""
    inlet.momentum.velocity_magnitude = velocity
    inlet.turbulence.turbulent_intensity = 0.05
    inlet.thermal.temperature = temperature


# ==========================================================================
# 步骤 7-9：监测量、初始化、迭代
# ==========================================================================
@step("7 监测量")
def define_reports(solver) -> None:
    """出口质量加权平均温度：既是收敛监测量，也是本算例的输出指标。"""
    reports = solver.settings.solution.report_definitions
    reports.surface["outlet-temp-avg"] = {
        "report_type": "surface-massavg",
        "field": "temperature",
        "surface_names": ["outlet"],
    }


@step("8 初始化")
def initialize(solver) -> None:
    solver.settings.solution.initialization.hybrid_initialize()


@step("9 迭代求解")
def iterate(solver, iterations: int) -> None:
    solver.settings.solution.run_calculation.iterate(iter_count=iterations)


# ==========================================================================
# 步骤 10-11：提取结果、后处理云图
# ==========================================================================
@step("10 提取结果")
def outlet_temperature(solver) -> float:
    """把监测量读成普通 Python 浮点数 —— 之后就是 pandas/matplotlib 的地盘了。"""
    values = solver.settings.solution.report_definitions.compute(
        report_defs=["outlet-temp-avg"]
    )
    return float(list(values[0].values())[0][0])


@step("11 后处理云图")
def save_contours(solver, outdir: Path, tag: str) -> list[Path]:
    """温度/速度云图：设置一次，之后每个工况复用，只换文件名。"""
    outdir.mkdir(parents=True, exist_ok=True)
    graphics = solver.settings.results.graphics
    saved: list[Path] = []

    for name, field in (("temperature", "temperature"), ("velocity", "velocity-magnitude")):
        contour_name = f"contour-{name}"
        graphics.contour[contour_name] = {
            "field": field,
            "surfaces_list": ["symmetry-xyplane"],
            "coloring": {"option": "banded"},
        }
        graphics.contour[contour_name].display()
        graphics.views.restore_view(view_name="front")
        graphics.views.auto_scale()

        path = outdir / f"{tag}_{name}.png"
        graphics.picture.save_picture(file_name=str(path))
        saved.append(path)
        print(f"    saved {path}")
    return saved


@step("12 保存 case/data")
def save_case_data(solver, outdir: Path, tag: str) -> Path:
    outdir.mkdir(parents=True, exist_ok=True)
    path = outdir / f"{tag}.cas.h5"
    solver.settings.file.write_case_data(file_name=str(path))
    return path


# ==========================================================================
# 步骤 13-15：批处理扫描 + 汇总 + 出图
# ==========================================================================
def run_sweep(pyfluent, solver, velocities, iterations: int, outdir: Path) -> list[dict]:
    """一次启动、多个工况：这正是 PyFluent 相对手点最省时间的地方。"""
    rows: list[dict] = []
    for index, velocity in enumerate(velocities, start=1):
        tag = f"hot_{velocity:g}mps".replace(".", "p")
        print(f"\n=== 工况 {index}/{len(velocities)}: hot-inlet = {velocity} m/s ===")

        configure_boundaries(solver, velocity)     # 只改变量，其余设置沿用
        initialize(solver)
        iterate(solver, iterations)

        temperature = outlet_temperature(solver)
        save_contours(solver, outdir, tag)
        save_case_data(solver, outdir, tag)

        rows.append({
            "case": tag,
            "hot_inlet_velocity_mps": velocity,
            "cold_inlet_velocity_mps": COLD_INLET_VELOCITY,
            "outlet_temperature_k": temperature,
            "outlet_temperature_c": temperature - 273.15,
            "iterations": iterations,
        })
        print(f"    出口平均温度 = {temperature:.3f} K ({temperature - 273.15:.2f} °C)")
    return rows


def write_summary(rows: list[dict], outdir: Path) -> Path:
    """汇总成 CSV —— 与 auto-cfd/auto-fae 的 summary.csv 是同一套习惯。"""
    outdir.mkdir(parents=True, exist_ok=True)
    path = outdir / "summary.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"\n汇总表: {path}")
    return path


def plot_summary(rows: list[dict], outdir: Path) -> Path | None:
    """出口温度随热入口速度的变化曲线（matplotlib，不依赖 Fluent）。"""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("未安装 matplotlib，跳过出图")
        return None

    figure, axes = plt.subplots(figsize=(6.4, 4.0))
    axes.plot([row["hot_inlet_velocity_mps"] for row in rows],
              [row["outlet_temperature_k"] for row in rows], marker="o")
    axes.set_xlabel("hot inlet velocity (m/s)")
    axes.set_ylabel("outlet mass-averaged temperature (K)")
    axes.grid(True, alpha=0.3)
    figure.tight_layout()
    path = outdir / "outlet_temperature_vs_velocity.png"
    figure.savefig(path, dpi=130)
    plt.close(figure)
    print(f"曲线图  : {path}")
    return path


# ==========================================================================
# 入口
# ==========================================================================
def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--nproc", type=int, default=4, help="并行核数")
    parser.add_argument("--iterations", type=int, default=DEFAULT_ITERATIONS, help="每工况迭代步数")
    parser.add_argument("--version", help="Fluent 版本，如 '24.2'")
    parser.add_argument("--mesh", help="自定义网格文件（默认下载官方 mixing_elbow 示例网格）")
    parser.add_argument("--connect", metavar="IP:PORT", help="连接已启动的 Fluent 会话")
    parser.add_argument("--outdir", default=str(OUTPUT_DIR), help="结果目录")
    parser.add_argument("--velocities", type=float, nargs="+", default=list(HOT_INLET_VELOCITIES),
                        help="热入口速度扫描列表 (m/s)")
    parser.add_argument("--dry-run", action="store_true", help="只打印计划，不启动 Fluent")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    outdir = Path(args.outdir)

    if args.dry_run:
        print("dry-run：不启动 Fluent，只列出将要执行的流程")
        print(f"  网格      : {args.mesh or 'PyFluent 官方示例 mixing_elbow.msh.h5（联网下载）'}")
        print(f"  并行核数  : {args.nproc}   迭代步数: {args.iterations}")
        print(f"  冷入口    : {COLD_INLET_VELOCITY} m/s @ {COLD_INLET_TEMPERATURE} K")
        print(f"  热入口扫描: {args.velocities} m/s @ {HOT_INLET_TEMPERATURE} K")
        print(f"  结果目录  : {outdir}")
        print("  步骤      : 启动→读网格→求解器→模型→材料→边界→监测→初始化→"
              "迭代→提取→云图→保存→扫描→汇总→出图")
        return 0

    pyfluent = import_pyfluent()
    solver = launch_solver(pyfluent, args.nproc, args.version, args.connect)
    try:
        read_mesh(pyfluent, solver, args.mesh)
        configure_solver(solver)
        configure_models(solver)
        configure_materials(solver)
        define_reports(solver)

        rows = run_sweep(pyfluent, solver, args.velocities, args.iterations, outdir)
        write_summary(rows, outdir)
        plot_summary(rows, outdir)
    finally:
        print("\n关闭 Fluent 会话")
        solver.exit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
