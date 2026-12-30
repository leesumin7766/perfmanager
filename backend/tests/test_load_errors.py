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
