"""작업의 형식. 측정(run)은 작업이 무엇인지 몰라도 이 형식만 보고 시작, 종료, 상태 조회를 한다."""

from abc import ABC, abstractmethod


class Job(ABC):
    kind: str = ""  # DB의 run_targets.kind 값과 같다
    ended_at: str | None = None  # 작업이 끝난 시각(DB 형식). 끝날 때 작업이 채운다. 측정은 이 시각까지의 장비 값을 기다린다

    @abstractmethod
    def target_names(self) -> list[str]:
        """이 작업이 측정 대상으로 기록하는 이름들(장비 이름과 겹치면 안 된다)."""

    @abstractmethod
    def start(self) -> None:
        """작업을 시작한다. 여기서 오래 기다리지 않는다(백그라운드에서 돈다)."""

    @abstractmethod
    def stop(self, wait_sec: float) -> bool:
        """작업을 멈춘다. wait_sec 안에 끝나면 True, 아니면 False다. 멈춘 뒤에는 기록하지 않는다."""

    @property
    @abstractmethod
    def finished(self) -> bool:
        """더 할 일이 없다(모두 끝났거나 멈췄다)."""

    @abstractmethod
    def target_states(self) -> dict[str, tuple[str, str | None]]:
        """대상별 (상태, 오류). 상태는 running, completed, failed다."""

    def result_json(self) -> str | None:
        """측정 기록의 job_result 열에 넣을 전체 결과(JSON). 결과가 없는 작업은 None이다."""
        return None
