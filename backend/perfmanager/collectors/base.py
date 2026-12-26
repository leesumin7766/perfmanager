from dataclasses import dataclass


@dataclass(frozen=True)
class Sample:
    # time은 초 단위로 자른 "YYYY-MM-DD HH:MM:SS" 문자열이다.
    time: str
    target: str
    metric: str
    value: float
