from datetime import date
from typing import Annotated, Literal

from fastapi import Path
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator

# SQLite INTEGER 범위를 넘는 값은 조회 전에 거른다.
Id = Annotated[int, Path(ge=1, le=2**63 - 1)]


def _strip_name(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("이름을 입력하세요.")
    return value


def _check_date(value: str) -> str:
    try:
        # fromisoformat은 20261226 같은 형식도 받으므로 다시 비교한다.
        valid = date.fromisoformat(value).isoformat() == value
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("날짜는 YYYY-MM-DD 형식으로 입력하세요.")
    return value


def _strip_optional(value: str | None) -> str | None:
    return (value or "").strip() or None


Name = Annotated[str, AfterValidator(_strip_name)]
DateText = Annotated[str, AfterValidator(_check_date)]
OptionalText = Annotated[str | None, AfterValidator(_strip_optional)]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectCreate(InputModel):
    name: Name
    start_date: DateText | None = None
    end_date: DateText | None = None

    @model_validator(mode="after")
    def check_period(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("종료일은 시작일보다 빠를 수 없습니다.")
        return self


class ProjectOut(BaseModel):
    id: int
    name: str
    start_date: str | None
    end_date: str | None
    created_at: str


class DeviceCreate(InputModel):
    name: Name
    kind: Literal["windows", "linux"]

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

    @model_validator(mode="after")
    def check_kind(self):
        if self.kind == "windows":
            if any(v is not None for v in (self.host, self.port, self.username, self.key_path)):
                raise ValueError("Windows 장비에는 접속 정보를 입력할 수 없습니다.")
            return self
        if not self.host or not self.username:
            raise ValueError("Linux 장비는 호스트와 사용자 이름이 필요합니다.")
        if self.key_path and ("\n" in self.key_path or "-----BEGIN" in self.key_path):
            raise ValueError("SSH 키의 내용이 아니라 파일 경로를 입력하세요.")
        if self.port is None:
            self.port = 22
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


class DeviceCheckIn(InputModel):
    password: str | None = None
    accept_host_key: OptionalText = None


class DeviceCheckOut(BaseModel):
    ok: bool
    mem_total_bytes: int
    missing_metrics: list[str]
    clock_offset_sec: float | None = None  # Linux만 돌려준다


class RunCreate(InputModel):
    name: Name
    device_ids: list[Annotated[int, Field(ge=1, le=2**63 - 1)]] = Field(min_length=1)
    interval_sec: Annotated[StrictInt, Field(ge=1, le=60)] = 1
    duration_sec: Annotated[StrictInt, Field(ge=1, le=86400)] | None = None
    passwords: dict[str, str] | None = None

    @model_validator(mode="after")
    def check_run(self):
        if len(set(self.device_ids)) != len(self.device_ids):
            raise ValueError("같은 장비를 두 번 고를 수 없습니다.")
        if self.duration_sec is not None and self.duration_sec < self.interval_sec:
            raise ValueError("측정 시간은 측정 간격보다 작을 수 없습니다.")
        return self


class RunStop(InputModel):
    force: StrictBool = False
