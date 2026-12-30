"""주소, 접속자 수, 시간만으로 시나리오를 만든다: JMeter(.jmx)와 k6(.js)."""

import json
from pathlib import Path
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree as ET

CONNECT_TIMEOUT_MS = 10_000
RESPONSE_TIMEOUT_MS = 30_000
MAX_RAMP_SEC = 10
URL_SAFE = "/%:=&?~#+!$,;'@()*[]"  # 이미 바꾼 %XX와 주소에 쓰는 기호는 그대로 둔다


def split_url(url: str) -> tuple[str, str, int, str]:
    """(방식, 호스트, 포트, 경로와 질의). 쓸 수 없는 주소면 한국어 이유로 ValueError."""
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        raise ValueError("주소에 공백을 넣을 수 없습니다.")
    try:
        parts = urlsplit(url)
        port = parts.port
        host = (parts.hostname or "").encode("idna").decode("ascii") if ":" not in (parts.hostname or "") \
            else f"[{parts.hostname}]"
    except ValueError:  # UnicodeError도 여기에 든다
        raise ValueError("주소가 올바르지 않습니다.") from None
    if parts.scheme not in ("http", "https") or not host:
        raise ValueError("주소는 http:// 또는 https://로 시작해야 합니다.")
    if "@" in parts.netloc:
        raise ValueError("주소에 아이디나 비밀번호를 넣을 수 없습니다.")
    if "${" in url:
        raise ValueError("주소에 ${ 를 넣을 수 없습니다.")  # JMeter가 함수로 읽는다
    path = quote(parts.path or "/", safe=URL_SAFE)
    if parts.query:
        path += "?" + quote(parts.query, safe=URL_SAFE)
    return parts.scheme, host, port or (443 if parts.scheme == "https" else 80), path


def ramp_seconds(duration_sec: int) -> int:
    return min(MAX_RAMP_SEC, duration_sec // 5)


def _prop(parent, kind: str, name: str, value) -> None:
    text = str(value).lower() if isinstance(value, bool) else str(value)
    ET.SubElement(parent, f"{kind}Prop", name=name).text = text


def _element(tree, tag: str, gui: str, name: str):
    """JMeter는 요소 바로 뒤의 hashTree에 자식을 둔다."""
    item = ET.SubElement(tree, tag, guiclass=gui, testclass=tag, testname=name, enabled="true")
    return item, ET.SubElement(tree, "hashTree")


BODY_ENV = "PERFMANAGER_BODY"  # k6 본문은 환경 변수로 넘긴다. 시나리오 파일에는 쓰지 않는다
CONTENT_TYPES = {"json": "application/json", "form": "application/x-www-form-urlencoded"}


def write_plan(path: Path, url: str, users: int, duration_sec: int, think_sec: float,
               method: str = "GET", body_kind: str | None = None, body: str | None = None) -> None:
    scheme, host, port, target = split_url(url)
    root = ET.Element("jmeterTestPlan", version="1.2", properties="5.0", jmeter="5.6.3")
    top = ET.SubElement(root, "hashTree")
    _, plan = _element(top, "TestPlan", "TestPlanGui", "perfmanager")

    group, inside = _element(plan, "ThreadGroup", "ThreadGroupGui", "접속자")
    _prop(group, "string", "ThreadGroup.on_sample_error", "continue")
    loop = ET.SubElement(group, "elementProp", name="ThreadGroup.main_controller", elementType="LoopController",
                         guiclass="LoopControlPanel", testclass="LoopController", enabled="true")
    _prop(loop, "bool", "LoopController.continue_forever", False)
    _prop(loop, "int", "LoopController.loops", -1)  # 시간이 다 될 때까지 되풀이한다
    _prop(group, "string", "ThreadGroup.num_threads", users)
    _prop(group, "string", "ThreadGroup.ramp_time", ramp_seconds(duration_sec))
    _prop(group, "bool", "ThreadGroup.scheduler", True)
    _prop(group, "string", "ThreadGroup.duration", duration_sec)
    _prop(group, "string", "ThreadGroup.delay", 0)
    _prop(group, "bool", "ThreadGroup.same_user_on_next_iteration", True)

    cookies, _ = _element(inside, "CookieManager", "CookiePanel", "쿠키")
    ET.SubElement(cookies, "collectionProp", name="CookieManager.cookies")
    _prop(cookies, "bool", "CookieManager.clearEachIteration", False)
    _prop(cookies, "bool", "CookieManager.controlledByThreadGroup", False)

    # 결과의 요청 이름에는 질의를 넣지 않는다
    sampler, sampler_tree = _element(inside, "HTTPSamplerProxy", "HttpTestSampleGui", method + " " + target.split("?")[0])
    arguments = ET.SubElement(sampler, "elementProp", name="HTTPsampler.Arguments", elementType="Arguments",
                              guiclass="HTTPArgumentsPanel", testclass="Arguments", enabled="true")
    collection = ET.SubElement(arguments, "collectionProp", name="Arguments.arguments")
    if body is not None:
        # 본문은 한 값으로 그대로 보낸다(인코딩하지 않는다). XML 특수 문자는 ElementTree가 이스케이프한다
        arg = ET.SubElement(collection, "elementProp", name="", elementType="HTTPArgument")
        ET.SubElement(arg, "boolProp", name="HTTPArgument.always_encode").text = "false"
        ET.SubElement(arg, "stringProp", name="Argument.value").text = body
        ET.SubElement(arg, "stringProp", name="Argument.metadata").text = "="
    _prop(sampler, "string", "HTTPSampler.domain", host)
    _prop(sampler, "string", "HTTPSampler.port", port)
    _prop(sampler, "string", "HTTPSampler.protocol", scheme)
    _prop(sampler, "string", "HTTPSampler.path", target)
    _prop(sampler, "string", "HTTPSampler.method", method)
    _prop(sampler, "bool", "HTTPSampler.postBodyRaw", body is not None)
    if body_kind is not None:
        header, _ = _element(sampler_tree, "HeaderManager", "HeaderPanel", "헤더")
        headers = ET.SubElement(header, "collectionProp", name="HeaderManager.headers")
        item = ET.SubElement(headers, "elementProp", name="", elementType="Header")
        ET.SubElement(item, "stringProp", name="Header.name").text = "Content-Type"
        ET.SubElement(item, "stringProp", name="Header.value").text = CONTENT_TYPES[body_kind]
    _prop(sampler, "bool", "HTTPSampler.follow_redirects", True)
    _prop(sampler, "bool", "HTTPSampler.use_keepalive", True)
    _prop(sampler, "string", "HTTPSampler.connect_timeout", CONNECT_TIMEOUT_MS)
    _prop(sampler, "string", "HTTPSampler.response_timeout", RESPONSE_TIMEOUT_MS)

    if think_sec > 0:
        # 요청 앞이 아니라 뒤에서 쉰다. 앞에 두면 첫 요청이 늦고 마지막 쉼이 낭비된다
        pause, _ = _element(inside, "TestAction", "TestActionGui", "쉬는 시간")
        _prop(pause, "int", "ActionProcessor.action", 1)
        _prop(pause, "int", "ActionProcessor.target", 0)
        _prop(pause, "string", "ActionProcessor.duration", round(think_sec * 1000))
    ET.ElementTree(root).write(path, encoding="UTF-8", xml_declaration=True)


def write_k6_plan(path: Path, url: str, users: int, duration_sec: int, think_sec: float,
                  method: str = "GET", body_kind: str | None = None, body: str | None = None) -> None:
    """JMeter(write_plan)와 같은 조건의 k6 시나리오(scenario.js)를 쓴다.
    값은 모두 json.dumps로 넣는다: 따옴표, 역슬래시, 줄바꿈이 있어도 코드가 바뀌지 않는다."""
    scheme, host, port, target = split_url(url)
    default_port = 443 if scheme == "https" else 80
    # 기본 포트는 주소에 붙이지 않는다. 붙이면 Host 헤더가 example.com:443이 되어 사이트에 따라 다르게 응답한다
    authority = host if port == default_port else f"{host}:{port}"
    full = f"{scheme}://{authority}{target}"
    name = method + " " + target.split("?")[0]
    # body는 파일에 쓰지 않는다. 실행할 때 환경 변수로 넘긴다(LoadJob이 준비한다)
    timeout = f"'{RESPONSE_TIMEOUT_MS // 1000}s'"
    name_tag = f"{{ name: {_json(name)} }}"
    if method == "GET":
        call = f"http.get({_json(full)}, {{ timeout: {timeout}, tags: {name_tag} }})"
    else:
        content_type = _json(CONTENT_TYPES[body_kind])
        call = (f"http.post({_json(full)}, __ENV.{BODY_ENV}, "
                f"{{ headers: {{ 'Content-Type': {content_type} }}, timeout: {timeout}, tags: {name_tag} }})")
    ramp = ramp_seconds(duration_sec)
    # 늘릴 시간이 없으면 처음부터 users명이어야 한다(JMeter와 같다)
    start_vus = 0 if ramp > 0 else users
    stages = [{"duration": f"{ramp}s", "target": users}] if ramp > 0 else []
    stages.append({"duration": f"{duration_sec - ramp}s", "target": users})
    pause = f"  sleep({round(think_sec, 3)});\n" if think_sec > 0 else ""
    text = (
        "// perfmanager가 주소, 접속자 수, 시간으로 만든 시나리오입니다.\n"
        "import http from 'k6/http';\n"
        "import { sleep } from 'k6';\n\n"
        "export const options = {\n"
        "  scenarios: {\n"
        "    users: {\n"
        "      executor: 'ramping-vus',\n"
        f"      startVUs: {start_vus},\n"
        f"      stages: {_json(stages)},\n"
        "      gracefulStop: '0s',\n"
        "    },\n"
        "  },\n"
        "};\n\n"
        # 400 이상과 연결 실패(0)는 실패다. 넘겨주기는 k6가 따라간다(최대 10번). 쿠키는 가상 사용자마다 유지한다.
        "http.setResponseCallback(http.expectedStatuses({ min: 200, max: 399 }));\n\n"
        "export default function () {\n"
        f"  {call};\n"
        f"{pause}"
        "}\n"
    )
    path.write_text(text, encoding="utf-8")


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False)
