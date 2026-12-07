"""项目算例引擎模板：复制为 config/工作底稿/算例引擎.py（路径由 config/算例模型.json 的「引擎」字段指定）。

运行：python3 lib/scripts/example_engine.py --run
      runner 先校验模型，再把 lib/scripts 放进 sys.path、按路径执行本脚本，
      调用本脚本的 run(E)——E 是 example_engine.Engine 实例，已载入模型、已登记模型「声明值」。
      run 结束后未调 E.finish() 的，runner 会补调；结果写到 config/算例结果.json。

铁律：
  - 实施例里出现的每个数字都在这里登记；正文一律写 {{键}}，不手填。
  - 能算的用 E.derive（登记时即求值；给了 value 就当场复算，超容差直接报错）；
    统计值、外部来源用 E.declare（写明出处）；档位名、日期用 E.text。
  - derive/const 返回按 fmt 四舍五入后的数（半档进位），后续计算接着用它——
    读者拿正文印出来的数按公式复算，得到的就是正文印出来的结果。
  - 键名只用字母数字与 _ : . ~ ° % -；表格自动取数的键按「来源.行值.列键」命名。
  - 本脚本是项目私有的：业务量名、业务公式写在这里，不要写进 lib/。
"""
from example_engine import Engine  # noqa: F401  （类型提示用；runner 传入实例）


def run(E):
    # 1) 模型参数一键登记为常量（载体.参数 + 参数；键即字典键，带单位/符号/说明/格式）
    E.import_params()
    s = E.model["场景输入"]

    # 2) 逐时段：观测常量 → 派生量 → 落档文本
    for t, x, y in zip(s["时段"], s["x"], s["y"]):
        E.const(f"calc.{t}.x", x, unit="单位A", fmt=".1f", src="场景输入.x")
        E.const(f"calc.{t}.y", y, unit="单位A", fmt=".1f", src="场景输入.y")
        E.derive(f"calc.{t}.z", expr="w*x + (1-w)*y",
                 inputs={"w": "w", "x": f"calc.{t}.x", "y": f"calc.{t}.y"},  # 字符串 = 已登记键
                 unit="单位A", fmt=".2f", note="两路估计按权重融合")
        r = E.derive(f"calc.{t}.r", expr="z / cap", inputs={"z": f"calc.{t}.z", "cap": "cap"},
                     fmt=".1%", note="融合结果占额定规模的比例")
        # 左闭右开落档；末项可为 float("inf") 表示开口末档
        E.text(f"calc.{t}.band", E.bin(r, [0, 0.15, 0.25, float("inf")], ["低", "中", "高"]))

    # 3) 汇总：给定值的派生量——登记时即复算，与公式差超过 tol 直接报错
    E.derive("sum.z_mean", expr="(a + b + c) / 3",
             inputs={"a": "calc.T1.z", "b": "calc.T2.z", "c": "calc.T3.z"},
             value=20.57, tol=0.01, unit="单位A", fmt=".2f", note="全时段融合结果均值")
    E.derive("shrink", expr="n / (n + kappa)", inputs={"n": s["n"], "kappa": "kappa"}, fmt=".4f",
             note="样本量对应的收缩权重")
    E.derive("s_next", expr="shrink * z_mean / cap", inputs={"shrink": "shrink", "z_mean": "sum.z_mean", "cap": "cap"},
             fmt=".4f", note="第 d 日末生成、供第 d+1 日使用的状态量")

    # 4) 声明值（模型「声明值」已自动登记；这里演示引擎内登记数值型声明）
    E.declare("eff.err_new", 0.085, fmt=".1%", src="示意统计值/评估期30天", note="改进后误差")

    # 5) 引擎内自检（模型「自检」由 finish 统一跑）
    E.assert_(E.get("calc.T1.r") < E.get("calc.T3.r"), "比值应随时段递增")

    # 6) 表：模型「表格」已声明的表，rows=None 时按「来源.行值.列键」自动取数；
    #    未声明的表按 rows 的键顺序，单元格键按「行值.列键」或唯一等值自动映射
    E.table("表甲 逐时段计算表")
    E.table("表乙 汇总表", rows=[{"项": "均值", "z": E.get("sum.z_mean"), "s": E.get("s_next")}], row_key="项")

    return E.finish()
