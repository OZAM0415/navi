import json
from datetime import date
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

import pytest

from nabi_collector import policy_news
from nabi_collector.__main__ import main
from nabi_collector.config import PolicyNewsSettings, policy_news_settings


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
    allowed = ARTICLE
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
    assert json.loads(capsys.readouterr().out)["record_count"] == 1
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

    assert main(options) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "already_completed"
    assert calls == [date(2026, 12, 3)]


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
