"""도구 오류를 쉬운 말로(사이클 32): 네 가지만 가려낸다. 못 가리면 마지막 줄을 그대로 쓴다. 원문은 뒤에 둔다."""

from perfmanager.load_errors import explain, reason_text


def test_syntax_error_gives_the_line_number_for_k6_and_jmeter():
    k6 = "ERRO[0000] GoError: SyntaxError: Unexpected token ')' at file:///C:/s/scenario.js:12:5(7)"
    jmeter = "org.xml.sax.SAXParseException; lineNumber: 34; columnNumber: 9; The element type is not closed"
    assert explain(k6) == "시나리오 문법 오류입니다(12번째 줄)."
    assert explain(jmeter) == "시나리오 문법 오류입니다(34번째 줄)."


def test_syntax_error_without_a_line_still_says_so():
    assert explain("SyntaxError: something") == "시나리오 문법 오류입니다."


def test_missing_file():
    assert explain("ERRO open C:/x/y.js: no such file or directory") == "시나리오 또는 도구 파일을 찾을 수 없습니다."
    assert explain("java.io.FileNotFoundException: plan.jmx (The system cannot find the file specified)") == (
        "시나리오 또는 도구 파일을 찾을 수 없습니다.")


def test_unknown_host():
    assert explain("dial tcp: lookup no-such-host.test: no such host") == "주소를 찾을 수 없습니다. 주소의 서버 이름을 확인하세요."
    assert explain("java.net.UnknownHostException: no-such-host.test") == "주소를 찾을 수 없습니다. 주소의 서버 이름을 확인하세요."


def test_refused_connection():
    assert explain("dial tcp 127.0.0.1:9: connect: connection refused") == (
        "접속이 거절되었습니다. 주소의 포트와 서버 상태를 확인하세요.")
    assert explain("java.net.ConnectException: Connection refused") == "접속이 거절되었습니다. 주소의 포트와 서버 상태를 확인하세요."


def test_unknown_output_is_not_guessed():
    assert explain("something strange happened") is None


def test_reason_is_the_last_line_when_not_recognized_and_raw_follows():
    raw = "start\nmiddle\nfinal failure line"
    text = reason_text(raw)
    reason, _, rest = text.partition("\n\n")
    assert reason == "final failure line"
    assert rest == raw


def test_reason_for_a_recognized_error_comes_first():
    raw = "ERRO scenario.js:3:1 SyntaxError: bad"
    assert reason_text(raw).split("\n\n")[0] == "시나리오 문법 오류입니다(3번째 줄)."


def test_masked_values_do_not_reach_the_reason():
    # 입력은 이미 가린 출력이다. 가린 자리(*)는 이유 문장에 나오지 않는다.
    masked = "ERRO *** SyntaxError near line 4 ***"
    reason = reason_text(masked).split("\n\n")[0]
    assert "SECRET" not in reason and "***" not in reason


# ---- peer 정정(사이클 32 보충): 시간 초과는 거절이 아니다, 괄호 줄:칸, 요청을 읽은 뒤의 SyntaxError ----

def test_timeout_is_not_called_refused():
    k6 = ("connectex: A connection attempt failed because the connected party did not properly respond "
          "after a period of time, or established connection failed because connected host has failed to respond")
    jmeter = "java.net.ConnectException: Connection timed out"
    assert explain(k6) is None
    assert explain(jmeter) is None
    assert reason_text(k6).split("\n\n")[0] == k6  # 마지막 줄을 그대로 보인다


def test_refused_is_only_refused_and_actively_refused():
    assert explain("dial tcp 127.0.0.1:9: connect: connection refused") == "접속이 거절되었습니다. 주소의 포트와 서버 상태를 확인하세요."
    assert explain("No connection could be made because the target machine actively refused it") == (
        "접속이 거절되었습니다. 주소의 포트와 서버 상태를 확인하세요.")


def test_line_is_read_from_parenthesized_line_colon_column():
    assert explain("SyntaxError: file:///C:/a/x.js: Unexpected token (3:5)") == "시나리오 문법 오류입니다(3번째 줄)."


def test_runtime_syntax_error_after_requests_is_not_a_syntax_error():
    runtime = "SyntaxError: Unexpected token in JSON at position 4"
    assert explain(runtime, read_requests=True) is None
    assert reason_text(runtime, read_requests=True).split("\n\n")[0] == runtime
    assert explain(runtime) == "시나리오 문법 오류입니다."  # 요청을 읽기 전이면 문법 오류다


def test_excel_splits_reason_and_raw_the_same_way():
    from perfmanager.export import split_failure
    assert split_failure("시나리오 문법 오류입니다(3번째 줄).\n\nSyntaxError: main.js line 3") == (
        "시나리오 문법 오류입니다(3번째 줄).", "SyntaxError: main.js line 3")
    assert split_failure("perfmanager가 비정상 종료되었습니다.") == ("perfmanager가 비정상 종료되었습니다.", None)
