import unittest

import check_draft_scope as scope


class CheckDraftScopeTests(unittest.TestCase):
    def test_single_child_heading_warns_in_both_writing_stages(self):
        text = "## 平台功能\n### 消息中心\n模块总述。\n#### 消息推送\n具体机制与内容。\n"
        for stage in ("text", "visual"):
            with self.subTest(stage=stage):
                hits = [i for i in scope.check_draft(text, stage=stage)
                        if i.code == "single_child_heading"]
                self.assertEqual(len(hits), 1)
                self.assertEqual(hits[0].level, "WARN")
                self.assertIn("消息中心", hits[0].message)
                self.assertIn("消息推送", hits[0].message)

    def test_multiple_real_children_are_not_single_child_nesting(self):
        text = "## 平台功能\n### 消息中心\n#### 接收归并\n正文。\n#### 消息办理\n正文。\n"
        self.assertNotIn("single_child_heading", {i.code for i in scope.check_draft(text)})

    def test_merging_single_child_preserves_content_without_another_heading(self):
        text = "## 平台功能\n### 消息中心\n模块总述。\n具体机制与内容。\n[IMAGE_ASSET: 图.png | 消息办理流程]\n"
        self.assertNotIn("single_child_heading", {i.code for i in scope.check_draft(text)})

    def test_flags_pending_sample_placeholders(self):
        text = "\n".join(
            [
                "## 系统详细功能设计",
                "#### （2）核心能源资产管理",
                "> 〔样板待确认〕确认 3.1 样板颗粒度后按同写法展开。",
            ]
        )

        issues = scope.check_draft(text)

        codes = {i.code for i in issues if i.level == "ERROR"}
        self.assertIn("pending_sample_placeholder", codes)

    def test_non_functional_design_h4_not_treated_as_function_module(self):
        # "系统非功能设计"含"功能设计"子串但语义相反，其 #### 不应被判为待拆子功能的功能模块
        text = "\n".join(
            [
                "## （二）项目实施方案",
                "### 系统非功能设计",
                "非功能设计围绕性能、可靠性与安全展开，落到可核查的措施与量化承诺。",
                "#### 高可用与容灾",
                "应用双机主备、数据库主从热备、故障自动切换，年可用率不低于百分之九十九点五，"
                "关键数据全量与增量备份、断点续传、缺失补传，保障业务连续与数据可追溯。",
                "#### 性能与实时性",
                "平台按适配一百至三百台终端接入规划算力，微电网本地功率平衡维持秒级响应，"
                "需求响应执行监测按十五分钟粒度采集核算，与市场结算周期对齐。",
            ]
        )
        codes = {i.code for i in scope.check_draft(text, stage="text")}
        self.assertNotIn("function_module_not_deepened", codes)
        self.assertNotIn("service_subsection_lacks_h4", codes)

    def test_flags_function_module_without_child_functions(self):
        text = "\n".join(
            [
                "## 系统详细功能设计",
                "#### （2）核心能源资产管理",
                "核心能源资产管理覆盖光伏、储能、配电与负荷。",
                "#### （3）虚拟电厂",
                "虚拟电厂覆盖需求响应与结算。",
            ]
        )

        issues = scope.check_draft(text)

        codes = {i.code for i in issues if i.level == "WARN"}
        self.assertIn("function_module_not_deepened", codes)

    def test_accepts_module_with_child_function_and_table_or_image(self):
        text = "\n".join(
            [
                "### 系统详细功能设计",
                "#### （1）平台基础与资产接入",
                "##### 统一物联接入",
                "统一物联接入负责异构能源设备的多协议统一接入。",
                "[TABLE: 统一物联接入能力与对象]",
                "| 能力 | 对象 |",
                "|---|---|",
                "| 多协议接入 | 光伏/储能/充电 |",
            ]
        )

        issues = scope.check_draft(text)

        errors = [i for i in issues if i.level == "ERROR"]
        self.assertEqual(errors, [])

    def test_flags_heading_level_skip_bare(self):
        # 裸标题 ## 直接跳到 #### （缺 ###）→ 渲染编号会从 1.1 蹦到 1.1.1.1
        text = "\n".join(["## 系统详细功能设计", "#### 运营中心大屏", "##### 总览大屏", "正文。"])
        codes = [i.code for i in scope.check_draft(text)]
        self.assertIn("heading_level_skip", codes)

    def test_continuous_bare_headings_not_flagged_skip(self):
        # ### → #### → ##### 连续，不判跳级
        text = "\n".join(["### 系统功能设计", "#### 运营中心大屏", "##### 总览大屏", "正文。"])
        codes = [i.code for i in scope.check_draft(text)]
        self.assertNotIn("heading_level_skip", codes)

    def test_flags_metaphor_colloquial(self):
        # 比喻/拟人型口语（打架/摆出来）应被去口语化软闸命中
        codes = [i.code for i in scope.check_colloquial("总览一个数、专项另一个数，口径打架。")]
        self.assertIn("colloquial", codes)

    def test_flags_single_dense_paragraph_subfunction(self):
        # 中山二期反模式：单主题子功能挤成 1 个大段（内容不小）→ 第一遍即拦，提示拆多段
        dense = "统一物联接入负责异构能源设备的多协议统一接入。" * 12  # 单大段≥200字
        text = "\n".join(["## 系统详细功能设计", "#### 基础平台", "##### 统一物联接入", dense])
        codes = [i.code for i in scope.check_draft(text)]
        self.assertIn("function_subsection_single_para", codes)

    def test_multi_paragraph_subfunction_not_flagged_single_para(self):
        # 定位段→机制段→异常收束段 三段 → 不判单大段
        p = "统一物联接入负责异构能源设备的多协议统一接入，是平台的数据入口。" * 3
        text = "\n".join(["## 系统详细功能设计", "#### 基础平台", "##### 统一物联接入", p, "", p, "", p])
        codes = [i.code for i in scope.check_draft(text)]
        self.assertNotIn("function_subsection_single_para", codes)

    def test_design_module_does_not_use_later_section_h5_as_child(self):
        text = "\n".join(
            [
                "## 系统详细功能设计",
                "#### （1）平台基础与资产接入",
                "平台基础与资产接入覆盖设备接入。",
                "## 实施方案",
                "##### 施工组织",
                "施工组织用于后续实施章节。",
            ]
        )

        issues = scope.check_draft(text)

        codes = {i.code for i in issues if i.level == "WARN"}
        self.assertIn("function_module_not_deepened", codes)

    def test_h5_depth_warning_stops_at_next_h2(self):
        text = "\n".join(
            [
                "## 系统详细功能设计",
                "#### （1）平台基础与资产接入",
                "##### 监控看板",
                "监控看板展示关键指标。",
                "## 实施方案",
                "后续章节长文本" * 80,
            ]
        )

        issues = scope.check_draft(text)

        codes = {i.code for i in issues if i.level == "WARN"}
        self.assertIn("function_subsection_too_thin", codes)


    def test_flags_long_service_subsection_without_h4_layering(self):
        text = "\n".join(
            [
                "## 项目实施方案",
                "### 项目组织管理",
                "项目组织管理围绕项目领导小组、项目经理、技术负责人、需求梳理、开发实施、测试验收、培训交付等内容展开。"
                * 30,
                "[TABLE: 项目组织职责表]",
                "| 岗位 | 职责 |",
                "|---|---|",
                "| 项目经理 | 统筹推进 |",
            ]
        )

        issues = scope.check_draft(text)

        codes = {i.code for i in issues if i.level == "WARN"}
        self.assertIn("service_subsection_lacks_h4", codes)

    def test_flags_training_plan_without_full_multisection_structure(self):
        text = "\n".join(
            [
                "## 系统运维及售后服务",
                "### 培训计划",
                "本项目培训计划面向管理人员、业务人员和运维人员开展培训，确保相关人员会使用系统。",
                "[TABLE: 培训计划表]",
                "| 对象 | 内容 |",
                "|---|---|",
                "| 管理人员 | 平台概览 |",
            ]
        )

        issues = scope.check_draft(text)

        codes = {i.code for i in issues if i.level == "WARN"}
        self.assertIn("training_plan_not_structured", codes)

    def test_accepts_layered_service_and_training_sections(self):
        text = "\n".join(
            [
                "## 系统运维及售后服务",
                "### 培训计划",
                "本项目培训计划围绕真实使用、独立运维和持续复训组织。",
                "[IMAGE: 流程图。综合能源平台培训实施路径流程图，浅底，从项目启动、核心功能上线、试运行、正式验收到三年质保期依次展开，每阶段对应基础认知培训、岗位专题培训、跟班指导与质保期复训，节点中文标注]",
                "#### 培训总体目标",
                "培训总体目标围绕认知、操作、处置和提升四类能力展开。",
                "[TABLE: 培训分层能力目标表]",
                "| 层次 | 目标 |",
                "|---|---|",
                "| 认知层 | 理解平台 |",
                "#### 培训对象与角色",
                "培训对象按管理、业务、系统管理和运维岗位划分。",
                "[TABLE: 培训对象特征矩阵表]",
                "| 对象 | 侧重 |",
                "|---|---|",
                "| 业务人员 | 业务操作 |",
                "#### 培训内容体系",
                "培训内容按基础认知、业务应用、系统配置和运维应急组织。",
                "[TABLE: 培训内容模块总表]",
                "| 模块 | 内容 |",
                "|---|---|",
                "| 基础认知 | 平台架构 |",
                "#### 培训形式与方法",
                "培训采用集中授课、上机实操、场景演练和线上答疑组合。",
                "#### 培训实施计划",
                "培训实施与上线前、试运行、验收前和质保期同步推进。",
                "#### 培训保障体系",
                "培训保障包括教材、师资、环境和服务。",
                "#### 培训考核与效果跟踪",
                "培训考核采用理论与实操结合，并形成复训闭环。",
            ]
        )

        issues = scope.check_draft(text)

        errors = [i for i in issues if i.level == "ERROR"]
        self.assertEqual(errors, [])



    def test_flags_service_h4_stub_blocks(self):
        intro = "实施总体安排概述与原则说明。" * 70
        text = "\n".join([
            "## 7.4 项目实施方案",
            "### 7.4.1 实施总体安排",
            intro,
            "#### 组织",
            "负责。",
            "#### 进度",
            "控制。",
        ])
        codes = {i.code for i in scope.check_draft(text) if i.level == "WARN"}
        self.assertIn("service_h4_too_thin", codes)

    def test_deep_service_h4_passes(self):
        seg = "组织架构按三级设置，明确职责、流程、控制点与交付物，关键里程碑由领导小组确认并留痕验收。" * 3
        text = "\n".join([
            "## 7.4 项目实施方案",
            "### 7.4.1 实施总体安排",
            "#### 组织架构与职责",
            seg,
            "#### 进度控制与纠偏",
            seg,
        ])
        codes = {i.code for i in scope.check_draft(text) if i.level == "ERROR"}
        self.assertNotIn("service_h4_too_thin", codes)
        self.assertNotIn("service_subsection_lacks_h4", codes)


    def test_flags_thin_and_light_image_prompts(self):
        text = "\n".join([
            "[IMAGE: 实况图。光伏管理界面，浅色企业级UI]",
            "[IMAGE: 流程图。运维闭环图，白底]",
        ])
        issues = scope.check_draft(text)
        warning_codes = {i.code for i in issues if i.level == "WARN"}
        # V3：提示词质量仍检测，但作为 WARN，不阻断。
        self.assertIn("image_prompt_too_thin", warning_codes)
        # 实况图浅色/白底只作 WARN 建议、不再阻断（实况图不作强制、其风格也不硬拦）
        live_not_dark = [i for i in issues if i.code == "image_live_not_dark"]
        self.assertTrue(live_not_dark)
        self.assertEqual(live_not_dark[0].level, "WARN")

    def test_complex_visual_no_longer_requires_live_image(self):
        # 复杂可视功能（运行监控）只配流程图、无实况图，不应再报缺实况图
        text = "\n".join([
            "## 系统功能设计",
            "#### 微电网监控系统",
            "##### 运行监控驾驶舱",
            "该驾驶舱集中呈现微电网并离网状态、母线电压频率与功率平衡曲线，"
            "支持筛选下钻与告警联动，为运维人员提供全局态势感知与快速定位能力。",
            "[IMAGE: 流程图。微电网并离网切换控制流程图，浅底节点加箭头，"
            "串联并网监测、离网触发、切换执行、重要负荷保障，16:9横版] | 切换流程图]",
        ])
        codes = {i.code for i in scope.check_draft(text, stage="visual")}
        self.assertNotIn("complex_visual_lacks_live_image", codes)

    def test_detailed_dark_image_prompt_passes(self):
        text = ("[IMAGE: 实况图。综合能源平台光伏电站管理监控大屏界面。左侧场站树，"
                "顶部装机容量与实时功率KPI指标卡，主区发电曲线与偏差对比，"
                "深色科技数据大屏风格，深蓝近黑底、青蓝辉光、橙黄高亮、全中文标注]")
        codes = {i.code for i in scope.check_draft(text)}
        self.assertNotIn("image_prompt_too_thin", codes)
        self.assertNotIn("image_live_not_dark", codes)

    def test_flags_implementation_phases_without_time(self):
        text = "\n".join([
            "### 实施进度计划",
            "第一阶段为项目启动与需求基线确认，重点完成组织建立。",
            "第二阶段为核心功能开发与部署调试，完成八大功能域。",
            "第三阶段为上线试运行与验收。",
        ])
        codes = {i.code for i in scope.check_draft(text) if i.level == "WARN"}
        self.assertIn("implementation_phase_lacks_time", codes)

    def test_phases_with_time_pass(self):
        text = "\n".join([
            "### 实施进度计划",
            "第一阶段为项目启动与需求基线确认（第 1—15 日，历时 15 天），完成组织建立。",
            "第二阶段为核心功能开发与部署调试（第 46—110 日，历时 65 天），完成功能。",
        ])
        codes = {i.code for i in scope.check_draft(text)}
        self.assertNotIn("implementation_phase_lacks_time", codes)


    def test_warns_image_prompt_missing_spec(self):
        text = "[IMAGE: 流程图。综合能源平台运维监控告警工单闭环流程图，浅底，节点中文标注，从监控到处置到知识库沉淀]"
        codes = {i.code for i in scope.check_draft(text) if i.level == "WARN"}
        self.assertIn("image_prompt_missing_spec", codes)

    def test_non_live_image_white_bg_passes(self):
        text = "[IMAGE: 非实况图。南部县平台总体技术架构图，白底分层架构示意，全中文标注，16:9 横版，画面不出现标题]"
        codes = {i.code for i in scope.check_draft(text)}
        self.assertNotIn("image_live_not_dark", codes)

    def test_new_content_scope_warns_on_excess_modules(self):
        text = "#### A\n#### B\n##### a\n##### b\n##### c\n##### d"
        codes = {(i.code, i.level) for i in scope.check_new_content_scope(text)}
        self.assertIn(("new_content_too_many_h4", "WARN"), codes)  # 2 个 H4 > 1
        self.assertIn(("new_content_too_many_h5", "WARN"), codes)  # 4 个 H5 > 3

    def test_new_content_scope_within_limits_ok(self):
        text = "#### A\n##### a\n##### b\n##### c"  # 1 H4 + 3 H5，达上限不超
        self.assertEqual(scope.check_new_content_scope(text), [])

    def test_new_content_scope_error_level_for_subagent_flow(self):
        issues = scope.check_new_content_scope("#### A\n#### B", level="ERROR")
        self.assertTrue(any(i.code == "new_content_too_many_h4" and i.level == "ERROR" for i in issues))

    def test_image_asset_marker_not_subject_to_prompt_rules(self):
        # 真实素材直插：不套提示词过简/深色等校验，且算作"已满足图"。
        text = "\n".join([
            "## 10.1 技术服务方案",
            "### 10.1.2 平台功能设计",
            "#### 10.1.2.1 资源聚合代理子系统",
            "##### 10.1.2.1.1 数据管理",
            "数据管理负责采集、清洗、存储与质量校验，按企业户号资源设备四级下钻定位异常对象，确保口径统一。" * 3,
            "[IMAGE_ASSET: 素材库/数据管理.png | 数据管理界面图]",
        ])
        codes = {i.code for i in scope.check_draft(text)}
        self.assertNotIn("image_prompt_too_thin", codes)
        self.assertNotIn("function_module_lacks_table_or_image", codes)

    def test_image_asset_flagged_in_text_stage(self):
        text = "[IMAGE_ASSET: 素材库/x.png | 图名]"
        codes = {i.code for i in scope.check_draft(text, stage="text") if i.level == "WARN"}
        self.assertIn("text_stage_has_visual_marker", codes)

    def test_text_stage_allows_tables_but_still_flags_images(self):
        text = "\n".join([
            "## 系统详细功能设计",
            "#### 平台功能设计",
            "##### 全景监控",
            "全景监控面向调度人员展示区域资源运行状态，围绕企业、户号、资源和设备组织数据，展示实时负荷、可调容量、响应状态、异常告警和处置进度。系统按角色限定可见范围，对告警确认、工单派发和结算联动动作留痕，形成从发现问题到闭环处置的业务链路。" * 2,
            "各类监测对象与运行指标如下表所示。",
            "[TABLE: 全景监控对象与运行指标表]",
            "| 对象 | 指标 | 用途 |",
            "|---|---|---|",
            "| 储能 | SOC、SOH、充放电功率 | 判断可调节能力 |",
        ])
        codes = {i.code for i in scope.check_draft(text, stage="text") if i.level == "WARN"}
        self.assertNotIn("text_stage_has_visual_marker", codes)

        image_codes = {i.code for i in scope.check_draft(text + "\n[IMAGE: 实况图。全景监控界面]", stage="text") if i.level == "WARN"}
        self.assertIn("text_stage_has_visual_marker", image_codes)

    def test_design_region_detected_under_nonstandard_chapter_title(self):
        # 泛用性回归：功能设计区不叫"系统详细功能设计"、且模块挂在 ### 之下的 ####，
        # 薄段闸仍须生效（曾因硬编码 H2 标题而整章空跑）。
        text = "\n".join([
            "## 10.1 技术服务方案",
            "### 10.1.2 平台功能设计",
            "#### 10.1.2.1 资源聚合代理子系统",
            "##### 10.1.2.1.1 客户管理",
            "客户管理用于维护用户档案。",
        ])
        codes = {i.code for i in scope.check_draft(text)}
        self.assertIn("function_subsection_too_thin", codes)

    def test_design_module_not_deepened_under_nonstandard_title(self):
        text = "\n".join([
            "### 平台功能设计",
            "#### 售电运营管理子系统",
            "售电运营管理子系统支撑市场化交易，覆盖用户管理与市场交易管理。",
        ])
        codes = {i.code for i in scope.check_draft(text) if i.level == "WARN"}
        self.assertIn("function_module_not_deepened", codes)

    def test_service_gate_covers_baozhang_service_section(self):
        # 泛用性回归：保障服务方案 H2 此前不被 SERVICE_H2_RE 命中而漏闸；
        # 长 H3 块无四级分层应报 service_subsection_lacks_h4。
        intro = "本项目质量保障围绕组织、流程、控制点与交付物展开，全过程留痕。" * 30
        text = "\n".join([
            "## 10.2 保障服务方案",
            "### 10.2.1 质量保障服务方案",
            intro,
            "[TABLE: 质量控制点表]",
            "| 阶段 | 控制点 |",
            "|---|---|",
            "| 开发 | 代码评审 |",
        ])
        codes = {i.code for i in scope.check_draft(text) if i.level == "WARN"}
        self.assertIn("service_subsection_lacks_h4", codes)

    def test_non_design_chapter_h5_not_flagged_as_function(self):
        # 非功能设计区（架构/实施）的 ##### 不应被当作子功能薄段误报。
        text = "\n".join([
            "## 10.1 技术服务方案",
            "### 10.1.1 总体架构设计",
            "##### 部署说明",
            "简述。",
        ])
        codes = {i.code for i in scope.check_draft(text)}
        self.assertNotIn("function_subsection_too_thin", codes)

    def test_warns_h5_that_has_words_but_lacks_operational_detail(self):
        text = "\n".join([
            "## 系统详细功能设计",
            "#### 平台功能设计",
            "##### 产品管理",
            "产品管理是平台的重要基础能力，围绕资源接入、信息维护、统一管理、协同应用和持续优化开展建设，能够提升平台整体管理效率和运行水平。系统通过统一入口形成标准化管理能力，保障各项功能稳定可靠运行，并为后续业务扩展提供基础支撑。"
            "产品管理进一步强化平台的综合支撑能力，形成规范、高效、统一的运行机制，满足日常管理、综合分析、协同处理和持续提升需要，保障平台业务应用顺利开展。",
        ])
        codes = {i.code for i in scope.check_draft(text)}
        self.assertIn("function_subsection_lacks_operational_detail", codes)

    def test_accepts_h5_with_what_how_value_and_table_in_text_stage(self):
        text = "\n".join([
            "## 系统详细功能设计",
            "#### 平台功能设计",
            "##### 产品管理",
            "产品管理用于建立跨厂家、跨型号设备的统一产品模型，是设备接入前的标准化入口。平台围绕储能 PCS、BMS、光伏逆变器、计量表计和充电终端等对象维护产品编码、协议类型、通信方式、测点模板和版本状态，使后续设备挂接时先匹配模型、再接入实例，避免不同厂家测点含义不一致造成采集错位。",
            "在实施过程中，系统以产品编码为主键校验测点模板完整性，新增或变更模型时同步校验遥测、遥信、遥控字段是否覆盖业务所需指标。模型版本升级后不自动覆盖在役设备，而是生成待确认任务，由运维人员核对影响范围后再切换，防止参数调整导致历史曲线断点、告警阈值失效或通信规约解析异常。",
            "产品模型的核心字段与业务用途如下表所示。",
            "[TABLE: 产品模型关键字段与业务用途表]",
            "| 字段 | 业务用途 | 校验规则 |",
            "|---|---|---|",
            "| 产品编码 | 关联设备实例与测点模板 | 全局唯一，不允许重复 |",
            "| 协议类型 | 确定采集解析方式 | 必须匹配接入网关能力 |",
            "| 版本状态 | 控制模型变更影响范围 | 在役设备需人工确认后切换 |",
            "通过上述机制，产品管理不仅完成资料维护，还为接入调试、故障定位、版本追溯和验收核查提供统一口径，最终输出可审计的产品档案、变更记录和设备模型关联关系。",
        ])
        codes = {i.code for i in scope.check_draft(text, stage="text")}
        self.assertNotIn("function_subsection_lacks_operational_detail", codes)
        self.assertNotIn("text_stage_has_visual_marker", codes)

    def test_text_stage_does_not_require_visual_or_table_pass(self):
        deep = "监控看板面向调度人员展示区域资源运行状态，围绕企业、户号、资源和设备组织数据，展示实时负荷、可调容量、响应状态、异常告警和处置进度。系统按角色限定可见范围，对告警确认、工单派发和结算联动动作留痕，形成从发现问题到闭环处置的业务链路。" * 2
        text = "\n".join([
            "## 系统详细功能设计",
            "#### 平台功能设计",
            "##### 监控看板",
            deep,
        ])
        codes = {i.code for i in scope.check_draft(text, stage="text")}
        self.assertNotIn("function_module_lacks_table_or_image", codes)
        self.assertNotIn("complex_visual_lacks_live_image", codes)

    def test_text_stage_training_requires_structure_but_not_tables_or_images(self):
        text = "\n".join([
            "## 系统运维及售后服务",
            "### 培训计划",
            "本项目培训计划围绕真实使用、独立运维和持续复训组织。",
            "#### 培训总体目标",
            "培训总体目标围绕认知、操作、处置和提升四类能力展开。",
            "#### 培训对象与角色",
            "培训对象按管理、业务、系统管理和运维岗位划分。",
            "#### 培训内容体系",
            "培训内容按基础认知、业务应用、系统配置和运维应急组织。",
            "#### 培训形式与方法",
            "培训采用集中授课、上机实操、场景演练和线上答疑组合。",
            "#### 培训实施计划",
            "培训实施与上线前、试运行、验收前和质保期同步推进。",
            "#### 培训保障体系",
            "培训保障包括教材、师资、环境和服务。",
            "#### 培训考核与效果跟踪",
            "培训考核采用理论与实操结合，并形成复训闭环。",
        ])
        codes = {i.code for i in scope.check_draft(text, stage="text") if i.level == "ERROR"}
        self.assertNotIn("training_plan_not_structured", codes)

    def test_flags_adjacent_visuals_without_prose(self):
        # 图紧跟表、之间无正文过渡 -> 连排闸报 adjacent_visuals_no_prose（visual 阶段）
        text = "\n".join([
            "正文一段落，讲清逻辑与价值。",
            "",
            "[IMAGE: 非实况图。白底架构示意图，端边云三层分布，标注各层职责与数据流向箭头清晰完整 | 图1]",
            "",
            "[TABLE: 字段表]",
            "| a | b |",
            "|---|---|",
        ])
        codes = {i.code for i in scope.check_draft(text, stage="visual")}
        self.assertIn("adjacent_visuals_no_prose", codes)

    def test_visuals_with_prose_transition_pass(self):
        # 图与表之间有引出句正文 -> 不报连排
        text = "\n".join([
            "正文一段。",
            "",
            "[IMAGE: 非实况图。白底架构示意图，端边云三层分布，标注各层职责与数据流向箭头清晰完整 | 图1]",
            "",
            "字段清单如下表所示。",
            "",
            "[TABLE: 字段表]",
            "| a |",
        ])
        codes = {i.code for i in scope.check_draft(text, stage="visual")}
        self.assertNotIn("adjacent_visuals_no_prose", codes)


if __name__ == "__main__":
    unittest.main()


class VisualsStackedNoRhythmTests(unittest.TestCase):
    """图片阶段硬闸：单大段+图/表堆叠须报 ERROR；有节奏（段→图→段→表→段）则放行。"""

    _BIG = "该子功能承担核心核算职责，围绕交易单元逐时段完成电量匹配与费用归集，" * 12  # >300 汉字

    def _base(self, body_lines):
        return "\n".join(
            ["## 系统详细功能设计", "#### （1）市场结算", "##### 日出清核算", *body_lines]
        )

    def test_monolith_with_table_and_image_errors(self):
        text = self._base([
            self._BIG,
            "",
            "关键字段如下表所示。",
            "[TABLE: 关键字段]",
            "| 字段 | 口径 |",
            "|---|---|",
            "| 电量 | 96点 |",
            "",
            "核算流程如下图所示。",
            "[IMAGE: 流程图。某平台的日出清核算流程图，浅底节点加箭头，含电量匹配与费用归集与挂起支线，全中文标注 | 日出清核算流程图]",
        ])
        issues = scope.check_draft(text)
        self.assertTrue(any(i.code == "visuals_stacked_no_rhythm" and i.level == "WARN" for i in issues))

    def test_rhythm_paragraph_image_paragraph_table_passes(self):
        half = "该子功能承担核心核算职责，围绕交易单元逐时段完成电量匹配与费用归集与留痕。" * 4
        text = self._base([
            half,
            "",
            "核算流程如下图所示。",
            "[IMAGE: 流程图。某平台的日出清核算流程图，浅底节点加箭头，含电量匹配与费用归集与挂起支线，全中文标注 | 日出清核算流程图]",
            "",
            half,
            "",
            "关键字段如下表所示。",
            "[TABLE: 关键字段]",
            "| 字段 | 口径 |",
            "|---|---|",
            "| 电量 | 96点 |",
            "",
            "异常时段进入挂起状态并推送待办，全过程留痕可追溯，形成完整核算闭环与审计依据，支撑月度出清引用。",
        ])
        issues = scope.check_draft(text)
        self.assertFalse(any(i.code == "visuals_stacked_no_rhythm" for i in issues))

    def test_rhythm_lead_strip_handles_full_sentence_period(self):
        text = self._base([
            self._BIG + "关键字段如下表所示。",
            "[TABLE: 关键字段]", "| 字段 | 口径 |", "|---|---|", "| 电量 | 96点 |",
            "[IMAGE: 流程图。日出清核算流程，浅底节点加箭头，全中文标注]",
        ])
        issues = scope.check_draft(text)
        self.assertTrue(any(i.code == "visuals_stacked_no_rhythm" and i.level == "WARN" for i in issues))

    def test_rhythm_lead_strip_handles_ascii_and_fullwidth_colons(self):
        for ending in ("如下表所示:", "如下表所示："):
            text = self._base([
                self._BIG + "关键字段" + ending,
                "[TABLE: 关键字段]", "| 字段 | 口径 |", "|---|---|", "| 电量 | 96点 |",
                "[IMAGE: 流程图。日出清核算流程，浅底节点加箭头，全中文标注]",
            ])
            issues = scope.check_draft(text)
            self.assertTrue(any(i.code == "visuals_stacked_no_rhythm" and i.level == "WARN" for i in issues), ending)

    def test_rhythm_standalone_lead_is_not_counted_as_substantive_paragraph(self):
        text = self._base([
            self._BIG,
            "关键字段如下表所示。",
            "[TABLE: 关键字段]", "| 字段 | 口径 |", "|---|---|", "| 电量 | 96点 |",
            "[IMAGE: 流程图。日出清核算流程，浅底节点加箭头，全中文标注]",
        ])
        issues = scope.check_draft(text)
        self.assertTrue(any(i.code == "visuals_stacked_no_rhythm" and i.level == "WARN" for i in issues))

    def test_colloquial_rhetoric_flags_parallel_question_quote(self):
        # 引号内排比问句/反问式口语（包1教训）：一个引号里≥2个"是否/为何/如何"顺口反问
        text = ('三个维度回答“方向是否正确、过程是否受控、投入是否有效”，'
                '四个环节回答“项目为何立项、如何建设、经营效果如何、形成何种持续影响”。')
        codes = {i.code for i in scope.check_colloquial(text)}
        self.assertIn("colloquial_rhetoric", codes)

    def test_colloquial_rhetoric_ignores_single_question_and_formal_he(self):
        # 单个疑问词的合法研究问句、正式的"何种/何处"不误判（认可稿口径）
        text = ('评价追溯“一条政策如何最终影响某项业务”，'
                '并说明“以何种研究方法、交付何种成果、在何处可查证”。')
        codes = {i.code for i in scope.check_colloquial(text)}
        self.assertNotIn("colloquial_rhetoric", codes)

    def test_repeated_para_opening_exempts_formula_definitions(self):
        # 公式变量定义句"式中…为…（单位）"是学术规范约定，多公式必然多段"式中"起笔，不判雷同
        para = ("式中该符号为节点与相邻节点之间的支路参数，另一符号为对应的电导分量，"
                "第三个符号为对应的电纳分量，单位均按国家标准取值并在全文保持一致口径{}。")
        text = "\n\n".join(para.format(i) for i in range(6))
        codes = {i.code for i in scope.check_mechanical_signals(text)}
        self.assertNotIn("repeated_para_opening", codes)

    def test_repeated_para_opening_still_flags_generic_prefix(self):
        # 控制组：非公式的真雷同前缀仍要判（避免豁免开太宽）
        para = ("本模块在数据接入与治理环节完成多源异构数据的统一汇聚与质量校验，"
                "并按既定口径形成可直接支撑后续计算的高质量数据资产以供调用{}。")
        text = "\n\n".join(para.format(i) for i in range(6))
        codes = {i.code for i in scope.check_mechanical_signals(text)}
        self.assertIn("repeated_para_opening", codes)

    def test_repeated_para_opening_flags_qizhong_without_definition(self):
        # Codex审计P2：普通"其中一个问题…"（无 为/表示/单位 定义结构）不该被公式豁免，仍判雷同
        para = ("其中一个需要重点解决的问题是多源数据口径不一致的治理，"
                "我方通过统一编码与完整性校验规则库从源头保障数据质量与一致性口径{}。")
        text = "\n\n".join(para.format(i) for i in range(6))
        codes = {i.code for i in scope.check_mechanical_signals(text)}
        self.assertIn("repeated_para_opening", codes)

    def test_adjacent_visuals_flags_when_only_list_between(self):
        # Codex审计P2：两个图表之间只有有序/无序列表项时，不算正文过渡，应判连排
        text = ("## 详细方案\n\n### 某功能\n\n引出正文一段用于承上，达到足够长度以构成正常叙述过渡说明。\n\n"
                "[IMAGE: 示意图。某机制示意图，白底浅色专业，要素充实 | 图A]\n\n"
                "1. 参数项一\n2. 参数项二\n\n"
                "[TABLE: 某参数表]\n\n| 项 | 值 |\n|---|---|\n| a | 1 |\n")
        codes = {i.code for i in scope.check_draft(text)}
        self.assertIn("adjacent_visuals_no_prose", codes)


class CostBoundaryTests(unittest.TestCase):
    """成本边界闸：招标未要求的加人/公式/100%指标拦下，招标原文有出处的放行。"""

    def test_staffing_and_formula_blocked_without_tender_basis(self):
        text = "关键岗位设AB角互备。\n[FORMULA: a=b]\n回归通过率100%。\n"
        codes = {i.code: i.level for i in scope.check_overcommit(text, corpus="")}
        self.assertEqual(codes["overcommit_staffing"], "ERROR")
        self.assertEqual(codes["overcommit_formula"], "ERROR")
        self.assertEqual(codes["overcommit_percent"], "WARN")

    def test_tender_wording_and_allowed_formula_pass(self):
        text = "功能需求覆盖率100%。\n[FORMULA: a=b]\n"
        issues = scope.check_overcommit(text, corpus="覆盖率达到100%", allow_formula=True)
        self.assertEqual(issues, [])

    def test_commitment_report_lists_untraceable_numbers_only(self):
        rows = scope.commitment_report("## 运维\n一般问题响应不超过2小时，驻场5人。\n", corpus="不超过2小时")
        self.assertEqual([r["token"] for r in rows], ["5人"])
        self.assertEqual(rows[0]["kind"], "人员")
