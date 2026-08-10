"""Python API 示例：批量求解 → pandas 选型 → matplotlib 出图。

对应文章里“PyFluent 拿到的就是原生数组，后处理、拟合、画图一条龙”的部分：
结果一旦进了 DataFrame，选型、拟合、优化都只是一两行代码。

运行： python examples/python_api.py
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from auto_fae import run_study  # noqa: E402
from auto_fae.study import StudySpec  # noqa: E402

TARGET_SAFETY_FACTOR = 2.0

BASE_CASE = {
    "name": "bracket",
    "backend": "builtin",
    "model": {
        "type": "plate", "length": 200.0, "height": 60.0, "thickness": 8.0,
        "hole": {"diameter": 24.0, "x": 70.0, "y": 30.0},
    },
    "mesh": {"size": 2.5},
    "material": {"youngs_modulus": 210000.0, "poissons_ratio": 0.3,
                 "density": 7850.0, "yield_strength": 235.0},
    "boundary": {"fixed_edge": "left"},
    "loads": [{"type": "force", "edge": "right", "fy": -3000.0}],
    "outputs": {"contours": False},        # 批量筛选阶段不需要云图，快很多
}


def main() -> None:
    study = StudySpec(
        name="thickness_selection",
        base=BASE_CASE,
        parameters={"model.thickness": [5.0, 6.0, 7.0, 8.0, 10.0, 12.0, 14.0]},
        source="python_api.py",
    )

    summary = run_study(study, outdir="runs", make_report=False)
    frame = summary.dataframe()

    # 1) 选型：满足安全系数要求的最轻方案
    feasible = frame[frame["safety_factor"] >= TARGET_SAFETY_FACTOR]
    if feasible.empty:
        print(f"没有厚度满足 SF >= {TARGET_SAFETY_FACTOR}，需要加大截面或换材料")
        return
    best = feasible.loc[feasible["mass_kg"].idxmin()]
    print(
        f"\n满足 SF >= {TARGET_SAFETY_FACTOR} 的最轻方案："
        f"厚度 {best['model.thickness']:.1f} mm，"
        f"质量 {best['mass_kg']:.3f} kg，"
        f"最大应力 {best['max_von_mises_mpa']:.1f} MPa，"
        f"SF = {best['safety_factor']:.2f}"
    )

    # 2) 出图：安全系数-厚度曲线 + 目标线
    figure, axes = plt.subplots(figsize=(6.4, 4.0))
    axes.plot(frame["model.thickness"], frame["safety_factor"], marker="o")
    # 图上一律用英文标签：matplotlib 默认字体不含中文字形，否则会画成方框
    axes.axhline(TARGET_SAFETY_FACTOR, color="crimson", linestyle="--", label="target SF")
    axes.scatter([best["model.thickness"]], [best["safety_factor"]],
                 s=140, facecolors="none", edgecolors="crimson", label="selected")
    axes.set_xlabel("thickness (mm)")
    axes.set_ylabel("safety factor (-)")
    axes.grid(True, alpha=0.3)
    axes.legend()
    figure.tight_layout()

    output = Path(summary.run_dir) / "thickness_selection.png"
    figure.savefig(output, dpi=130)
    print(f"曲线已保存：{output}")


if __name__ == "__main__":
    main()
