<!-- SYNTHETIC 夹具大纲：只有一节一段，供 build_assertions.py / check_outline.py / check_numbers.py 用 -->
<!-- 这份大纲是 assertions.json 的**唯一来源**：build_assertions.py 解析它的结果必须与同目录的
     assertions.json 逐字段相等（test_d3_outline.py 盯着）。改了断言就两边一起改，再 --freeze。 -->

# Experiments            <!-- section: experiments -->

<!-- P: exp.p1 -->
结论句：当前模型在合成评估集上把 MAPE 从基线水平降下来；后接对照口径（同数据、同划分）与边界（只覆盖已观察的 4 天）。 [C_syn]
<!-- A: a1 | claim=C_syn | metric=mape | exp=E_cur | baseline=E_base | keys=syn.mape.delta,syn.mape.current,syn.mape.baseline,syn.mape.pp | relation=comparison | note=SYNTHETIC。① 计划 §4.1 的 a1 只列了 delta/current/baseline，但同节的合法 .tex 片段还用了 syn.mape.pp——本夹具把 pp 补进授权键，否则「合法片段」会被 key_not_authorized 拦。② syn.mape.baseline 的 experiment_id 是 E_base：比较型断言的键，其 experiment_id 应按 「∈ {assertion.experiment_id, assertion.baseline_id}」判，不是逐字等于（见夹具 README）。 -->
