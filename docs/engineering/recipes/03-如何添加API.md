# 如何添加API

用现有健康检查复现从契约到 HTTP 响应的完整链路。实例通过注入离线服务运行，无需启动桌面。

## 文件与注册顺序

在 contracts/api/v1/openapi.json 的 paths 声明 GET、operationId 及响应 schema，在 presentation/v1.py 路由到应用服务。在 tests/test_contract_http.py 增加成功和缺字段的断言。执行生成器得到 api-v1.js。以下用已登记的 health 验证注册方式。

## 离线验证

```powershell
Set-Location D:\WarehouseProject\VivianAgent
@'
from types import SimpleNamespace
from jsonschema import Draft202012Validator
from vivian_agent.presentation.v1 import SPEC, handle

op = SPEC['paths']['/health']['get']
assert op['operationId'] == 'health'
replies = []
service = SimpleNamespace(health=lambda: {'host':{'ok':False}})
handler = SimpleNamespace(command='GET',path='/api/v1/health',service=service,
                          _json=lambda row,code: replies.append((row,code)))
assert handle(handler)
row, code = replies.pop()
ref = op['responses']['200']['content']['application/json']['schema']
Draft202012Validator(dict(ref,components=SPEC['components'])).validate(row)
assert code==200 and row['data']['status']=='degraded'
print(row['data'])
'@ | .\.venv\Scripts\python.exe -B -X utf8 -
.\scripts\test.ps1 -Suite Contract
```

## 排错与撤销

不要手改生成文件。撤销时先撤掉新调用者、契约项和处理函数，再运行 .\.venv\Scripts\python.exe -B scripts/generate-client.py。 只运行上述示例不会修改工程源码。
