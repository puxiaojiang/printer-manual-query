# 参与共建（Contributing）

欢迎任何形式的贡献：提交 Issue 反馈故障、补充维修手册条目、修复 Bug、改进界面或文档。

## 如何参与

1. Fork 本仓库到自己的账号。
2. 从 `main` 拉出特性分支：`feat/你的改动` 或 `fix/问题编号`。
3. 本地跑通测试后再提交（见下方「开发与测试」）。
4. 提交 Pull Request，说明：改了什么、为什么改、如何验证。

### 新人从哪里入手

- 先浏览带 [`good first issue`](https://github.com/puxiaojiang/printer-manual-query/labels/good%20first%20issue) 标签的任务，门槛较低、适合认领。
- 熟悉打印机维修但不熟悉代码：可从「补充维修知识条目」模板入手，补充故障码、耗材命名、驱动入口等通用知识。
- 提 Issue 时按对应模板填写：Bug 反馈、功能建议、知识条目。

## 开发与测试

- 后端：见 [backend/README.md](backend/README.md)，`cd backend && pytest tests -q`。
- 管理后台：见 [admin-web/README.md](admin-web/README.md)，`pnpm install && pnpm build`。
- UniApp 客户端：见 [uniapp/README.md](uniapp/README.md)，`node --test tests`。
- 接口契约回归：`python scripts/verify_contract.py`。

## 提交规范

- 提交信息建议用 `类型: 描述`，例如 `fix: 修正部件名归一化`、`feat: 新增品牌手册检索`。
- 不要提交 `.env`、数据库文件、密钥、`node_modules`、构建产物（已在 `.gitignore` 排除）。
- 涉及故障条目/手册数据时，请确认内容为可公开的通用维修知识，**不要上传厂商受版权保护的原厂手册 PDF**。

## 行为准则

保持尊重、就事论事；欢迎讨论技术方案，不接受人身攻击与广告刷屏。
