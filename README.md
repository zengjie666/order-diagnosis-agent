# Order Diagnosis Agent

订单智能诊断 Agent 是一个使用模拟订单数据的个人演示项目。它通过 Markdown SOP、工具取证和证据复核组织订单问题排查，支持诊断中断与恢复。

## 功能

- FastAPI 聊天页面和订单查询接口
- LangGraph 状态图编排意图识别、SOP 检索、取证和结论生成
- LangChain 模型调用与结构化输出，支持 DeepSeek 和 OpenAI 兼容接口
- MCP 模拟订单、日志、MQ 和调用链工具，真实服务保留适配接口
- Chroma 知识与案例检索，SQLite 保存任务、偏好和案例
- SQLite Checkpointer、任务状态查询、恢复和工具调用记录
- 飞书 Webhook 通知适配，未接入双向事件回调

## 本地运行

建议使用 Python 3.12。安装依赖和首次构建向量索引需要联网。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

在本地 .env 中配置模型。DeepSeek 使用 DEEPSEEK_API_KEY；OpenAI 兼容接口使用 LLM_PROVIDER=openai_compatible、OPENAI_COMPATIBLE_BASE_URL、OPENAI_COMPATIBLE_API_KEY 和 OPENAI_COMPATIBLE_MODEL。飞书通知可选配置 FEISHU_WEBHOOK。请勿提交本地配置。

```bash
python -m app.rag.ingest
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

访问 [聊天页面](http://127.0.0.1:8000/) 或 [API 文档](http://127.0.0.1:8000/docs)。

## 模拟订单

| 订单号 | 场景 |
| --- | --- |
| 202612240001 | 正常订单 |
| 202612240002 | 支付回调异常 |
| 202612240003 | 超时未发货 |
| 202612240004 | 费用不一致 |
| 202612240005 | 页面状态不一致 |

```bash
curl -X POST http://127.0.0.1:8000/api/chat \
  -H 'content-type: application/json' \
  -d '{"session_id":"demo","text":"订单 202612240002 已付款但仍显示未支付，请排查"}'
```

## 诊断恢复

聊天响应包含 task_id。使用 GET /diagnosis/{task_id}/state 查询状态，使用 POST /diagnosis/{task_id}/resume 提交补充信息或恢复失败任务。详见 [持久化与恢复](docs/diagnosis-persistence.md)。

## 目录

| 路径 | 用途 |
| --- | --- |
| app/ | API、工作流、工具、记忆和聊天页面 |
| knowledge/sop/ | Markdown SOP |
| skills/ | 确定性校验能力 |
| tests/ | 自动化测试 |
| docs/ | 设计与恢复文档 |
| mock_repo/ | 模拟代码定位示例 |

## 测试

```bash
python -m unittest discover -s tests -v
```

数据和外部工具均为演示用途。模型调用需要有效的服务配置，真实日志、MQ、APM 和生产部署尚未接入。SQLite 方案面向单机演示。

## 联系作者

使用飞书扫描二维码添加联系人。

<img src="docs/assets/contact-qr.png" alt="飞书联系人二维码" width="260">
