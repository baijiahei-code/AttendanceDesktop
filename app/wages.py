"""全国最低工资标准（省 → 地级市 → 县区 三级结构）查询。

功能：按「省 → 地级市 → 县区」查询最低工资标准（月 / 非全日制小时），
同档城市共用同一标准，但每个地级市作为独立下拉选项；未收录返回 None。
数据来源：人力资源社会保障部《全国各省、自治区、直辖市最低工资标准情况（截至 2026 年
10 月 1 日）》，并逐条对照各省人民政府 / 人社厅的调整通知（安徽 / 四川 / 重庆 / 黑龙江 /
内蒙古 / 西藏已采用 2026-12-01 起的新标准，比人社部季度表更新）。

数据表位置：
- 省级 / 地级市档位表：app/wage_table.py（PROVINCES / PROVINCE_TIERS，修改方法见其 docstring）
- 县区级差异表：app/county_wages.py（未列出的县区继承所属市档，取地级市市区所在档）
- 省 / 市 / 县区名录：app/divisions.py

API 数据源策略：内置表与 API 两个数据源各自独立，由界面上的按钮决定用哪个——
fetch_local / fetch_holidays_local 纯本地不联网，fetch_wage_api / fetch_holidays_api
只走 API，两者之间不自动互相替代。
"""
from __future__ import annotations

import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.request

from .divisions import DIVISIONS
from .county_wages import COUNTY_WAGES
from .wage_table import PROVINCE_TIERS, PROVINCES

__all__ = [
    "PROVINCES", "PROVINCE_TIERS",
    "get_regions", "get_cities", "get_counties", "get",
    "fetch_local", "fetch_wage_api", "fetch_holidays_local", "fetch_holidays_api",
    "ChatError", "test_connection",
]

# =======================================================================
# 省 → 数据字典 的统一映射（由 app/wage_table.py 的 PROVINCE_TIERS 展开）
# =======================================================================
_REGION_DATA: dict[str, dict[str, tuple[float, float]]] = {
    province: {city: (float(month), float(hour)) for month, hour, cities in tiers for city in cities}
    for province, tiers in PROVINCE_TIERS.items()
}


def get_regions(province: str) -> list[str]:
    """返回某省份下所有地级市名（保序）。"""
    return list(_REGION_DATA.get(province, {}).keys())


def get_cities(province: str) -> list[str]:
    """返回某省下拉可选的地级行政区（与 app/divisions.py 一致，直辖为「北京市」等）。"""
    return list(DIVISIONS.get(province, {}).keys())


def get_counties(province: str, city: str) -> list[str]:
    """返回某省某市下辖的县区；不设县级区划的市（东莞/中山/嘉峪关等）返回空列表。"""
    return list(DIVISIONS.get(province, {}).get(city, []))


def get(province: str, region: str | None = None,
        county: str | None = None) -> tuple[float, float] | None:
    """返回 (月最低工资, 非全日制小时最低工资)。

    * ``region=None`` → 取该省第一个城市（“全省未细分”的场景）；
    * ``region=市``, ``county=None`` → 取该市标准（即市区所在档）；
    * ``region=市``, ``county=县区`` → 取县区档（app/county_wages.py，未列出则继承市档）；
    * 查不到地区 → 返回 ``None``（不静默换成别的城市：
      那会把另一个地方的标准写进账本，还联动加班基数 / 公积金基数，用户看不出来）。
    """
    regions = _REGION_DATA.get(province)
    if not regions:
        return None
    if not region:
        return next(iter(regions.values()))
    city = region.strip()
    base = regions.get(city)
    if base is None:
        return None
    if not county:
        return base
    if county not in DIVISIONS.get(province, {}).get(city, []):
        return None
    return COUNTY_WAGES.get(province, {}).get(city, {}).get(county, base)


# —— Chat API 接入：用 LLM 查询最低工资 ——
# 策略（用户 2026-10-07 定）：内置表与 API 两个数据源各自独立，
# 由界面上的按钮决定用哪个：fetch_local / fetch_holidays_local 纯本地不联网，
# fetch_wage_api / fetch_holidays_api 只走 API，两者之间不自动互相替代。
# 省/市数据在 app/wage_table.py 中定义；县区差异在 app/county_wages.py。
# api_model：OpenAI 兼容服务的模型名（DeepSeek / 通义 / Kimi / 智谱 等），
#   只在「API 设置」里填写，没有内置默认值（用户 2026-10-07：取消默认 api，选哪个用哪个）。


def _chat_model(api_model: str | None) -> str:
    """返回本次请求用的模型名。

    没有默认值：以「API 设置」里填写的为准；没填就直接报错，
    绝不隐式用某个内置模型发请求（用户 2026-10-07 口径）。
    """
    name = (api_model or "").strip()
    if not name:
        raise ChatError("未填写模型名：请在「⚙️ API 设置」里选择服务商或手动填写模型名")
    return name


# ========================= 网络层（三处 API 调用共用） =========================
# 最低工资查询 / 节假日查询 / 测试连接三个功能走的是同一个 OpenAI 兼容
# /chat/completions 端点，请求构造、HTTPS 校验、错误翻译完全一致，故收敛到
# 下面这一层。改超时 / 改错误文案 / 加自定义 Header 都只需改这里。

CHAT_TIMEOUT = 25         # 最低工资等短回答的超时（秒）：推理型模型要先「思考」再输出，
                          # 15 秒偏紧（实测带 reasoning 的模型单次问答 2~10 秒）
HOLIDAY_TIMEOUT = 45      # 节假日要吐 30+ 个日期，慢模型更久
CHAT_PATH = "/chat/completions"
# 有些网关/自建代理不校验 Key，也常见「只填地址不填 Key」→ 仅要求地址
_RETRY_STATUS = (429, 500, 502, 503, 504)   # 限流 / 服务端临时错误 → 退避重试一次
_RETRY_DELAY = 0.8
# 服务端不支持 response_format 时常见的状态码 → 去掉该字段重试
_JSON_MODE_REJECT = (400, 404, 415, 422)
_USER_AGENT = "AttendanceDesktop/1.0 (PySide6; +https://github.com/baijiahei-code/AttendanceDesktop)"


class ChatError(Exception):
    """API 调用失败，message 为可直接展示给用户的中文原因。"""


class _HttpFailure(Exception):
    """HTTP 层失败（带状态码与服务端原始说明），供 _post_chat 决定重试/降级。"""

    def __init__(self, code: int, detail: str = ""):
        super().__init__(f"{code} {detail}")
        self.code = code
        self.detail = detail


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """禁止跟随重定向。

    urllib 默认会跟随 301/302/303/307/308，并把原请求的请求头（含 Authorization）
    原样带到新地址 —— 可能把 Bearer Token 转发给其它域名，甚至降级到 http。
    固定的 /chat/completions 端点出现重定向本身就是异常，直接拒绝最安全。
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ChatError(
            f"服务端返回重定向（HTTP {code}），已拒绝跟随："
            "为避免 API Key 被转发到其它地址，请直接填写最终 API 地址")


def _endpoint(api_url: str | None) -> str | None:
    """拼出 /chat/completions 端点；非 https 或地址为空返回 None。

    安全防线：仅允许 HTTPS + 强制校验证书，防止中间人窃取 Bearer Token。
    当前版本刻意不接 http 本地服务（如 Ollama）。

    容错（用户贴错的常见形态）：
    * 直接粘贴完整端点 ``.../v1/chat/completions`` → 不再重复拼一段（原会变 404）
    * 地址带查询串（``...?key=xxx``，部分网关要求）→ 在 ``?`` 之前插入路径
    """
    url = (api_url or "").strip()
    if not url:
        return None
    query = ""
    for sep in ("?", "#"):
        if sep in url:
            url, rest = url.split(sep, 1)
            query = sep + rest
            break
    url = url.rstrip("/")
    endpoint = url if url.lower().endswith(CHAT_PATH) else url + CHAT_PATH
    endpoint += query
    return endpoint if endpoint.lower().startswith("https://") else None


def _http_reason(code: int, detail: str = "") -> str:
    """HTTP 状态码 → 用户可读原因（三处调用共用同一套文案）。

    ``detail`` 是服务端返回的原始说明（如 model not found / response_format
    不支持），附在后面能大幅提高用户自查效率。
    """
    if code == 400:
        base = "请求被服务端拒绝（400，常见原因：模型名不受支持 / 参数不被接受）"
    elif code == 401:
        base = "API Key 无效（401）"
    elif code == 403:
        base = "API Key 无权访问该模型（403）"
    elif code == 404:
        base = "接口地址或模型名不正确（404），请检查 API 地址与模型名"
    elif code == 429:
        base = "调用频率超限（429），请稍后再试"
    elif code >= 500:
        base = f"服务商服务器错误（{code}）"
    else:
        base = f"HTTP 错误（{code}）"
    detail = " ".join((detail or "").split())[:160]
    return f"{base}｜服务端：{detail}" if detail else base


def _url_reason(err: urllib.error.URLError) -> str:
    """URLError → 用户可读原因（超时 / 证书 / 其它网络故障）。"""
    reason = getattr(err, "reason", err)
    msg = str(reason)
    if isinstance(reason, socket.timeout) or "timed out" in msg.lower():
        return "连接超时，请检查网络或 API 地址"
    if isinstance(reason, ssl.SSLError) or "ssl" in msg.lower() or "certificate" in msg.lower():
        return f"TLS/证书校验失败：{reason}"
    return f"网络请求失败：{reason}"


def _content_text(message: dict) -> str:
    """从 message 里取回复正文（兼容 content 为字符串 / 多段数组 / 老式 text 字段）。"""
    c = message.get("content")
    if isinstance(c, list):      # 部分网关回 [{"type": "text", "text": "..."}]
        c = "".join(str(it.get("text") or it.get("content") or "") if isinstance(it, dict)
                     else str(it) for it in c)
    if not c:
        c = message.get("text") or ""
    return str(c)


def _urlopen(req: urllib.request.Request, timeout: int, context: ssl.SSLContext):
    """发请求的唯一出口（测试可替换）：证书校验 + 禁止重定向。"""
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=context), _NoRedirect())
    return opener.open(req, timeout=timeout)


def _request_json(endpoint: str, api_key: str | None, payload: dict,
                  timeout: int) -> str:
    """POST 一次 /chat/completions，返回首条回复文本。

    HTTP 失败抛 :class:`_HttpFailure`（带状态码与服务端说明），网络失败抛
    :class:`ChatError`（已是可展示文案）。
    """
    headers = {"Content-Type": "application/json",
               "Accept": "application/json",
               "User-Agent": _USER_AGENT}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(
        endpoint, data=json.dumps(payload).encode("utf-8"),
        headers=headers, method="POST")
    ctx = ssl.create_default_context()  # 默认启用 hostname 检查 + 证书链校验
    try:
        with _urlopen(req, timeout, ctx) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except ChatError:
        raise
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001 - 读不出就算了，别掩盖原始错误
            pass
        raise _HttpFailure(e.code, detail) from e
    except urllib.error.URLError as e:
        raise ChatError(_url_reason(e)) from e
    except socket.timeout as e:
        raise ChatError("连接超时，请检查网络或 API 地址") from e
    except Exception as e:  # noqa: BLE001 - 兜底：任何异常都转成可展示原因
        raise ChatError(f"网络请求失败：{e}") from e
    try:
        body = json.loads(raw)
    except ValueError as e:
        raise ChatError(
            "返回内容不是有效 JSON，可能不是 OpenAI 兼容的 /chat/completions 端点") from e
    if not isinstance(body, dict):
        raise ChatError("接口返回结构异常（顶层不是 JSON 对象）")
    choices = body.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        raise ChatError("接口返回 200 但无 choices 字段，可能不是兼容的 chat 接口")
    choice = choices[0]
    message = choice.get("message") or {}
    content = _content_text(message).strip()
    if not content:
        # ⚠ 实测坑（2026-10-07）：推理型模型（如 agnes-2.5-flash / deepseek-reasoner / glm-4.5）
        # 会先把 token 花在 reasoning_content 上 —— 若 max_tokens 给小了（原来测试连接写 8），
        # finish_reason=length、content 为空、text_tokens=0，报「内容为空」会让人误以为 Key/模型名错。
        finish = choice.get("finish_reason") or "?"
        reasoning = message.get("reasoning_content") or message.get("reasoning") or ""
        if reasoning or finish == "length":
            raise ChatError(
                f"模型只产出了思考内容就被截断（finish_reason={finish}）："
                "这是推理型模型的表现，请增大 max_tokens 或换用非推理型模型")
        raise ChatError(f"接口返回内容为空（finish_reason={finish}），请检查模型名是否可用")
    return content


def _post_chat(api_url: str | None, api_key: str | None, messages: list,
               api_model: str | None = None, max_tokens: int | None = None,
               timeout: int = CHAT_TIMEOUT, json_mode: bool = False) -> str:
    """调用 OpenAI 兼容 /chat/completions，返回首条回复文本。

    ``json_mode=True`` 时先带 ``response_format={"type":"json_object"}``（支持的服务
    能显著提升结构稳定性）；服务端回「不支持该字段」则自动去掉重试。
    限流 / 5xx 会退避重试一次（401/403/404 这类配置错误不重试）。

    失败一律抛 :class:`ChatError`（带可展示原因），由调用方转成用户可读提示，
    避免各处重复 try/except 与文案。
    """
    endpoint = _endpoint(api_url)
    if endpoint is None:
        raise ChatError("API 地址无效：必须以 https:// 开头（当前版本不支持 http 本地服务）")
    payload: dict = {
        "model": _chat_model(api_model),
        "temperature": 0,
        "messages": messages,
    }
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens

    use_json_mode = bool(json_mode)
    for attempt in (0, 1):          # 首次 + 一次重试（或降级）
        body = dict(payload)
        if use_json_mode:
            body["response_format"] = {"type": "json_object"}
        try:
            return _request_json(endpoint, api_key, body, timeout)
        except _HttpFailure as e:
            if attempt == 0 and use_json_mode and e.code in _JSON_MODE_REJECT:
                use_json_mode = False       # 服务端不认 response_format → 去掉重试
                continue
            if attempt == 0 and e.code in _RETRY_STATUS:
                time.sleep(_RETRY_DELAY)    # 限流 / 临时故障 → 等一拍重试
                continue
            raise ChatError(_http_reason(e.code, e.detail)) from e
    raise ChatError("请求失败（已重试一次）")   # 逻辑上不可达


def _extract_json(text: str) -> dict:
    """从模型回复里取出 JSON 对象（容错 markdown 围栏 / 前后解释 / 嵌套对象）。

    原来两处调用各写了一个正则：最低工资用 ``\\{[^}]+\\}``（遇嵌套对象直接截断），
    节假日用 ``\\{[\\s\\S]*\\}``（贪婪，会把后面的内容一起吃进来）。这里统一成
    「从第一个 ``{`` 起做括号配对（跳过字符串内的括号）」——两者都覆盖，且能容忍
    模型在 JSON 后多写一句解释。
    """
    s = (text or "").strip()
    if s.startswith("```"):                       # ```json ... ```
        s = re.sub(r"^```[A-Za-z]*\s*", "", s)
        s = re.sub(r"\s*```\s*$", "", s)
    start = s.find("{")
    if start < 0:
        raise ValueError("回复里没有 JSON 对象")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(s)):
        ch = s[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                parsed = json.loads(s[start:i + 1])
                if not isinstance(parsed, dict):
                    raise ValueError("JSON 顶层不是对象")
                return parsed
    raise ValueError("JSON 括号不配对（可能被截断）")


def fetch_local(province: str, region: str | None = None,
                county: str | None = None) -> dict | None:
    """【内置官方表】按省(+市+县区)取值，纯本地、不联网。

    用户 2026-10-07 定的口径：本地表和 API 不再分优先级、不自动回退 ——
    界面上点哪个按钮就用哪个的数据源。表里没有该地区时返回 None，
    由界面提示改用「联网查询」或手动输入。

    返回 {"min_wage": float, "parttime_min": float, "source": "local"}。
    """
    local = get(province, region, county)
    if local is None:
        return None
    return {"min_wage": local[0], "parttime_min": local[1], "source": "local"}


def fetch_wage_api(api_url: str | None, api_key: str | None,
                   year: int, month: int, province: str, region: str,
                   api_model: str | None = None, county: str = "") -> dict:
    """【联网查询】只走 API，不回退内置表（与 :func:`fetch_local` 对称）。

    失败时返回带 ``api_error`` 的 dict（min_wage/parttime_min 为 0），
    由界面直接提示失败原因 —— 不静默换成另一份数据。
    """
    if not api_url:
        return {"min_wage": 0.0, "parttime_min": 0.0, "source": "api",
                "api_error": "未配置 API 地址（请先点「⚙️ API 设置」）"}
    api_result, api_error = _try_chat_api(
        api_url, api_key, year, month, province, region, api_model=api_model,
        county=county)
    if api_result is not None:
        return api_result
    return {"min_wage": 0.0, "parttime_min": 0.0, "source": "api",
            "api_error": api_error or "未知原因"}


# API 返回值的合理性区间：模型幻觉（例如 999999 或 0.5）不能进账本 ——
# 最低工资会联动加班费计算基数与公积金基数，写错会直接算错工资。
MIN_WAGE_RANGE = (500.0, 20000.0)      # 月最低工资（元）
PARTTIME_RANGE = (5.0, 200.0)          # 非全日制小时最低工资（元/时）
# 中国各地「非全日制小时标准 ÷ 月标准」普遍在 0.009~0.011（≈1/100）附近，
# 用宽松的 0.005~0.02 做交叉校验，可挡住「月 2170 / 时 150」这类明显不搭的值。
_HOURLY_TO_MONTHY_RANGE = (0.005, 0.02)


def _try_chat_api(api_url: str, api_key: str,
                  year: int, month: int, province: str, region: str,
                  api_model: str | None = None,
                  county: str = "") -> tuple[dict | None, str | None]:
    """单次 Chat API 调用。prompt 包含用户选择的年份/月份与省/市/县区。

    返回 (数据, 失败原因)：成功 (dict, None)；失败 (None, "用户可读原因")。
    """
    place = f"{province} {region}" + (f" {county}" if county else "")
    prompt = (
        f"请查询中国 {place} {year} 年 {month} 月的最低工资标准。"
        f"返回一个 JSON 对象，只包含两个数值字段：min_wage（月最低工资，单位元）和 parttime_min（非全日制小时最低工资，单位元）。"
        f"如果找不到 {year} 年 {month} 月的官方发布标准，就用该地区在 {year} 年 {month} 月实际有效的最新标准。"
        f"直接返回 JSON，不要任何解释、不要 markdown、不要代码块。"
    )
    try:
        content = _post_chat(api_url, api_key,
                             [{"role": "user", "content": prompt}],
                             api_model=api_model, json_mode=True)
    except ChatError as e:
        return None, str(e)
    try:
        parsed = _extract_json(content)
        mw = float(parsed.get("min_wage") or 0)
        ph = float(parsed.get("parttime_min") or 0)
    except (ValueError, TypeError, AttributeError):
        return None, "模型返回的不是要求的 JSON 格式（可换用更擅长结构化输出的模型，或改用本地表）"
    if mw <= 0 or ph <= 0:
        return None, "模型未返回有效数额（需同时给出 min_wage 与 parttime_min）"
    # —— 合理性校验：宁可退回本地表，也不让可疑数值进账本 ——
    if not (MIN_WAGE_RANGE[0] <= mw <= MIN_WAGE_RANGE[1]):
        return None, (f"模型给出的月最低工资 {mw:g} 元明显不合理"
                      f"（合理区间 {MIN_WAGE_RANGE[0]:g}~{MIN_WAGE_RANGE[1]:g} 元），已忽略")
    if not (PARTTIME_RANGE[0] <= ph <= PARTTIME_RANGE[1]):
        return None, (f"模型给出的非全日制小时工资 {ph:g} 元/时明显不合理"
                      f"（合理区间 {PARTTIME_RANGE[0]:g}~{PARTTIME_RANGE[1]:g} 元），已忽略")
    ratio = ph / mw
    if not (_HOURLY_TO_MONTHY_RANGE[0] <= ratio <= _HOURLY_TO_MONTHY_RANGE[1]):
        return None, (f"模型给出的两个数额不匹配（月 {mw:g} 元 / 小时 {ph:g} 元，"
                      f"正常应为月标准的约 1/100），已忽略")
    return {"min_wage": mw, "parttime_min": ph, "source": "api"}, None


# —— 节假日 API：独立于最低工资 API，复用相同连接信息 ——
# 返回结构：{
#   "statutory": ["MM-DD", ...],   # 法定节假日（加班×3，mark=1）
#   "rest": ["MM-DD", ...],        # 放假调休区间（含法定日与拼假休息日，status=休息）
#   "makeup": ["MM-DD", ...],      # 调休补班日（周末上班，status=上班）
#   "source": "api"|"local"
# }
# 两个数据源各自独立：本地表走 fetch_holidays_local，联网走 fetch_holidays_api，
# 谁都不回退给谁（用户 2026-10-07 口径）。


def fetch_holidays_local(year: int) -> dict | None:
    """【内置官方表】读 holidays.py 的某年安排，纯本地、不联网。

    未收录该年（通常因为国务院尚未公布，惯例是上年 11 月发布）返回 None。
    """
    return _holidays_from_local(year)


def fetch_holidays_api(api_url: str | None, api_key: str | None,
                       year: int, api_model: str | None = None) -> dict:
    """【联网查询】只走 API，不回退内置表（与 :func:`fetch_holidays_local` 对称）。

    失败时返回带 ``api_error`` 的 dict，日期均为空 —— 界面据此提示原因，
    不会把另一份数据偷偷换上。
    """
    if not api_url:
        return {"statutory": [], "rest": [], "makeup": [], "source": "api",
                "api_error": "未配置 API 地址（请先点「⚙️ API 设置」）"}
    r, api_error = _try_holiday_api(api_url, api_key, year, api_model=api_model)
    if r is not None:
        return r
    return {"statutory": [], "rest": [], "makeup": [], "source": "api",
            "api_error": api_error or "未知原因"}


def _holidays_from_local(year: int) -> dict | None:
    """从 holidays.py 本地数据读取节假日安排（结构与 API 返回一致）。"""
    from . import holidays
    sets = holidays.year_sets(year)
    if sets is None:
        return None
    return {
        "statutory": sorted(sets["statutory"]),
        "rest": sorted(sets["rest"]),
        "makeup": sorted(sets["makeup"]),
        "source": "local",
    }


def _clean_mmdd(arr) -> list[str]:
    """把模型返回的日期数组规范成去重排序的 MM-DD 列表（无法识别的项直接丢弃）。"""
    clean: list[str] = []
    if not isinstance(arr, list):
        return clean
    for s in arr:
        parts = str(s).strip().replace("/", "-").split("-")
        if len(parts) == 2:
            mm, dd = parts
        elif len(parts) == 3:  # 兼容 YYYY-MM-DD
            mm, dd = parts[1], parts[2]
        else:
            continue
        try:
            mi, di = int(mm), int(dd)
        except ValueError:
            continue
        if not (1 <= mi <= 12 and 1 <= di <= 31):
            continue
        item = f"{mi:02d}-{di:02d}"
        if item not in clean:
            clean.append(item)
    return sorted(clean)


def _try_holiday_api(api_url: str, api_key: str, year: int,
                     api_model: str | None = None) -> tuple[dict | None, str | None]:
    """调用 Chat API 查询某年中国法定节假日安排。

    返回 (数据, 失败原因)：成功 (dict, None)；失败 (None, "用户可读原因")。
    """
    prompt = (
        f"请查询中国国务院办公厅发布的 {year} 年法定节假日放假安排（含每个节假日的"
        f"法定日、放假调休区间、调休补班日）。"
        "返回一个 JSON 对象，只包含三个数组字段："
        "1) statutory：数组，每项为 MM-DD 格式的法定节假日日期（×3加班的那一天）。"
        "2) rest：数组，每项为 MM-DD 格式的放假调休日（包括法定日和拼假休息日）。"
        "3) makeup：数组，每项为 MM-DD 格式的调休补班日（原本是周末但需要上班的日子）。"
        "严格基于官方发布的安排，不要臆造。直接返回 JSON，不要任何解释、不要 markdown、不要代码块。"
    )
    try:
        content = _post_chat(api_url, api_key,
                             [{"role": "user", "content": prompt}],
                             api_model=api_model, json_mode=True,
                             timeout=HOLIDAY_TIMEOUT)
    except ChatError as e:
        return None, str(e)
    try:
        parsed = _extract_json(content)
    except ValueError:
        return None, "模型返回的节假日数据不是有效 JSON（可换用更擅长结构化输出的模型）"
    result: dict = {k: _clean_mmdd(parsed.get(k))
                    for k in ("statutory", "rest", "makeup")}
    if not any(result.values()):
        return None, (f"模型没有给出任何日期（{year} 年的安排可能尚未公布，"
                      f"或该模型未能给出），请改用本地表")
    result["source"] = "api"
    return result, None


def test_connection(api_url: str | None, api_key: str | None,
                    api_model: str | None = None) -> tuple[bool, str]:
    """向配置的 OpenAI 兼容服务发一条最小消息，验证能否连通。

    返回 (True, "连接成功（xxx ms · 模型 xxx）") 或 (False, 具体原因)。
    供「API 设置」里的「测试连接」使用：能直接看出 Key 无效 / 模型名不对 /
    接口地址错 / 超时等问题。仅支持 https（当前版本不接本地 http 服务）。

    ⚠ 不要设 max_tokens：实测推理型模型（agnes-2.5-flash）会把 8 个 token 全花在
    ``reasoning_content`` 上、正文为空、``finish_reason=length`` → 误报「接口返回内容为空」。

    错误文案与运行时调用完全一致 —— 都来自 _post_chat / ChatError。
    """
    start = time.monotonic()
    try:
        _post_chat(api_url, api_key, [{"role": "user", "content": "请只回复：ok"}],
                   api_model=api_model)
    except ChatError as e:
        return False, str(e)
    ms = int((time.monotonic() - start) * 1000)
    return True, f"连接成功（{ms} ms · 模型 {_chat_model(api_model)}）"
