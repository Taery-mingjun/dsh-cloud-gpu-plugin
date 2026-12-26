# -*- coding: utf-8 -*-
"""ModelScope OpenAPI client.

The browser cookie session and OpenAPI access token are separate credentials.
Only the token is used for authenticated OpenAPI calls.
"""
import json
import urllib.error
import urllib.request


DEFAULT_ENDPOINT = "https://modelscope.cn"


class ModelScopeAPIError(RuntimeError):
    pass


class ModelScopeClient:
    def __init__(self, token=None, endpoint=DEFAULT_ENDPOINT, timeout=12):
        self.token = token
        self.endpoint = endpoint.rstrip("/")
        self.timeout = timeout

    def list_studio_hardware(self, sdk_type="gradio", studio=None):
        """读取当前账号可用的 Studio 硬件档位；只读，不创建/启动资源。"""
        if not isinstance(self.token, str) or not self.token.strip():
            return {"status": "UNKNOWN", "error": "ModelScope API Token 未配置",
                    "items": []}
        if sdk_type not in ("gradio", "streamlit", "docker", "static"):
            return {"status": "UNKNOWN", "error": "不支持的 Studio SDK 类型",
                    "items": []}
        query = {"sdk_type": sdk_type}
        if studio:
            if (not isinstance(studio, str) or len(studio) > 160
                    or "/" not in studio or any(ch.isspace() for ch in studio)):
                return {"status": "UNKNOWN", "error": "Studio 标识格式无效",
                        "items": []}
            query["studio"] = studio
        from urllib.parse import urlencode
        url = self.endpoint + "/openapi/v1/studios/hardware?" + urlencode(query)
        request = urllib.request.Request(
            url,
            headers={"Authorization": "Bearer " + self.token.strip(),
                     "Accept": "application/json",
                     "User-Agent": "cloud-gpu-workbench"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict) or payload.get("success") is not True:
                return {"status": "UNKNOWN", "error": "硬件库存接口返回未确认",
                        "items": []}
            data = payload.get("data")
            if isinstance(data, list):
                rows = data
            elif isinstance(data, dict):
                rows = next((data[key] for key in ("hardware", "items", "list")
                             if isinstance(data.get(key), list)), None)
            else:
                rows = None
            if rows is None:
                return {"status": "UNKNOWN", "error": "硬件库存响应结构无法识别",
                        "items": []}
            # 只返回硬件描述字段；不把任意响应对象透传到 UI。
            allowed = {
                "name", "resource_type", "description", "price", "gpu",
                "gpu_type", "gpu_memory", "memory", "cpu", "instance_type",
                "available", "supported_sdk_types", "sdk_types",
            }
            items = []
            for row in rows[:100]:
                if not isinstance(row, dict):
                    continue
                safe = {key: value for key, value in row.items()
                        if key in allowed and isinstance(value, (str, int, float, bool))}
                if safe.get("name"):
                    items.append(safe)
            return {"status": "FRESH", "items": items}
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                return {"status": "STALE", "error": "ModelScope API Token 已失效",
                        "items": []}
            return {"status": "UNKNOWN", "error": "硬件库存接口 HTTP %d" % exc.code,
                    "items": []}
        except (urllib.error.URLError, TimeoutError, OSError):
            return {"status": "UNKNOWN", "error": "硬件库存接口网络不可用",
                    "items": []}
        except (ValueError, UnicodeDecodeError):
            return {"status": "UNKNOWN", "error": "硬件库存接口返回无效 JSON",
                    "items": []}

    def whoami(self):
        if not isinstance(self.token, str) or not self.token.strip():
            return {"status": "UNKNOWN", "error": "ModelScope API Token 未配置"}
        url = self.endpoint + "/openapi/v1/users/me"
        request = urllib.request.Request(
            url,
            headers={
                "Authorization": "Bearer " + self.token.strip(),
                "Accept": "application/json",
                "User-Agent": "cloud-gpu-workbench",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
                if (isinstance(payload, dict)
                        and payload.get("success") is True
                        and isinstance(payload.get("data"), dict)):
                    data = payload["data"]
                    # Never return the token or raw response to the caller.
                    safe_user = {
                        key: data[key] for key in ("username", "name", "user_id", "id")
                        if isinstance(data.get(key), (str, int))
                    }
                    if safe_user:
                        return {"status": "FRESH", "user": safe_user}
                return {"status": "UNKNOWN", "error": "OpenAPI 返回结构无法确认身份"}
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                return {"status": "STALE", "error": "ModelScope API Token 已失效或无效"}
            return {"status": "UNKNOWN", "error": "ModelScope OpenAPI HTTP %d" % exc.code}
        except (urllib.error.URLError, TimeoutError, OSError):
            return {"status": "UNKNOWN", "error": "ModelScope OpenAPI 网络不可用"}
        except (ValueError, UnicodeDecodeError):
            return {"status": "UNKNOWN", "error": "ModelScope OpenAPI 返回无效 JSON"}
