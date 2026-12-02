# 婚庆策划执行平台

策划师、新人、供应商三方协作完成婚礼方案的提案设计、预算审核、流程编排和现场执行调度，确保每个环节按时落地。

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
| 婚礼方案 | `proposal` | 方案书 | 婚礼主题、场地类型、宾客规模 |
| 场地面审 | `venue` | 场地记录 | 场地名称、可用档期、容纳人数 |
| 供应商报价 | `vendor_quote` | 报价单 | 供应商名称、服务品类、单价明细 |
| 流程彩排 | `runway` | 彩排记录 | 彩排日期、参与人员、环节时长 |
| 费用管控 | `cost_control` | 支出记录 | 费用项目、预算额度、实际支出 |
| 宾客名册 | `guest_list` | 宾客信息 | 宾客姓名、关系分类、席位安排 |
| 仪式流程 | `ceremony_flow` | 流程环节 | 环节名称、预定时间、负责人选 |
| 餐饮桌次 | `catering` | 宴席方案 | 菜单套餐、桌数安排、忌口清单 |
| 布置工程 | `decoration` | 布置方案 | 设计效果、材料清单、搭建日期 |
| 布置分区资料交换 | `zone_exchange` | 复尺交付单 | 分区、测量项、实测尺寸（数值与量具单位分列）、复尺批次、领料规格、返工重配 |
| 礼服试穿 | `dress_fitting` | 试穿记录 | 礼服款式、尺码修改、试穿日期 |
| 妆发造型 | `makeup` | 造型方案 | 化妆师、发型设计、试妆日期 |
| 摄影录像 | `photo_video` | 拍摄计划 | 摄影师、拍摄清单、取景地点 |
| 演出节目 | `entertainment` | 节目单 | 节目类型、表演时长、演员名单 |
| 婚车调度 | `transport` | 车辆安排 | 车辆型号、司机安排、接送路线 |
| 应急预案 | `emergency` | 应急方案 | 风险场景、备选方案、联系人 |
| 排期统筹 | `rehearsal_schedule` | 时间节点 | 任务名称、开始时间、截止时间 |
| 合同管理 | `contract` | 服务合同 | 签约方、服务内容、合同金额 |
| 善后收尾 | `post_wedding` | 收尾记录 | 归还事项、结算金额、完成日期 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 布置分区资料交换（zone_exchange）

场地面审原本没有给布置班组接收场地复尺表的入口，本模块补上「场地复尺 → 复尺交付单 →
分区领料 → 返工重配」的资料交换链路，领域逻辑集中在
`backend/app/services/zone_exchange.py`，接口在 `backend/app/routers/zone_exchange.py`，
前端为独立页面 `frontend/src/views/ZoneExchangeView.vue`（导航「布置分区资料交换」）。

- **复尺导入**：`POST /api/zone_exchange/measurements/import` 接收 CSV
  （列：分区,测量项,实测尺寸,量具单位,复尺日期[,备注]）。尺寸只放数值、量具单位独立成列，
  同一分区同一测量项禁止厘米与米混用；按分区生成复尺交付单。
- **重传幂等**：同一分区同一次测量（同值或同文件）重传只留上传痕迹并复用原交付单，
  不会创建第二张可领料交付单。
- **复尺更正**：`POST /api/zone_exchange/measurements/correction` 必须带独立更正说明；
  旧可领料交付单置「已更正关闭」，新版本另开交付单。已领料台账保留实际领走规格，
  更正只影响后续领用。
- **领料校验**：`POST /api/zone_exchange/issues` 校验区位、材料类别与尺寸；
  相符才能直领，大板可凭锯改说明现场锯短，小板不能锯短补足。
- **返工/重配**：`POST /api/zone_exchange/reworks` 对已领错的料另开独立单据，
  以现行复尺交付单为合格基准，原领料记录不被改写。
- **批次材料单**：`GET /api/zone_exchange/batches/{批次号}/export` 按复尺批次导出 CSV，
  含要求尺寸、量具单位、实际领用规格与返工重配。

种子数据预置了西区底板 300→284 厘米更正场景：首张 300 厘米底板已领并冻结，
剩余三张可凭新交付单领取（三张 300 厘米板可合法现场锯短，另有三张同等级 284 厘米成品可调领）。
