import mimetypes
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import FRONTEND_DIST
from .db import init_db
from .guard import OriginGuard
from .routers import devices, llm, load, projects, runs
from .runs import RunManager, recover_interrupted

ERROR_MESSAGES = {
    "missing": "필수 항목입니다.",
    "extra_forbidden": "허용하지 않는 항목입니다.",
}


async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # 비밀번호 등이 그대로 돌아가지 않도록 입력값(input, ctx)은 응답에서 뺀다.
    detail = []
    for error in exc.errors():
        if error["type"] == "value_error":
            message = error["msg"].removeprefix("Value error, ")
        else:
            message = ERROR_MESSAGES.get(error["type"], "입력값이 올바르지 않습니다.")
        detail.append({"loc": error["loc"], "msg": message, "type": error["type"]})
    return JSONResponse({"detail": detail}, status_code=422)


@asynccontextmanager
async def lifespan(app: FastAPI):
    recover_interrupted()  # 비정상 종료로 남은 측정을 failed로 바꾼다
    yield
    app.state.runs.shutdown()  # 정상 종료: 진행 중인 측정을 끝낸다


def create_app(factories=None, run_options=None) -> FastAPI:
    init_db()
    # 기본 API 문서 화면은 외부 CDN을 쓰므로 끈다.
    app = FastAPI(title="perfmanager", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
    app.add_middleware(OriginGuard)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.state.runs = RunManager(factories, **(run_options or {}))

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    app.include_router(projects.router)
    app.include_router(devices.router)
    app.include_router(runs.router)
    app.include_router(llm.router)
    app.include_router(load.router)

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def api_not_found(path: str):
        raise HTTPException(404, "없는 주소입니다.")

    if FRONTEND_DIST.is_dir():
        # Windows 레지스트리 설정에 따라 .js가 text/plain으로 나가면 화면이 실행되지 않는다.
        mimetypes.add_type("text/javascript", ".js")
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True))
    return app
