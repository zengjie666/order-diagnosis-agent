# 诊断持久化与恢复

## 存储与启动

安装 `requirements.txt` 中的依赖后，按 README 启动服务。服务首次启动会自动创建以下文件和表。

| 文件 | 用途 |
| --- | --- |
| `.data/checkpoints.sqlite3` | LangGraph 管理的检查点和中间写入 |
| `.data/diagnosis.sqlite3` | 诊断任务状态、执行租约和工具调用记录 |
| `.data/memory.sqlite3` | 原有任务快照、事实及案例记忆 |

可用 `CHECKPOINT_DB`、`DIAGNOSIS_DB` 配置前两个路径。首次接入无需迁移旧记忆库。旧任务快照缺少 Graph 检查点，不能直接恢复。请备份已有数据库后再调整路径。SQLite 方案面向单机演示，暂未实现检查点自动清理和多实例调度。

## 使用

原 `POST /api/chat` 保持可用，响应增加 `thread_id`、`task_status`。当返回 `WAITING_USER` 时，同一会话的下一条补充消息会继续原任务。也可以直接调用恢复接口。

```bash
curl http://127.0.0.1:8000/diagnosis/TASK_ID/state
curl -X POST http://127.0.0.1:8000/diagnosis/TASK_ID/resume \
  -H 'content-type: application/json' \
  -d '{"message":"昨天 15 点支付，页面仍显示待支付"}'
```

状态接口返回任务状态、下一节点、Graph State 和工具调用记录。示意响应如下，省略了时间和完整状态。

```json
{"task_id":"...","thread_id":"...","status":"WAITING_USER","stage":"wait_for_user","next":["wait_for_user"],"state":{},"tool_calls":[]}
```

恢复接口返回 `task_id`、`thread_id`、`task_status`、`answer`、`outcome`、`evidence` 和 `report`。对失败、超时、尚未执行或租约已过期的任务，发送空对象可尝试恢复。

```bash
curl -X POST http://127.0.0.1:8000/diagnosis/TASK_ID/resume \
  -H 'content-type: application/json' -d '{}'
```

任务不存在返回 404；状态不允许恢复或任务正在执行返回 409。恢复会获得新的执行时间预算。服务重启后不会自动重跑任务，先查询状态，再显式恢复。运行中断的任务需等待租约过期。人工接手状态保留证据，不通过此接口自动重启。

## 执行语义

- Checkpoint 按 Graph 步骤保存。中断所在节点恢复时会从节点开头执行，因此等待节点不包含外部副作用。
- 工具调用按任务、工具名和规范化参数记录。成功的只读结果默认在 300 秒内复用，可配置 `TOOL_RESULT_TTL_S`。超过有效期可能重新查询。
- 超时的只读调用可按现有工具重试策略再次调用。状态未知的写调用禁止自动重试。外部系统仍需支持幂等键或结果核对，才能保证写操作不重复。
- 单机任务领取使用 SQLite 原子更新和续租，默认租约 120 秒，可配置 `DIAGNOSIS_LEASE_S`。执行权失效后旧执行者不能再更新调用记录。
- 任务和检查点分库保存，崩溃时可能短暂不一致。恢复时以检查点确定执行位置，并读取工具记录处理重复调用。
- 现有聊天会话仍存于进程内。重启后可通过已返回的任务 ID 显式恢复等待任务。

## 验证

```bash
python -m unittest discover -s tests -v
```

测试使用临时 SQLite 文件、模拟工具和确定性节点，覆盖检查点重开、线程隔离、用户补充、节点失败恢复、工具结果复用、未知写调用及任务领取。真实模型、飞书和外部日志服务需要单独联调。
