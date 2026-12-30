"""LLM 응답 비교 작업. 질문을 모델마다 순서대로 보내고, 답변마다 수치를 측정값으로 남긴다.

순서: 반복 → 질문 → 모델. 같은 질문을 모델마다 이어서 보내 조건을 비슷하게 한다.
요청은 한 번에 하나만 보낸다. 이전 답변은 다음 요청에 넣지 않는다.
"""

import threading
from dataclasses import dataclass, field

from ..collectors.base import Sample
from ..db import now_text
from ..llm_client import AnswerResult, ChatRequest, ModelSpec, scrub
from .base import Job

CONSECUTIVE_LIMIT = 3  # 한 모델이 이만큼 연속으로 실패하면 그 모델의 남은 요청을 보내지 않는다


@dataclass
class ModelConfig:
    spec: ModelSpec
    api_key: str | None = field(default=None, repr=False)
    model_id: int = 0


@dataclass
class _ModelState:
    completed: int = 0
    consecutive_failures: int = 0
    halted: bool = False
    last_error: str | None = None
    halt_reason: str | None = None


class LlmJob(Job):
    kind = "llm"

    def __init__(self, models: list[ModelConfig], prompts: list[str], *, repeat: int,
                 max_tokens: int | None, temperature: float | None, timeout_sec: int,
                 on_record, now=now_text):
        self._models = models
        self._prompts = prompts
        self._repeat = repeat
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._timeout = timeout_sec
        # (답변 행 dict, [(대상 이름, Sample)]) -> None. 답변과 측정값을 한 번에 저장한다. 실패하면 예외를 올린다.
        self._on_record = on_record
        self._now = now
        self._states = {m.spec.name: _ModelState() for m in models}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._finished = threading.Event()
        self._closed = False  # 멈추지 못한 뒤에는 늦게 끝난 답변을 기록하지 않는다
        self._request: ChatRequest | None = None
        self._thread: threading.Thread | None = None

    def target_names(self) -> list[str]:
        return [m.spec.name for m in self._models]

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="llm-job", daemon=True)
        self._thread.start()

    @property
    def finished(self) -> bool:
        return self._finished.is_set()

    def stop(self, wait_sec: float) -> bool:
        self._stop.set()
        with self._lock:
            request = self._request
        if request is not None:
            request.cancel()  # 받는 중인 답변은 0.2초 안에 cancelled로 끝난다
        if self._finished.wait(wait_sec):
            return True
        with self._lock:
            self._closed = True
        return False

    def target_states(self) -> dict[str, tuple[str, str | None]]:
        with self._lock:
            out = {}
            for model in self._models:
                state = self._states[model.spec.name]
                if not self._finished.is_set() and not state.halted:
                    out[model.spec.name] = ("running", None)
                elif state.halted:
                    out[model.spec.name] = ("failed", state.halt_reason)
                elif state.completed:
                    out[model.spec.name] = ("completed", None)
                else:
                    out[model.spec.name] = ("failed", state.last_error or "완료된 답변이 없습니다.")
            return out

    # ---- 실행 ----

    def _loop(self) -> None:
        try:
            for repeat_index in range(1, self._repeat + 1):
                for prompt_index, prompt in enumerate(self._prompts, start=1):
                    for model in self._models:
                        if self._stop.is_set():
                            return
                        state = self._states[model.spec.name]
                        if state.halted:
                            continue
                        if not self._one(model, state, prompt_index, repeat_index, prompt):
                            return
        finally:
            self.ended_at = now_text()
            self._finished.set()

    def _one(self, model: ModelConfig, state: _ModelState, prompt_index: int, repeat_index: int, prompt: str) -> bool:
        """질문 하나를 보낸다. 계속하려면 True, 멈추려면 False다."""
        if self._stop.is_set():
            return False  # 아직 보내지 않은 요청은 기록하지 않는다
        started_at = self._now()
        request = ChatRequest(model.spec, model.api_key, prompt, max_tokens=self._max_tokens,
                              temperature=self._temperature, timeout_sec=self._timeout)
        with self._lock:
            if self._stop.is_set():
                return False  # 요청을 만드는 사이에 종료가 왔다. 보내지도 기록하지도 않는다
            self._request = request
        try:
            result = request.run()
        except Exception as error:  # 예상하지 못한 오류도 이 답변의 실패로 남긴다
            result = AnswerResult("failed", error=scrub(f"예상하지 못한 오류: {error}", model.api_key))
        finally:
            with self._lock:
                self._request = None
        return self._record(model, state, prompt_index, repeat_index, started_at, result)

    def _record(self, model, state, prompt_index, repeat_index, started_at, result: AnswerResult) -> bool:
        error = scrub(result.error, model.api_key) if result.error else None
        row = {"target": model.spec.name, "prompt_index": prompt_index, "repeat_index": repeat_index,
               "status": result.status, "error": error, "text": result.text, "started_at": started_at,
               "metrics": result.metrics if result.status == "completed" else None}
        samples = []
        if result.status == "completed":
            now = self._now()
            samples = [(model.spec.name, Sample(now, model.spec.name, metric, value))
                       for metric, value in (result.metrics or {}).items()]
        with self._lock:
            if self._closed:
                return False
        try:
            self._on_record(row, samples)  # 답변과 측정값은 한 번에 저장한다. 일부만 남지 않는다
        except Exception as save_error:
            with self._lock:
                state.halted = True
                state.halt_reason = scrub(f"답변을 저장하지 못했습니다: {save_error}", model.api_key)
            return True
        if result.status == "cancelled":
            return False  # 종료 때문에 받던 답변을 남기고 멈춘다. 실패 횟수는 세지 않는다
        if result.status == "completed":
            with self._lock:
                state.completed += 1
                state.consecutive_failures = 0
            return True
        with self._lock:
            state.consecutive_failures += 1
            state.last_error = error
            if state.consecutive_failures >= CONSECUTIVE_LIMIT:
                state.halted = True
                state.halt_reason = f"연속 {CONSECUTIVE_LIMIT}번 실패로 중단했습니다. 마지막 오류: {error}"
        return True
