"""按 OpenAPI 中的参数定义解析并校验工作台操作。"""
from urllib.parse import parse_qs

from jsonschema import Draft202012Validator

from vivian_agent.application.resources import ResourceFailure
from vivian_agent.bootstrap.resources import resources


def request_parameters(op, key, query):
    """拒绝重复、未知或缺失的查询参数。路径参数与请求体不合并。"""
    values = parse_qs(query, keep_blank_values=True)
    params = {p["name"]: p for p in op["parameters"] if p["in"] == "query"}
    if values.keys() - params.keys() or any(len(items) != 1 for items in values.values()):
        raise ValueError("INVALID_ARGUMENT")
    for item in op["parameters"]:
        if item["in"] == "path":
            value = key
        elif item["name"] in values:
            value = values[item["name"]][0]
        elif item["required"]:
            raise ValueError("INVALID_ARGUMENT")
        else:
            continue
        if not Draft202012Validator(item["schema"]).is_valid(value):
            raise ValueError("INVALID_ARGUMENT")
    return {k: v[0] for k, v in values.items()}


def execute(handler, op, key, query, read_body):
    """只允许已经注册的操作，不将客户端提交的字段当作服务方法名。"""
    data = request_parameters(op, key, query)
    if "requestBody" in op:
        ref = op["requestBody"]["content"]["application/json"]["schema"]["$ref"]
        data = read_body(handler, ref.rsplit("/", 1)[1])
    elif handler.headers.get("Content-Length", "0") != "0":
        raise ValueError("INVALID_ARGUMENT")
    if op["operationId"] == "runFlow" and data["runner"] != "stub" and data.get("confirm") is not True:
        raise ResourceFailure("APPROVAL_REQUIRED", "请先确认执行链路", {"needs_confirm": True})
    return resources(handler.service).execute(op["operationId"], key, data)
