# 重大动物疫病防控系统

防疫员、检疫员和兽医主管共同管理养殖场免疫接种和疫情排查，记录抗体检测结果和扑杀处置，核验免疫密度后按防控方案启动应急响应。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 养殖场登记 | `farm_register` | 场户档案 | 场户编号、场户名称、所在区域 |
| 疫苗管理 | `vaccine_manage` | 疫苗档案 | 疫苗名称、疫苗类型、生产厂家 |
| 免疫记录 | `immunity_record` | 免疫档案 | 关联场户、畜种、疫苗名称 |
| 抗体检测 | `antibody_test` | 检测报告 | 关联场户、样品编号、检测病种 |
| 疫情报告 | `outbreak_report` | 疫情档案 | 报告来源、疑似病种、发生场户 |
| 扑杀处置 | `cull_disposal` | 处置档案 | 关联疫情、扑杀畜种、扑杀数量 |
| 疫区划定 | `epidemic_zone` | 疫区档案 | 关联疫情、疫点范围、疫区范围 |
| 检疫监督 | `quarantine_check` | 检疫档案 | 检疫对象、检疫畜种、检疫数量 |
| 消毒灭源 | `disinfect_work` | 消毒记录 | 消毒对象、消毒范围、消毒药剂 |
| 流行病学调查 | `monitor_survey` | 流调档案 | 调查病种、调查区域、调查户数 |
| 应急物资 | `emergency_supply` | 物资档案 | 物资名称、物资类型、数量 |
| 人员培训 | `personnel_train` | 培训记录 | 培训主题、培训对象、培训讲师 |
| 实验室认证 | `lab_accredit` | 认证档案 | 实验室名称、认证项目、认证机构 |
| 信息报送 | `data_reporting` | 报送档案 | 报送单位、报送内容、报送时间 |
| 跨境联防 | `cross_border` | 联防档案 | 联防区域、参与单位、联防措施 |
| 扑杀补偿 | `compensation_fund` | 补偿档案 | 关联疫情、补偿对象、扑杀数量 |
| 风险评估 | `risk_assessment` | 评估报告 | 评估对象、评估病种、风险因素 |
| 年度总结 | `annual_summary` | 总结报告 | 总结年份、免疫密度、疫情次数 |

## 补偿代办授权核验（专项流程）

补偿席新增代办手续核验链路：**场户登记签发/收回代办凭据 → 办理补偿按授权范围签出经办授权回执 → 补偿档案凭回执受理续办**。

### 新增业务对象（同样走统一资源路由 `/api/{module}`）

| 模块 key | 对象 | 说明 |
| --- | --- | --- |
| `proxy_credential` | 场户代办凭据 | 县级人员从场户登记签发/撤回；绑定`场户编号`+`经办事项` |
| `compensation_auth_receipt` | 补偿经办授权回执 | 补偿经办按凭据范围签出；快照原代办人与办理范围 |
| `compensation_application` | 补偿代办申请 | 代办人提交资料、送审；在途申请可回查、继续、送回受理席 |
| `compensation_acceptance` | 补偿受理记录 | 同一`(场户编号, 补偿事项)`仅一条有效受理，保留原始代办人 |

`farm_register` 行动作新增 `签发代办凭据`、`收回代办凭据`、`负责人交接`（动作参数走
`ActionPayload.values`）；`compensation_fund` 登记时在 `values` 中带 `授权回执编号`
即自动完成核验、唯一受理切换与受理续办，并提供 `核验代办授权`、`受理续办`、`签出授权回执` 动作。

### 语义化接口（同时提供下划线/连字符等多组别名）

- 凭据：`GET/POST /api/proxy-credentials`、`POST /api/proxy-credentials/{ref}/revoke`、
  `POST/GET /api/proxy-credentials/verify`
- 回执：`GET/POST /api/compensation-auth-receipts`、`GET /api/compensation-auth-receipts/{ref}`
- 申请：`GET/POST /api/compensation-applications`、`GET /api/compensation-applications/{ref}`、
  `POST .../{ref}/submit-review`（送审）、`.../{ref}/continue`（继续办理）、`.../{ref}/route`（送回受理席）
- 受理：`GET /api/compensation-acceptances`、`POST /api/compensation-acceptances/{ref}/continue`
- 编排：`POST /api/compensation-workflow/switch`（切换到授权关联的受理记录并唯一化）、
  `POST /api/compensation-workflow/register-compensation`（凭回执登记补偿档案）、
  `POST /api/proxy-workflow/same-name-check`、`GET /api/farms/by-name/{name}`、
  `POST /api/proxy-workflow/seed-scenario`（载入同名两场演练数据）
- 送审暂扣闸门（复现“已点送审还没有回执”的并发时序）：
  `POST /api/proxy-workflow/hold` 布防、`POST /api/proxy-workflow/release` 放行、`GET /api/proxy-workflow/holds`

### 核心规则

1. 凭据与回执一律按**场户编号精确匹配 + 经办事项范围匹配**；场户同名但编号不同即为不同主体，
   跨编号/跨事项使用返回 `ok:false`（`FARM_SCOPE_MISMATCH` / `MATTER_SCOPE_MISMATCH`），不产生立案。
2. 负责人交接后新旧两笔代办申请可先后提交；同一补偿事项只允许一条 `有效受理=True` 的受理记录，
   其余在途申请置为`已并案`并回链唯一受理，记录与原代办人完整保留、可从原申请页回查继续或送回
   正确的`县级补偿受理席`。
3. 回执对`代办人/办理范围`做不可变快照；凭据撤回或换发不影响已签回执与既有受理的查询。
4. 所有业务拒绝沿用统一约定：HTTP 200 + `{ok:false, message, code}`；成功返回 `{ok:true, message, entry}`。

前端新增 `/proxy-workflow` 代办授权核验控制台，并在导航与工作台中暴露四个新模块；
工作台动作支持 `actionForms` 参数表单（见 `frontend/src/data/modules.ts`）。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
