# 记忆接口 v1

[入口与版本](../../README.md) ｜ [完整 JSON Schema](messages.schema.json) ｜ [十条合成样例](examples.json) ｜ [公共类型](./__init__.py) ｜ [契约回归](../../tests/v7/test_v02_contracts.py)

## 入口和信任关系

标准输入接收既有 op 指令。以下 kind 消息供后端模块交换，不能作为工作台新增的用户指令提交。宿主从工作目录、显式共享范围和当前用途构建 Scope。外部输入不得提供或扩展 Scope。所有传输对象必须明确声明字符串版本 "1" 和非空 project_id。跨项目写入需单独授权。

协议版本与代码版本分开。v1 拒绝未知字段。需要破坏兼容性的修改时先提案，再发布新版本，旧消费者迁移完成前保留旧接口。Schema 校验结构，Python 校验补充跨字段约束。两者都不能替代服务实际执行时的权限和数据库版本核对。

|kind|典型调用方|关键规则|
|---|---|---|
|recall|V05、V17|查询文本非空，笔记可选，不接受任意工作区|
|turn|V06、V15|时间带时区，消息编号唯一，父任务与上一轮独立，不能指向自己|
|feedback / retract|V13、V18|正负号限 ±1，置信度在 (0,1]，撤销关联旧事件。旧版 feedback 的整数事件号由适配层映射，undo 保持原模型评审批次语义|
|embedding|V08、V12|每个向量声明编码器、版本、维度和用途，值有限且非全零，不强制某个模型|
|snapshot|V12、V18|输入向量调用 snapshot.check，校验项目、编码器、版本和维度。个人输出维度与基础输入维度要用不同空间标识|
|evidence / candidate|V11、V14、V22|原文字符左闭右开。调用 candidate.check 校验作用域、快照和来源集合，实际原文版本和有效期由存储与时效组件复核|
|reservation|V10、V16|整数微元，reserved 与 uncertain 不带实际金额，settled 需要实际金额且不超过预留。超过时拒绝正常结算，交人工核查|
|evaluation|V26、V27|明确构建、数据集、指标和违规项，报告自身不授权部署|

## 使用示例

```python
from contracts.v1 import decode
msg = decode('{"kind":"recall","version":"1","project_id":"demo","query":"首字延迟"}')
# scope 来自宿主注入。此处不从客户端 JSON 构造。
scope.require(msg)
```

参数无效会产生 ValueError 或其子类。PROJECT_DENIED 和 PRIVACY_DENIED 使用 PermissionError。STALE_SNAPSHOT、INCOMPATIBLE_SPACE、INVALID_EVIDENCE 表示不能组合不同代或不完整的结果。不要直接把含原文的校验异常转发给日志或云端模型。

## 装配约定

V05 门面位于 [memory_v7](../../app/src/vivian_agent/application/memory_v7/__init__.py)，[ports.py](../../app/src/vivian_agent/application/memory_v7/ports.py) 声明 MemoryService、Encoder 与 Port。每个实现只维护自己的工厂和独立测试，不自行更改默认注册。新增能力在自己模块中定义协议端口，提供给接线负责人。运行时按协议检查成员是否存在，具体签名与行为仍需类型检查和入口测试。

```python
from vivian_agent.application.memory_v7 import MEMORY, ENCODER, Registry

def assemble(make_encoder, make_service):
    registry = Registry()
    registry.register(ENCODER, make_encoder)
    registry.register(MEMORY, make_service, requires=(ENCODER,))
    return registry.freeze()
```

工厂接收 Context，含 database、scope 和只读 dependencies。make_service 可从 ctx.dependencies[ENCODER] 读取这一轮的实例。使用 WorkbenchService(root, memory_registry=registry) 或 stdio(root, base, memory_registry=registry) 注入。每次 open 构建一套依赖，避免跨项目共享可变状态。当前内置只注册兼容版 memory.v1，未激活新编码器。注册器只供可信宿主代码使用，不隔离任意插件。

在项目根运行契约测试。变更类型后由 V02 维护者生成 Schema，核对差异并重新运行测试。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 -c "from contracts.v1 import adapter; import json; print(json.dumps(adapter.json_schema(),indent=2))" | Set-Content -LiteralPath contracts/v1/messages.schema.json -Encoding utf8
.\.venv\Scripts\python.exe -I -B -X utf8 -m pytest -c pytest.ini tests/v7/test_v02_contracts.py -q
```
使用 PowerShell 7 写入无 BOM 的 UTF-8。
