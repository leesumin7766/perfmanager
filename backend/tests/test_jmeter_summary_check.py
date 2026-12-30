"""사이클 44: JMeter JTL의 트랜잭션 컨트롤러. 하위 요청을 함께 저장한 경우와 묶음만 저장한 경우 둘 다 본다.
트랜잭션과 그 안의 요청을 두 번 세지 않는다. 기대값은 손으로 계산해 테스트에 적는다(앱 함수를 부르지 않는다)."""

from fake_load_tool import JMETER_HEADER
from perfmanager.load_results import read_partial_result

BASE = 1_700_000_000_000
GROUP_MSG = "\"Number of samples in transaction : {n}, number of failing samples : {f}\""  # 쉼표가 있으므로 따옴표로 감싼다


def _row(ts, elapsed, label, code, message, success):
    return f"{ts},{elapsed},{label},{code},{message},t1,text,{'true' if success else 'false'},,100,10,1,1,http://x,100,0,5"


def _write(path, rows):
    path.write_text("\n".join([JMETER_HEADER, *rows]) + "\n", encoding="utf-8")


def test_transaction_with_sub_requests_is_not_counted_twice(tmp_path):
    path = tmp_path / "result.jtl"
    _write(path, [
        _row(BASE, 360, "로그인", 200, GROUP_MSG.format(n=3, f=1), False),  # 트랜잭션(묶음) 줄
        _row(BASE, 100, "메인", 200, "OK", True),
        _row(BASE + 100, 120, "로그인 폼", 200, "OK", True),
        _row(BASE + 250, 140, "결과", 500, "Internal Server Error", False),
    ])
    result = read_partial_result("jmeter", path)
    # 손 계산: 요청 3개(100, 120, 140ms), 실패 1개 → 오류율 33.3%, 평균 120ms
    assert result["overall"]["count"] == 3
    assert result["overall"]["failed"] == 1
    assert result["overall"]["avg"] == 120.0
    assert result["overall"]["max"] == 140.0
    assert [g["name"] for g in result["groups"]] == ["로그인"]
    assert result["groups"][0]["count"] == 1  # 묶음은 따로 한 줄로 보인다
    assert result["groups"][0]["failed"] == 1


def test_transaction_saved_alone_counts_once_as_the_sample(tmp_path):
    path = tmp_path / "result.jtl"
    _write(path, [
        _row(BASE, 360, "로그인", 200, GROUP_MSG.format(n=3, f=1), False),  # 하위 요청 없이 묶음만 저장
        _row(BASE + 1000, 240, "로그인", 200, GROUP_MSG.format(n=2, f=0), True),
    ])
    result = read_partial_result("jmeter", path)
    # 손 계산: 묶음 2개(360ms 실패, 240ms 성공) → 샘플 2개, 실패 1개, 평균 300ms
    assert result["overall"]["count"] == 2
    assert result["overall"]["failed"] == 1
    assert result["overall"]["avg"] == 300.0
    assert result["overall"]["max"] == 360.0
