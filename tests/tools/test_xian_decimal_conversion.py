"""DEX wire conversion preserves exact values rather than host-context rounding."""

from decimal import (
    ROUND_DOWN,
    ROUND_HALF_EVEN,
    ROUND_UP,
    Decimal,
    Inexact,
    Rounded,
    localcontext,
)

import pytest
from xian_py.transaction import normalize_transaction_payload

from intentkit.tools.xian.dex_common import decimal_to_contract_number

EXACT_FRACTION = "1.000000000000000000000000000001"


def test_conversion_preserves_the_final_v2_decimal_digit():
    with localcontext() as context:
        context.prec = 28
        converted = decimal_to_contract_number(Decimal(EXACT_FRACTION))
        assert type(converted) is Decimal
        assert converted == Decimal(EXACT_FRACTION)
        assert normalize_transaction_payload(
            {"kwargs": {"amount": converted}}, vm_profile="xian_vm_v2"
        ) == {"kwargs": {"amount": {"__fixed__": EXACT_FRACTION}}}


@pytest.mark.parametrize("precision", [1, 6, 28, 80])
@pytest.mark.parametrize("rounding", [ROUND_DOWN, ROUND_UP, ROUND_HALF_EVEN])
@pytest.mark.parametrize(
    ("text", "expected_type", "expected_wire"),
    [
        (EXACT_FRACTION, Decimal, {"__fixed__": EXACT_FRACTION}),
        ("0.4000", Decimal, {"__fixed__": "0.4"}),
        (
            "0.000000000000000000000000000001",
            Decimal,
            {"__fixed__": "0.000000000000000000000000000001"},
        ),
        ("123456789012345678901234567890", int, {"__big_int__": "123456789012345678901234567890"}),
        ("400.0000", int, 400),
        ("-3.000", int, -3),
        ("0.0000", int, 0),
        ("-0.0000", int, 0),
    ],
)
def test_conversion_and_current_v2_encoder_ignore_host_rounding_context(
    precision,
    rounding,
    text,
    expected_type,
    expected_wire,
):
    value = Decimal(text)
    with localcontext() as context:
        context.prec = precision
        context.rounding = rounding
        context.Emin = -2
        context.Emax = 2
        context.traps[Inexact] = True
        context.traps[Rounded] = True
        context.clear_flags()
        converted = decimal_to_contract_number(value)
        assert type(converted) is expected_type
        assert converted == value
        assert normalize_transaction_payload(
            {"kwargs": {"amount": converted}}, vm_profile="xian_vm_v2"
        ) == {"kwargs": {"amount": expected_wire}}
        assert not any(context.flags.values())


@pytest.mark.asyncio
@pytest.mark.parametrize("pair_id", [0, 5, 11])
@pytest.mark.parametrize("reserve", ["reserve0", "reserve1"])
async def test_sdk_state_query_bytes_match_integer_and_canonical_string_keys(
    monkeypatch,
    pair_id,
    reserve,
):
    from xian_py import XianAsync, transaction

    recorded = []

    async def record_request(node_url, path, **kwargs):
        recorded.append(path.encode("utf-8"))
        return {"result": {"response": {"value": None}}}

    monkeypatch.setattr(transaction, "abci_query_async", record_request)
    async with XianAsync("http://127.0.0.1:26657", "xian-localnet-1") as client:
        assert await client.get_state("con_pairs", "pairs", pair_id, reserve) is None
        assert await client.get_state("con_pairs", "pairs", str(pair_id), reserve) is None
    expected = f"/get/con_pairs.pairs:{pair_id}:{reserve}".encode("utf-8")
    assert recorded == [expected, expected]
