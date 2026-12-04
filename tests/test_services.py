"""Tests for the send_parcel and cancel_waybill actions."""

from unittest.mock import patch

import pytest

from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, Unauthorized

from custom_components.nova_poshta.const import DOMAIN, PACKAGING

from . import add_entry

COORDINATOR = "custom_components.nova_poshta.coordinator.NovaPoshtaCoordinator"

SEND = {
    "from_city": "Харків",
    "from_branch": "17",
    "to_city": "Київ",
    "to_branch": "222",
    "recipient_name": "Shevchenko Taras",
    "recipient_phone": "+38 050 000 0002",
    "weight": 0.5,
    "declared_value": 200,
    "description": "Books",
}


class FakeApi:
    """Answer each (model, method) like Nova Poshta, and remember every call."""

    def __init__(self, recipient_contacts: list[dict]) -> None:
        self.calls: list[tuple[str, str, dict]] = []
        self.answers = {
            ("Counterparty", "getCounterparties"): lambda p: [
                {"Ref": p["CounterpartyProperty"].lower()}
            ],
            ("Counterparty", "getCounterpartyContactPersons"): lambda p: (
                [{"Ref": "sender-contact", "Phones": "380500000001"}]
                if p["Ref"] == "sender"
                else recipient_contacts
            ),
            ("ContactPerson", "save"): lambda p: [{"Ref": "new-contact"}],
            ("Address", "getCities"): lambda p: [
                {"Ref": f"city-{p['FindByString']}", "Description": p["FindByString"]}
            ],
            ("Address", "getWarehouses"): lambda p: [
                {"Ref": f"branch-{p['WarehouseId']}"}
            ],
            ("InternetDocument", "save"): lambda p: [
                {
                    "Ref": "waybill",
                    "IntDocNumber": "20450000000003",
                    "CostOnSite": 70,
                    "EstimatedDeliveryDate": "06.12.2026",
                }
            ],
            ("InternetDocument", "getDocumentList"): lambda p: [
                {"Ref": "waybill", "IntDocNumber": "20450000000003"}
            ],
            ("InternetDocument", "delete"): lambda p: [{"Ref": "waybill"}],
            ("Common", "getPackList"): lambda p: [
                {"Ref": "other-pack", "Description": "Something else"},
                {
                    "Ref": "flat-box",
                    "Description": PACKAGING["box_0_5_flat"],
                    "Length": "240.0",
                    "Width": "170.0",
                    "Height": "49.0",
                },
            ],
        }

    async def __call__(self, model: str, method: str, properties: dict) -> list:
        self.calls.append((model, method, properties))
        return self.answers[(model, method)](properties)

    def sent(self, model: str, method: str) -> list[dict]:
        return [p for m, n, p in self.calls if (m, n) == (model, method)]


async def _setup(hass: HomeAssistant, api: FakeApi) -> None:
    add_entry(hass)
    await hass.config_entries.async_setup(
        next(iter(hass.config_entries.async_entries(DOMAIN))).entry_id
    )
    await hass.async_block_till_done()


async def test_send_saves_a_new_contact_then_the_waybill(
    hass: HomeAssistant, mock_api
) -> None:
    """A new recipient becomes a contact; the waybill uses branch refs."""
    api = FakeApi(recipient_contacts=[])
    with patch(f"{COORDINATOR}.async_call", side_effect=api.__call__):
        await _setup(hass, api)
        response = await hass.services.async_call(
            DOMAIN, "send_parcel", SEND, blocking=True, return_response=True
        )

    assert response == {
        "number": "20450000000003",
        "cost": 70,
        "expected": "06.12.2026",
        "new_contact": True,
    }
    assert api.sent("ContactPerson", "save") == [
        {
            "CounterpartyRef": "recipient",
            "LastName": "Shevchenko",
            "FirstName": "Taras",
            "Phone": "380500000002",
        }
    ]
    waybill = api.sent("InternetDocument", "save")[0]
    assert {
        k: waybill[k]
        for k in (
            "CitySender",
            "SenderAddress",
            "CityRecipient",
            "RecipientAddress",
            "ContactRecipient",
            "RecipientsPhone",
            "SendersPhone",
            "Weight",
            "Cost",
        )
    } == {
        "CitySender": "city-Харків",
        "SenderAddress": "branch-17",
        "CityRecipient": "city-Київ",
        "RecipientAddress": "branch-222",
        "ContactRecipient": "new-contact",
        "RecipientsPhone": "380500000002",
        "SendersPhone": "380500000001",
        "Weight": "0.5",
        "Cost": "200",
    }


async def test_send_reuses_a_saved_contact(hass: HomeAssistant, mock_api) -> None:
    """A recipient already saved with that phone is not saved again."""
    api = FakeApi(recipient_contacts=[{"Ref": "known", "Phones": "380500000002"}])
    with patch(f"{COORDINATOR}.async_call", side_effect=api.__call__):
        await _setup(hass, api)
        response = await hass.services.async_call(
            DOMAIN, "send_parcel", SEND, blocking=True, return_response=True
        )

    assert response["new_contact"] is False
    assert api.sent("ContactPerson", "save") == []
    assert api.sent("InternetDocument", "save")[0]["ContactRecipient"] == "known"


async def test_cancel_deletes_by_number(hass: HomeAssistant, mock_api) -> None:
    """The number is looked up among the account's waybills, then deleted."""
    api = FakeApi(recipient_contacts=[])
    with patch(f"{COORDINATOR}.async_call", side_effect=api.__call__):
        await _setup(hass, api)
        await hass.services.async_call(
            DOMAIN, "cancel_waybill", {"number": "20450000000003"}, blocking=True
        )
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                DOMAIN, "cancel_waybill", {"number": "20450000000009"}, blocking=True
            )

    assert api.sent("InternetDocument", "delete") == [{"DocumentRefs": "waybill"}]


async def test_only_admins_may_send(
    hass: HomeAssistant, mock_api, hass_read_only_user
) -> None:
    """Creating waybills is refused to a non-admin user."""
    api = FakeApi(recipient_contacts=[])
    with patch(f"{COORDINATOR}.async_call", side_effect=api.__call__):
        await _setup(hass, api)
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN,
                "send_parcel",
                SEND,
                blocking=True,
                return_response=True,
                context=Context(user_id=hass_read_only_user.id),
            )

    assert api.calls == []


async def test_packaging_describes_one_seat_in_that_box(
    hass: HomeAssistant, mock_api
) -> None:
    """The box's own size, in centimetres, is the seat's size."""
    api = FakeApi(recipient_contacts=[])
    with patch(f"{COORDINATOR}.async_call", side_effect=api.__call__):
        await _setup(hass, api)
        await hass.services.async_call(
            DOMAIN,
            "send_parcel",
            {**SEND, "packaging": "box_0_5_flat"},
            blocking=True,
            return_response=True,
        )
        await hass.services.async_call(
            DOMAIN, "send_parcel", SEND, blocking=True, return_response=True
        )

    packed, unpacked = api.sent("InternetDocument", "save")
    assert packed["OptionsSeat"] == [
        {
            "weight": "0.5",
            "volumetricLength": "24",
            "volumetricWidth": "17",
            "volumetricHeight": "4.9",
            "volumetricVolume": "0.0020",
            "packRef": "flat-box",
        }
    ]
    assert "OptionsSeat" not in unpacked
