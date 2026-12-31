import re
import json
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Path
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator

from .jobs.simple_plan import split_url

# SQLite INTEGER 범위를 넘는 값은 조회 전에 거른다.
Id = Annotated[int, Path(ge=1, le=2**63 - 1)]


def _strip_name(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("이름을 입력하세요.")
    return value


def _strip_optional(value: str | None) -> str | None:
    return (value or "").strip() or None


Name = Annotated[str, AfterValidator(_strip_name)]
OptionalText = Annotated[str | None, AfterValidator(_strip_optional)]
MapRatio = Annotated[float, Field(ge=0, le=1)] | None  # 맵의 가로·세로 위치 비율(0~1). NULL이면 화면이 자리를 정한다


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectCreate(InputModel):
    name: Name


class ProjectOut(BaseModel):
    id: int
    name: str
    created_at: str


class DeviceCreate(InputModel):
    name: Name
    kind: Literal["windows", "linux", "windows_remote", "mac"]

    @field_validator("name")
    @classmethod
    def not_reserved(cls, value: str) -> str:
        if value.casefold() == "perfmanager":
            raise ValueError("이 이름은 자체 사용량 기록에 쓰이므로 사용할 수 없습니다.")
        return value
    host: OptionalText = None
    port: Annotated[int, Field(ge=1, le=65535)] | None = None
    username: OptionalText = None
    key_path: OptionalText = None
    # 맵에 먼저 그리고 접속 정보는 나중에 넣을 수 있다. Linux의 host와 username은 비워도 된다.
    is_vm: StrictBool | None = None  # 접속하는 장비(linux, windows_remote, mac)만 받는다. 이 PC는 422
    map_x: MapRatio = None
    map_y: MapRatio = None

    @model_validator(mode="after")
    def check_kind(self):
        if self.kind == "windows":
            if any(v is not None for v in (self.host, self.port, self.username, self.key_path)):
                raise ValueError("이 PC에는 접속 정보를 입력할 수 없습니다.")
            if self.is_vm is not None:
                raise ValueError("이 PC는 VM으로 등록할 수 없습니다.")
            return self
        if self.key_path and ("\n" in self.key_path or "-----BEGIN" in self.key_path):
            raise ValueError("SSH 키의 내용이 아니라 파일 경로를 입력하세요.")
        if self.port is None:
            self.port = 22
        if self.is_vm is None:
            self.is_vm = False
        return self


class DeviceOut(BaseModel):
    id: int
    project_id: int
    name: str
    kind: str
    host: str | None
    port: int | None
    username: str | None
    key_path: str | None
    mem_total_bytes: int | None
    created_at: str
    is_vm: bool = False
    map_x: float | None = None
    map_y: float | None = None


class DevicePatch(InputModel):
    """보낸 항목만 바꾼다. is_vm은 바꿀 수 없어서 보내면 422다(extra=forbid).
    kind는 접속하는 장비끼리만 바꿀 수 있다(이 PC가 끼면 라우터가 422)."""
    kind: Literal["windows", "linux", "windows_remote", "mac"] | None = None
    name: Name | None = None
    host: OptionalText = None
    port: Annotated[int, Field(ge=1, le=65535)] | None = None
    username: OptionalText = None
    key_path: OptionalText = None
    map_x: MapRatio = None
    map_y: MapRatio = None

    @field_validator("name")
    @classmethod
    def not_reserved(cls, value: str | None) -> str | None:
        if value is not None and value.casefold() == "perfmanager":
            raise ValueError("이 이름은 자체 사용량 기록에 쓰이므로 사용할 수 없습니다.")
        return value


class LinkCreate(InputModel):
    a_id: Annotated[int, Field(ge=1, le=2**63 - 1)]
    b_id: Annotated[int, Field(ge=1, le=2**63 - 1)]


class LinkOut(BaseModel):
    id: int
    a_id: int
    b_id: int


class DeviceCheckIn(InputModel):
    password: str | None = None
    accept_host_key: OptionalText = None


class DeviceCheckOut(BaseModel):
    ok: bool
    mem_total_bytes: int
    missing_metrics: list[str]
    clock_offset_sec: float | None = None  # Linux만 돌려준다


PROMPT_LIMIT = 20000


def _ascii_key(value: str) -> str:
    if not value or value != value.strip() or not value.isascii() or not value.isprintable():
        raise ValueError("API 키는 공백 없는 영문과 숫자 등으로 입력하세요.")
    return value


class LlmJobIn(InputModel):
    type: Literal["llm"]
    model_ids: list[Annotated[int, Field(ge=1, le=2**63 - 1)]] = Field(min_length=1, max_length=10)
    prompts: list[str] = Field(min_length=1, max_length=20)
    repeat: Annotated[StrictInt, Field(ge=1, le=20)] = 1
    max_tokens: Annotated[StrictInt, Field(ge=1, le=32768)] | None = None
    temperature: Annotated[float, Field(ge=0, le=2)] | None = None
    timeout_sec: Annotated[StrictInt, Field(ge=10, le=1800)] = 300
    allow_external: StrictBool = False
    api_keys: dict[str, str] = Field(default_factory=dict)

    @field_validator("model_ids")
    @classmethod
    def unique_models(cls, value: list[int]) -> list[int]:
        if len(set(value)) != len(value):
            raise ValueError("같은 모델을 두 번 고를 수 없습니다.")
        return value

    @field_validator("prompts")
    @classmethod
    def clean_prompts(cls, value: list[str]) -> list[str]:
        cleaned = []
        for prompt in value:
            prompt = prompt.strip()
            if not prompt:
                raise ValueError("질문은 비워 둘 수 없습니다.")
            if len(prompt) > PROMPT_LIMIT:
                raise ValueError(f"질문은 {PROMPT_LIMIT}자 이하로 입력하세요.")
            cleaned.append(prompt)
        return cleaned

    @field_validator("api_keys")
    @classmethod
    def clean_keys(cls, value: dict[str, str]) -> dict[str, str]:
        for key, secret in value.items():
            if re.fullmatch(r"[0-9]+", key) is None:  # isdigit()은 ²처럼 숫자가 아닌 글자도 통과시킨다
                raise ValueError("API 키의 모델 번호가 올바르지 않습니다.")
            _ascii_key(secret)
        return value


class SimplePlanIn(InputModel):
    """시나리오 파일 대신 쓰는 간단한 조건(k6, JMeter)."""
    url: str = Field(min_length=1, max_length=2000)
    users: Annotated[StrictInt, Field(ge=1, le=1000)]
    duration_sec: Annotated[StrictInt, Field(ge=1, le=86400)]
    think_sec: float = Field(ge=0, le=60, allow_inf_nan=False)
    method: Literal["GET", "POST"] = "GET"
    body_kind: Literal["json", "form"] | None = None
    # 본문은 측정 기록(DB)에 남기지 않는다. 측정 중에만 쓰고, 다시 측정하면 다시 적어야 한다.
    body: str | None = None  # 크기는 아래에서 바이트로 본다

    @model_validator(mode="after")
    def check_body(self):
        if self.method == "GET":
            if self.body_kind is not None or self.body is not None:
                raise ValueError("GET 방식에는 본문을 넣을 수 없습니다.")
            return self
        if self.body_kind is None or not self.body:
            raise ValueError("POST 방식은 본문 종류와 본문이 필요합니다.")
        if len(self.body.encode("utf-8")) > 32 * 1024:
            raise ValueError("본문은 32KB까지 넣을 수 있습니다.")
        if self.body_kind == "json":
            try:
                json.loads(self.body)
            except ValueError:
                raise ValueError("JSON 본문이 올바르지 않습니다.") from None
        return self

    @field_validator("url")
    @classmethod
    def check_url(cls, value: str) -> str:
        value = value.strip()
        split_url(value)
        return value


class LoadJobIn(InputModel):
    type: Literal["load"]
    tool: Literal["k6", "jmeter"]
    tool_path: str = Field(min_length=1, max_length=1000)
    script_path: str | None = Field(default=None, min_length=1, max_length=1000)
    simple: SimplePlanIn | None = None  # 시나리오 파일이 없을 때(JMeter만)
    target_name: OptionalText = None
    variables: dict[str, str] = Field(default_factory=dict)
    visible_variables: list[str] = Field(default_factory=list)  # 가리지 않을 변수 이름(값은 그대로 보인다)

    @model_validator(mode="after")
    def check_visible(self):
        if (self.script_path is None) == (self.simple is None):
            raise ValueError("시나리오 파일 경로나 간단 시나리오 가운데 하나를 입력하세요.")
        if self.simple is not None and self.variables:
            raise ValueError("간단 시나리오에는 변수를 넣을 수 없습니다.")
        if len(set(self.visible_variables)) != len(self.visible_variables):
            raise ValueError("보이기로 한 변수 이름이 두 번 들어 있습니다.")
        for name in self.visible_variables:
            if name not in self.variables:
                raise ValueError(f"보이기로 한 변수 '{name}'이(가) 변수 목록에 없습니다.")
        visible = set(self.visible_variables)
        for name, value in self.variables.items():
            # 가리는 변수(결과에서 가리기를 켠 변수)는 비어 있으면 시작하지 않는다. 이름만 보이고 값은 보이지 않는다.
            if name not in visible and value.strip() == "":
                raise ValueError(f"변수 '{name}'의 값이 비어 있습니다. 비워 두려면 '결과에서 가리기'를 끄세요.")
        return self

    @field_validator("tool_path", "script_path")
    @classmethod
    def strip_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value or "\0" in value or "\n" in value:
            raise ValueError("경로를 입력하세요.")
        return value

    @field_validator("variables")
    @classmethod
    def check_variable_count(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 50:
            raise ValueError("변수는 50개까지 넣을 수 있습니다.")
        return value


class ToolDownloadIn(InputModel):
    items: list[Literal["java", "jmeter", "k6"]] = Field(min_length=1, max_length=3)


class LoadCheckIn(InputModel):
    tool: Literal["k6", "jmeter"]
    tool_path: str = Field(min_length=1, max_length=1000)


class ProbeIn(InputModel):
    url: str = Field(min_length=1, max_length=2000)


class LoadCheckScriptIn(InputModel):
    tool: Literal["k6", "jmeter"]
    script_path: str = Field(min_length=1, max_length=1000)


class RunCreate(InputModel):
    name: Name
    device_ids: list[Annotated[int, Field(ge=1, le=2**63 - 1)]] = Field(default_factory=list)
    interval_sec: Annotated[StrictInt, Field(ge=1, le=60)] = 1
    duration_sec: Annotated[StrictInt, Field(ge=1, le=86400)] | None = None
    passwords: dict[str, str] | None = None
    job: Annotated[LlmJobIn | LoadJobIn, Field(discriminator="type")] | None = None
    allow_missing_devices: StrictBool = False  # 작업이 있을 때 연결 안 된 장비가 있어도 진행한다(사용자가 고른 경우)
    idle_before_sec: Annotated[StrictInt, Field(ge=0, le=600)] = 0  # 작업 시작 전에 기다리는 시간(초)
    idle_after_sec: Annotated[StrictInt, Field(ge=0, le=600)] = 0  # 작업이 끝난 뒤 측정을 닫기 전에 기다리는 시간(초)

    @model_validator(mode="after")
    def check_run(self):
        if len(set(self.device_ids)) != len(self.device_ids):
            raise ValueError("같은 장비를 두 번 고를 수 없습니다.")
        if not self.device_ids and self.job is None:
            raise ValueError("장비나 작업 가운데 하나는 골라야 합니다.")
        if self.duration_sec is not None and self.duration_sec < self.interval_sec:
            raise ValueError("측정 시간은 측정 간격보다 작을 수 없습니다.")
        if (self.idle_before_sec > 0 or self.idle_after_sec > 0) and self.job is None:
            raise ValueError("유휴 시간은 부하나 LLM 측정에서만 쓸 수 있습니다.")
        if (self.idle_before_sec > 0 or self.idle_after_sec > 0) and self.duration_sec is not None:
            raise ValueError("유휴 시간은 측정 시간 지정과 함께 쓸 수 없습니다.")
        return self


def clean_base_url(value: str) -> str:
    """서버 주소 검사. 모델 등록과 모델 목록 불러오기가 같이 쓴다."""
    value = value.strip()
    # 요청 줄과 헤더는 우리가 직접 만든다. 공백, 줄바꿈, 제어 문자, ASCII가 아닌 글자는 요청을 깨뜨린다.
    if not value.isascii() or any(ch.isspace() or not ch.isprintable() for ch in value):
        raise ValueError("주소에 공백, 줄바꿈, 제어 문자, 한글 같은 글자는 쓸 수 없습니다.")
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("주소는 http:// 또는 https://로 시작하고 호스트가 있어야 합니다.")
    if "@" in parts.netloc:
        raise ValueError("주소에 사용자 정보(user:pass@)를 넣을 수 없습니다.")
    if "?" in value or "#" in value:
        raise ValueError("주소에 ?나 #을 넣을 수 없습니다.")
    try:
        parts.port  # 잘못된 포트는 여기서 걸린다
    except ValueError:
        raise ValueError("주소의 포트가 올바르지 않습니다.") from None
    return value.rstrip("/")


class LlmModelCreate(InputModel):
    name: Name
    api: Literal["ollama", "openai"]
    base_url: str
    model: Annotated[str, AfterValidator(_strip_name)]
    needs_key: StrictBool = False

    @field_validator("name")
    @classmethod
    def not_reserved(cls, value: str) -> str:
        if value.casefold() == "perfmanager":
            raise ValueError("이 이름은 자체 사용량 기록에 쓰이므로 사용할 수 없습니다.")
        return value

    @field_validator("base_url")
    @classmethod
    def clean_url(cls, value: str) -> str:
        return clean_base_url(value)


class LlmModelOut(BaseModel):
    id: int
    project_id: int
    name: str
    api: str
    base_url: str
    model: str
    needs_key: bool
    external: bool
    created_at: str


class LlmCheckIn(InputModel):
    api_key: str | None = None

    @field_validator("api_key")
    @classmethod
    def ascii_key(cls, value: str | None) -> str | None:
        return None if value is None else _ascii_key(value)


class LlmEstimateIn(InputModel):
    """예상 시간: 고른 모델, 질문 수, 반복 수."""
    model_ids: list[Annotated[int, Field(ge=1, le=2**63 - 1)]] = Field(min_length=1, max_length=10)
    prompts: Annotated[StrictInt, Field(ge=1, le=20)]
    repeat: Annotated[StrictInt, Field(ge=1, le=20)]


class LlmModelListIn(InputModel):
    """모델 등록 칸에서 서버의 모델 목록을 불러온다. 저장하지 않는다. 키는 요청에만 쓰고 어디에도 남기지 않는다."""
    api: Literal["ollama", "openai"]
    base_url: str
    api_key: str | None = None

    @field_validator("base_url")
    @classmethod
    def clean_url(cls, value: str) -> str:
        return clean_base_url(value)

    @field_validator("api_key")
    @classmethod
    def ascii_key(cls, value: str | None) -> str | None:
        return None if value is None else _ascii_key(value)


class RunStop(InputModel):
    force: StrictBool = False


class RunRename(InputModel):
    name: Name


class SeriesIn(RunCreate):
    """차례로 재기: 측정 본문과 같은데, 접속자 수 목록과 사이 쉬는 시간을 더 받는다(부하 주소 방식만)."""
    users: list[Annotated[StrictInt, Field(ge=1, le=1000)]] = Field(min_length=2, max_length=10)
    rest_sec: Annotated[StrictInt, Field(ge=0, le=600)] = 10

    @model_validator(mode="after")
    def check_series(self):
        if len(set(self.users)) != len(self.users):
            raise ValueError("접속자 수가 같은 값으로 두 번 들어 있습니다.")
        if self.job is None or self.job.type != "load" or self.job.simple is None:
            raise ValueError("차례로 재기는 부하 주소 방식에서만 쓸 수 있습니다.")
        return self


# pydantic 오류 종류 → 화면 문장. 입력값(input)은 여기로 넘기지 않는다.
ERROR_MESSAGES = {
    "missing": "필수 항목입니다.",
    "extra_forbidden": "허용하지 않는 항목입니다.",
    "literal_error": "허용되지 않는 값입니다.",
    "int_type": "정수로 입력하세요.",
    "int_parsing": "정수로 입력하세요.",
    "float_parsing": "숫자로 입력하세요.",
    "bool_type": "true 또는 false로 입력하세요.",
    "string_type": "글자로 입력하세요.",
    "list_type": "목록([])으로 입력하세요.",
    "dict_type": "항목({})으로 입력하세요.",
    "too_long": "너무 깁니다.",
    "too_short": "너무 짧습니다.",
    "greater_than_equal": "값이 범위보다 작습니다.",
    "less_than_equal": "값이 범위보다 큽니다.",
}


def korean_errors(errors: list[dict]) -> list[tuple[tuple, str, str]]:
    """pydantic 오류 목록을 (위치, 문장, 종류) 목록으로 바꾼다. 입력값은 버린다."""
    items = []
    for error in errors:
        if error["type"] == "value_error":
            message = error["msg"].removeprefix("Value error, ")
        else:
            message = ERROR_MESSAGES.get(error["type"], "입력값이 올바르지 않습니다.")
        items.append((tuple(error["loc"]), message, error["type"]))
    return items
