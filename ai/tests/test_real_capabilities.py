import asyncio
import json

import pytest

from ai.contract import ContractError, DIMENSION, make_item, model_for
from ai.service import EmbeddingService


def test_cuda_real_capabilities_are_separated_by_source():
    model = model_for("cuda")
    service = EmbeddingService(
        model, "fixture-default", loader=lambda _: lambda texts: [[1.0] + [0.0] * (DIMENSION - 1) for _ in texts],
        real_document_token="fixture-news", real_query_token="fixture-query", real_profile_token="fixture-profile",
    )
    item = make_item(model, "real", "a" * 64, "b" * 64, "Fixture")
    sources = (
        ("fixture-news", "policy-news", "title"),
        ("fixture-query", "query", "query"),
        ("fixture-profile", "bok-2020-product-profile", "description"),
    )

    async def check():
        await service.start()
        for token, source, field in sources:
            body = json.dumps({
                **model.identity(), "dataset": "real", "source": source,
                "items": [{**item.link(), field: item.text}],
            }).encode()
            access = service.authorize(f"Bearer {token}")
            assert (await service.embed(body, real_preview=access))["results"][0]["status"] == "embedded"
            for unauthorized in ("fixture-default", *(peer for peer, _, _ in sources if peer != token)):
                with pytest.raises(ContractError, match="forbidden"):
                    await service.embed(body, real_preview=service.authorize(f"Bearer {unauthorized}"))

    asyncio.run(check())


@pytest.mark.parametrize("token_option", ["real_query_token", "real_profile_token"])
def test_new_real_capabilities_reject_mock_mode_and_reused_token(token_option):
    with pytest.raises(ValueError):
        EmbeddingService(model_for("mock"), "fixture-default", **{token_option: "fixture-special"})
    with pytest.raises(ValueError):
        EmbeddingService(model_for("cuda"), "fixture-default", **{token_option: "fixture-default"})
