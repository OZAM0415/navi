import json
from datetime import date
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

import pytest

from nabi_collector import policy_news, storage
from nabi_collector.__main__ import main
from nabi_collector.config import PolicyNewsSettings, policy_news_settings
from nabi_collector.policy_news_history import inspect_response


ENDPOINT = "https://apis.data.go.kr/1371000/policyNewsService2"
ARTICLE = """
<NewsItem>
  <NewsItemId>test-1</NewsItemId>
  <Title>합성 정책 테스트 기사</Title>
  <OriginalUrl>https://www.korea.kr/news/policyNewsView.do?newsId=123</OriginalUrl>
  <ApproveDate>12/03/2026 09:00:00</ApproveDate>
  <MinisterCode>test-ministry</MinisterCode>
  <KoglType>1</KoglType>
  <DataContents>article body to exclude</DataContents>
  <ModifyId>editor identifier to exclude</ModifyId>
</NewsItem>
"""


def response_xml(items: str, count: int, code: str = "0") -> bytes:
    return (
        f"<response><header><resultCode>{code}</resultCode></header>"
        f"<body><totalCount>{count}</totalCount>{items}</body></response>"
    ).encode("utf-8")


def with_slots(slots: str) -> bytes:
    return response_xml(ARTICLE.replace("</NewsItem>", slots + "</NewsItem>"), 1)


@pytest.mark.parametrize(("slots", "expected"), [
    ("", (None, None, None)),
    ("<SubTitle1/><SubTitle2>   \n </SubTitle2><SubTitle3><![CDATA[<br>&nbsp;]]></SubTitle3>",
     (None, None, None)),
    ("<SubTitle3> 셋 </SubTitle3><SubTitle1>하나</SubTitle1><SubTitle2>둘</SubTitle2>",
     ("하나", "둘", "셋")),
    ("<SubTitle1>&lt;b&gt;가&lt;/b&gt;</SubTitle1><SubTitle3>나 &amp;amp; 다</SubTitle3>",
     ("가", None, "나 & 다")),
    ("<SubTitle1>앞<b>중<i>간</i></b>뒤<br/>끝</SubTitle1>", ("앞중간뒤 끝", None, None)),
    ("<SubTitle1>앞&amp;<b>copy</b>;뒤</SubTitle1>", ("앞&copy;뒤", None, None)),
    ("<SubTitle1><b>앞&amp;</b>copy;뒤</SubTitle1>", ("앞&copy;뒤", None, None)),
    ("<SubTitle1><![CDATA[A&lt;B 비교]]></SubTitle1>", ("A<B 비교", None, None)),
    ("<SubTitle1><![CDATA[앞<span hidden/>omit</span>뒤]]></SubTitle1>", ("앞뒤", None, None)),
    ("<SubTitle1><![CDATA[앞<span hidden>]]><b>omit</b><![CDATA[</span>뒤]]></SubTitle1>",
     ("앞뒤", None, None)),
    ("<SubTitle1><![CDATA[앞<script/>omit</script><style/>omit</style>뒤]]></SubTitle1>",
     ("앞뒤", None, None)),
    ("<SubTitle1><![CDATA[앞<iframe src='omit'/>omit</iframe>뒤]]></SubTitle1>",
     ("앞뒤", None, None)),
    ("<SubTitle1>앞<script/><style/>뒤</SubTitle1>", ("앞뒤", None, None)),
    ("<SubTitle1><![CDATA[<div>첫  줄</div><p>둘<br>셋</p>]]></SubTitle1>", ("첫 줄 둘 셋", None, None)),
    ("<SubTitle1>가<p>나</p><p>다</p>라</SubTitle1>", ("가 나 다 라", None, None)),
    ("<SubTitle1><![CDATA[1 < 2 &amp;amp; &#xAC00; &nbsp; &gt;]]></SubTitle1>",
     ("1 < 2 &amp; 가 >", None, None)),
    ("<SubTitle1><![CDATA[<img alt='omit'><script>omit</script><style>omit</style>]]></SubTitle1>",
     (None, None, None)),
    ("<SubTitle1><script>omit</script><img src='omit'/>앞<style>omit</style>뒤</SubTitle1>",
     ("앞뒤", None, None)),
    ("<SubTitle1>앞<Image>omit</Image><DataContents>omit</DataContents><Editor>omit</Editor>뒤</SubTitle1>",
     ("앞뒤", None, None)),
    ("<SubTitle1><![CDATA[<span hidden>omit</span><span style='display: none'>omit</span>"
     "<a href='omit'>링크</a>]]></SubTitle1>", ("링크", None, None)),
])
def test_slot_projection_is_identical_across_collectors(
    slots: str, expected: tuple[str | None, ...],
) -> None:
    data = with_slots(slots)
    day = date(2026, 12, 3)
    (single,) = policy_news._records(data)
    (audited,) = policy_news.audited_records(data, policy_news.ResponseAudit())
    _, (forward,), issue = inspect_response(data, day, day)
    assert issue is None and single == audited == forward
    assert tuple(single.payload[f"SubTitle{i}"] for i in (1, 2, 3)) == expected
    assert single.payload["Title"] == "합성 정책 테스트 기사"


def test_subtitles_change_audit_digest_but_not_source_identity() -> None:
    day = date(2026, 12, 3)
    before, (original,), _ = inspect_response(with_slots(""), day, day)
    data = with_slots("<SubTitle2>다름</SubTitle2>")
    after, (changed,), _ = inspect_response(data, day, day)
    assert before["eligible_revision_digest"] != after["eligible_revision_digest"]
    assert after == inspect_response(data, day, day)[0]
    assert original.source_record_id == changed.source_record_id
    assert {k for k in original.payload if original.payload[k] != changed.payload[k]} == {"SubTitle2"}


@pytest.mark.parametrize("slots", [
    "<SubTitle1>가</SubTitle1><SubTitle1>나</SubTitle1>",
    "<SubTitle1><![CDATA[<script>omit]]></SubTitle1>",
    "<SubTitle2><![CDATA[<img src='omit']]></SubTitle2>",
    "<SubTitle1><![CDATA[앞<script/>omit]]></SubTitle1>",
    "<SubTitle2><![CDATA[&lt;img src='omit'&gt;]]></SubTitle2>",
])
def test_ambiguous_slots_never_imply_removal(slots: str) -> None:
    with pytest.raises(policy_news.PolicyNewsError, match="^invalid_subtitle$"):
        list(policy_news._records(with_slots(slots)))


def test_existing_title_projection_and_url_guard() -> None:
    item = ARTICLE.replace("합성 정책 테스트 기사", "  가 &amp;amp;   나  ")
    assert next(policy_news._records(response_xml(item, 1))).payload["Title"] == "가 &amp;   나"
    with pytest.raises(policy_news.PolicyNewsError, match="invalid_article_url"):
        list(policy_news._records(response_xml(item.replace("www.korea.kr", "other.invalid"), 1)))
    with pytest.raises(policy_news.PolicyNewsError, match="^invalid_article_url$"):
        list(policy_news._records(response_xml(item.replace("newsId=123", "serviceKey=omit-key"), 1)))


def test_dotenv_reads_existing_names_without_evaluating_values(tmp_path: Path) -> None:
    config = tmp_path / ".env"
    config.write_text(
        f"NABI_POLICY_NEWS_END_POINT={ENDPOINT}\n"
        "export NABI_POLICY_NEWS_SERVICE_KEY='fake+key%2F=' # local comment\n"
        "OTHER_SETTING=$(echo do-not-run)\n",
        encoding="utf-8",
    )
    settings = policy_news_settings({}, config)
    assert settings.endpoint == ENDPOINT
    assert settings.service_key == "fake+key%2F="
    assert settings.service_key not in repr(settings)
    assert policy_news_settings(
        {"NABI_POLICY_NEWS_SERVICE_KEY": "override"}, config
    ).service_key == "override"


def test_request_is_one_day_with_one_round_of_url_encoding(monkeypatch: pytest.MonkeyPatch) -> None:
    result = response_xml(ARTICLE, 1)

    class Opener:
        def open(self, request: Request, timeout: int) -> BytesIO:
            url = urlsplit(request.full_url)
            assert url.scheme == "https"
            assert url.hostname == "apis.data.go.kr"
            assert url.path.endswith("/policyNewsList2")
            assert parse_qs(url.query) == {
                "startDate": ["20261203"], "endDate": ["20261203"], "serviceKey": ["mock+/="],
            }
            assert timeout > 0
            return BytesIO(result)

    monkeypatch.setattr(policy_news, "build_opener", lambda *handlers: Opener())
    for key in ("mock+/=", "mock%2B%2F%3D"):
        assert policy_news._download(PolicyNewsSettings(ENDPOINT, key), date(2026, 12, 3)) == result


@pytest.mark.parametrize("endpoint", [
    "http://apis.data.go.kr/1371000/policyNewsService2",
    "https://apis.data.go.kr.example.org/1371000/policyNewsService2",
    ENDPOINT + "?serviceKey=must-not-use",
])
def test_key_is_not_sent_to_an_unverified_endpoint(endpoint: str) -> None:
    with pytest.raises(policy_news.PolicyNewsError, match="invalid_endpoint"):
        policy_news._download(PolicyNewsSettings(endpoint, "mock-key"), date(2026, 12, 3))


@pytest.mark.parametrize(("data", "reason"), [
    (response_xml(ARTICLE, 2), "incomplete_response"),
    (response_xml(ARTICLE, 1, "99"), "provider_rejected_request"),
    (response_xml(ARTICLE.replace("<KoglType>1", "<KoglType>4"), 1), "no_eligible_articles"),
    (b"<!DOCTYPE response [<!ENTITY custom 'test'>]><response/>", "xml_doctype_disallowed"),
    (b"<non-closed", "invalid_xml"),
])
def test_unusable_response_is_rejected(data: bytes, reason: str) -> None:
    with pytest.raises(policy_news.PolicyNewsError, match=reason):
        list(policy_news._records(data))


def test_cli_publishes_only_attributed_type_one_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    allowed = ARTICLE.replace("</NewsItem>", """
        <SubTitle1>앞<img src="omit-image" alt="omit-alt"/>뒤</SubTitle1>
        <SubTitle2><![CDATA[<i title='omit-attr'>글</i><style>omit-style</style>]]></SubTitle2>
        <ModifyDate>omit-date</ModifyDate><ContentsStatus>omit-status</ContentsStatus>
        <Editor>omit-editor</Editor></NewsItem>""")
    staging = []
    rename = storage.os.rename

    def inspect_before_publish(src: Path, dst: Path) -> None:
        staging.append(src.read_bytes())
        rename(src, dst)

    monkeypatch.setattr(storage.os, "rename", inspect_before_publish)
    excluded = ARTICLE.replace("<KoglType>1", "<KoglType>4").replace("test-1", "restricted-test")
    calls = []

    def download(settings: PolicyNewsSettings, day: date) -> bytes:
        calls.append(day)
        assert settings.service_key == "fake-cli-key"
        return response_xml(allowed + excluded, 2)

    monkeypatch.setenv("NABI_POLICY_NEWS_END_POINT", ENDPOINT)
    monkeypatch.setenv("NABI_POLICY_NEWS_SERVICE_KEY", "fake-cli-key")
    monkeypatch.setattr(policy_news, "_download", download)
    options = ["--source", "policy-news", "--date", "2026-12-03",
               "--collection-id", "news-test", "--data-dir", str(tmp_path)]
    assert main(options) == 0
    output = capsys.readouterr()
    assert json.loads(output.out)["record_count"] == 1
    (file,) = (tmp_path / "bronze/v1/source=policy-news").rglob("*.jsonl")
    stored = json.loads(file.read_text(encoding="utf-8"))
    assert stored["source_record_id"] == "test-1"
    assert stored["published_at"] is None
    assert stored["event_time"] is None
    payload = json.loads(stored["payload"])
    assert payload["Title"] == "합성 정책 테스트 기사"
    assert payload["KoglType"] == "1"
    assert payload["provider"] == "대한민국 정책브리핑"
    assert "DataContents" not in payload and "ModifyId" not in payload
    assert [payload[f"SubTitle{i}"] for i in (1, 2, 3)] == ["앞뒤", "글", None]
    assert file.read_bytes() in staging
    evidence = b"".join(staging) + (output.out + output.err).encode()
    for marker in (b"omit-", b"to exclude", b"restricted-test", b"fake-cli-key"):
        assert marker not in evidence
    assert not list(tmp_path.rglob("*.tmp"))

    assert main(options) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "already_completed"
    assert calls == [date(2026, 12, 3)]


def test_cli_late_subtitle_failure_discards_staged_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    second = ARTICLE.replace("test-1", "test-2").replace(
        "</NewsItem>", "<SubTitle2><![CDATA[<img src='omit-image']]></SubTitle2></NewsItem>",
    )
    monkeypatch.setenv("NABI_POLICY_NEWS_END_POINT", ENDPOINT)
    monkeypatch.setenv("NABI_POLICY_NEWS_SERVICE_KEY", "synthetic-token")
    monkeypatch.setattr(policy_news, "_download", lambda settings, day: response_xml(ARTICLE + second, 2))
    assert main(["--source", "policy-news", "--date", "2026-12-03",
                 "--collection-id", "bad-second", "--data-dir", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert not captured.out and json.loads(captured.err)["reason"] == "invalid_subtitle"
    for marker in ("omit-image", "to exclude", "synthetic-token"):
        assert marker not in captured.err
    assert not any(p.suffix in {".tmp", ".jsonl", ".json"} for p in tmp_path.rglob("*"))


def test_cli_http_error_reports_only_safe_status_and_leaves_no_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "should-never-appear-in-output"

    class Opener:
        def open(self, request: Request, timeout: int) -> None:
            raise HTTPError(request.full_url, 403, secret, {}, None)

    monkeypatch.setenv("NABI_POLICY_NEWS_END_POINT", ENDPOINT)
    monkeypatch.setenv("NABI_POLICY_NEWS_SERVICE_KEY", secret)
    monkeypatch.setattr(policy_news, "build_opener", lambda *handlers: Opener())
    assert main(["--source", "policy-news", "--date", "2026-12-03",
                 "--collection-id", "failed", "--data-dir", str(tmp_path)]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert json.loads(output.err)["reason"] == "http_403"
    assert secret not in output.err
    assert not list(tmp_path.rglob("*.jsonl"))
    assert not list(tmp_path.rglob("*.json"))
