import hashlib
import os
import ssl
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from xml.etree import ElementTree as ET

from .config import PolicyNewsSettings, policy_news_settings
from .models import SourceRecord
from .policy_subtitles import subtitles


HOST = "apis.data.go.kr"
SERVICE_PATH = "/1371000/policyNewsService2"
LIST_PATH = f"{SERVICE_PATH}/policyNewsList2"
MAX_RESPONSE_BYTES = 10 * 1024 * 1024


class PolicyNewsError(RuntimeError):
    """A diagnostic code that can be logged without including an upstream response."""


class IncompleteResponse(PolicyNewsError):
    def __init__(self, declared_count: int, returned_count: int) -> None:
        super().__init__("incomplete_response")
        self.declared_count = declared_count
        self.returned_count = returned_count


@dataclass
class ResponseAudit:
    http_status: int | None = None
    response_sha256: str | None = None
    declared_count: int | None = None
    returned_count: int | None = None
    rights_filtered_count: int | None = None
    deduplicated_count: int | None = None
    bronze_published_count: int | None = 0
    bronze_collection_count: int | None = None
    bronze_status: str = "not_attempted"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


class _NoDoctype(ET.TreeBuilder):
    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise PolicyNewsError("xml_doctype_disallowed")


def _download(
    settings: PolicyNewsSettings, day: date, end_day: date | None = None, *,
    audit: ResponseAudit | None = None, opener=None,
) -> bytes:
    endpoint = urlsplit(settings.endpoint)
    if (
        endpoint.scheme != "https"
        or endpoint.netloc != HOST
        or endpoint.path.rstrip("/") not in {SERVICE_PATH, LIST_PATH}
        or endpoint.query
        or endpoint.fragment
    ):
        raise PolicyNewsError("invalid_endpoint")

    end = end_day or day
    if end < day:
        raise PolicyNewsError("invalid_date_range")
    query = urlencode({
        "serviceKey": unquote(settings.service_key),
        "startDate": day.strftime("%Y%m%d"),
        "endDate": end.strftime("%Y%m%d"),
    })
    request = Request(f"https://{HOST}{LIST_PATH}?{query}", headers={"Accept": "application/xml"})
    try:
        if opener is None:
            opener = build_opener(ProxyHandler({}), _NoRedirect())
        with opener.open(request, timeout=20) as response:
            if audit is not None:
                audit.http_status = response.status
            data = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        if audit is not None:
            audit.http_status = error.code
        error.close()
        raise PolicyNewsError(f"http_{error.code}") from None
    except URLError as error:
        if isinstance(error.reason, ssl.SSLCertVerificationError):
            raise PolicyNewsError("tls_certificate_verification_failed") from None
        raise PolicyNewsError("network_error") from None
    except OSError:
        raise PolicyNewsError("network_error") from None

    if len(data) > MAX_RESPONSE_BYTES:
        raise PolicyNewsError("response_too_large")
    if audit is not None:
        audit.response_sha256 = hashlib.sha256(data).hexdigest()
    return data


def _response_items(data: bytes, audit: ResponseAudit | None = None) -> list[ET.Element]:
    try:
        root = ET.fromstring(data, parser=ET.XMLParser(target=_NoDoctype()))
    except ET.ParseError:
        raise PolicyNewsError("invalid_xml") from None

    result_code = root.findtext("./header/resultCode") or root.findtext(".//returnReasonCode", "")
    if result_code.strip() not in {"0", "00"}:
        # The provider's free-text message can echo request data.
        raise PolicyNewsError("provider_rejected_request")

    body = root.find("./body")
    if body is None:
        raise PolicyNewsError("missing_response_body")
    items = body.findall("NewsItem")
    if audit is not None:
        audit.returned_count = len(items)
    count = body.findtext("totalCount", "").strip()
    if not count.isascii() or not count.isdecimal() or len(count) > 8:
        raise PolicyNewsError("invalid_total_count")
    declared = int(count)
    if audit is not None:
        audit.declared_count = declared
    if declared != len(items):
        raise IncompleteResponse(declared, len(items))
    return items


def _eligible_records(items: list[ET.Element]) -> Iterator[SourceRecord]:
    for item in items:
        if item.findtext("KoglType", "").strip() != "1":
            continue
        metadata = {
            name: item.findtext(name, "").strip() or None
            for name in ("NewsItemId", "Title", "OriginalUrl", "ApproveDate", "MinisterCode")
        }
        item_id = metadata["NewsItemId"]
        source_url = metadata["OriginalUrl"]
        if not item_id or not metadata["Title"] or not source_url:
            raise PolicyNewsError("missing_article_metadata")
        link = urlsplit(source_url)
        if (
            link.scheme not in {"https", "http"}
            or link.netloc not in {"www.korea.kr", "korea.kr"}
            or any(key.casefold() == "servicekey" for key, _ in parse_qsl(link.query))
        ):
            raise PolicyNewsError("invalid_article_url")
        try:
            slots = subtitles(item)
        except (ValueError, AssertionError, RecursionError, OverflowError):
            # Convert parser errors to a stable diagnostic without upstream text or attributes.
            raise PolicyNewsError("invalid_subtitle") from None
        yield SourceRecord(
            record_type="news",
            source_record_id=item_id,
            target_region="KR",
            payload={**metadata, "KoglType": "1", "provider": "대한민국 정책브리핑", **slots},
        )


def _records(data: bytes) -> Iterator[SourceRecord]:
    records = _eligible_records(_response_items(data))
    first = next(records, None)
    if first is None:
        raise PolicyNewsError("no_eligible_articles")
    yield first
    yield from records


def audited_records(data: bytes, audit: ResponseAudit) -> list[SourceRecord]:
    """Keep verified empty and filtered responses distinguishable for an audited run."""
    audit.response_sha256 = hashlib.sha256(data).hexdigest()
    records = list(_eligible_records(_response_items(data, audit)))
    audit.rights_filtered_count = len(records)
    audit.deduplicated_count = len({row.source_record_id for row in records})
    return records


class PolicyNewsCollector:
    source = "policy-news"

    def __init__(self, day: date) -> None:
        self.day = day

    def collect(self) -> Iterator[SourceRecord]:
        settings = policy_news_settings(os.environ)
        yield from _records(_download(settings, self.day))
