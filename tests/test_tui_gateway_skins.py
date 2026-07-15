from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from tui_gateway.server import GatewayServer, ready_event
from tui_gateway.skins import SKIN_SELECTIONS, SkinService, detect_light_background


class SkinServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def service(self, **env: str) -> SkinService:
        return SkinService(
            self.root / "workspace",
            env=env,
            state_dir=self.root / "state",
        )

    def test_catalog_is_curated_and_auto_resolves_from_background(self) -> None:
        dark = self.service(RAYGENT_TUI_LIGHT="0").get()
        light = self.service(RAYGENT_TUI_LIGHT="1").get()

        self.assertEqual([item["id"] for item in dark["choices"]], list(SKIN_SELECTIONS))
        self.assertEqual(dark["skin"]["selection"], "auto")
        self.assertEqual(dark["skin"]["id"], "raygent_dark")
        self.assertEqual(dark["skin"]["variant"], "dark")
        self.assertEqual(light["skin"]["id"], "raygent_light")
        self.assertEqual(light["skin"]["variant"], "light")
        self.assertEqual(set(dark["skin"]["glyphs"]), {
            "disclosureClosed",
            "disclosureOpen",
            "focus",
            "product",
        })

    def test_selector_persists_atomically_outside_workspace(self) -> None:
        service = self.service(RAYGENT_TUI_LIGHT="0")
        response = service.set_selection("iris")

        state_path = self.root / "state" / "skin-selection.json"
        self.assertEqual(response["value"], "iris")
        self.assertEqual(json.loads(state_path.read_text()), {"selection": "iris", "version": 1})
        self.assertFalse((self.root / "workspace").exists())
        self.assertEqual(self.service(RAYGENT_TUI_LIGHT="0").get()["value"], "iris")
        self.assertEqual(list((self.root / "state").glob("*.tmp")), [])

    def test_invalid_or_old_state_fails_safely_to_auto_without_rewrite(self) -> None:
        state = self.root / "state"
        state.mkdir()
        path = state / "skin-selection.json"
        path.write_text('{"version":0,"selection":"dark"}\n')

        response = self.service(RAYGENT_TUI_LIGHT="0").get()

        self.assertEqual(response["value"], "auto")
        self.assertIn("invalid", response["skin"]["warning"])
        self.assertEqual(path.read_text(), '{"version":0,"selection":"dark"}\n')

    def test_profile_accent_tracks_curated_preset(self) -> None:
        service = self.service(RAYGENT_TUI_LIGHT="0")
        service.set_selection("profile")
        minimal = service.descriptor()
        developer = service.set_preset("developer")
        full_agent = service.set_preset("full_agent")

        self.assertEqual(minimal["colors"]["accent"], "#B8C0CC")
        self.assertEqual(developer["colors"]["accent"], "#E5B85C")
        self.assertEqual(full_agent["colors"]["accent"], "#C49AF2")
        self.assertEqual(full_agent["profile_preset"], "full_agent")

    def test_non_profile_selection_does_not_emit_preset_resolution(self) -> None:
        service = self.service(RAYGENT_TUI_LIGHT="0")
        service.set_selection("raygent_dark")
        self.assertIsNone(service.set_preset("developer"))

    def test_background_detection_precedence_matches_frontend_bootstrap(self) -> None:
        self.assertTrue(detect_light_background({"RAYGENT_TUI_LIGHT": "1", "COLORFGBG": "0;0"}))
        self.assertFalse(detect_light_background({"RAYGENT_TUI_LIGHT": "0", "COLORFGBG": "0;15"}))
        self.assertTrue(detect_light_background({"RAYGENT_TUI_BACKGROUND": "#ffffff"}))
        self.assertFalse(detect_light_background({"RAYGENT_TUI_BACKGROUND": "#111111"}))

    def test_unknown_selection_is_rejected_without_changing_state(self) -> None:
        service = self.service(RAYGENT_TUI_LIGHT="0")
        service.set_selection("iris")
        with self.assertRaisesRegex(ValueError, "skin must be one of"):
            service.set_selection("legacy-dark")
        self.assertEqual(service.get()["value"], "iris")

    def test_full_catalog_matrix_preserves_accessible_semantics(self) -> None:
        expected_color_keys: set[str] | None = None

        for light in (False, True):
            for truecolor in (False, True):
                env = {
                    "RAYGENT_TUI_LIGHT": "1" if light else "0",
                    "COLORTERM": "truecolor" if truecolor else "",
                }
                service = self.service(**env)
                service.set_preset("developer")

                for selection in SKIN_SELECTIONS:
                    with self.subTest(light=light, selection=selection, truecolor=truecolor):
                        skin = service.set_selection(selection)["skin"]
                        colors = skin["colors"]

                        if expected_color_keys is None:
                            expected_color_keys = set(colors)

                        self.assertEqual(set(colors), expected_color_keys)
                        self.assertEqual(skin["schema_version"], 1)
                        self.assertEqual(skin["selection"], selection)
                        self.assertEqual(skin["color_mode"], "truecolor" if truecolor else "ansi256")
                        self.assertIn(skin["variant"], {"dark", "light"})
                        self.assertTrue(all(isinstance(value, str) and value for value in colors.values()))
                        self.assertNotEqual(colors["text"], colors["muted"])
                        self.assertNotEqual(colors["ok"], colors["error"])
                        self.assertNotEqual(colors["selectionBg"], colors["completionBg"])
                        self.assertEqual(skin["glyphs"]["focus"], "▌")

                        if selection == "profile":
                            self.assertEqual(skin["profile_preset"], "developer")


class _Info:
    def __init__(self, preset: str) -> None:
        self._preset = preset

    def payload(self) -> dict[str, Any]:
        return {"runtime_profile": {"preset": self._preset}}


class _SessionManager:
    has_active_session = False

    def __init__(self) -> None:
        self.preset = "developer"

    def create_session(self, _params: object) -> SimpleNamespace:
        return SimpleNamespace(
            catalog_warnings=(),
            info=_Info(self.preset),
            session_id="session-1",
        )

    def activate(self, _params: object) -> dict[str, Any]:
        return {"info": _Info(self.preset).payload(), "session_id": "session-1"}

    def resume(self, _params: object) -> dict[str, Any]:
        return {"info": _Info(self.preset).payload(), "session_id": "session-1"}


class GatewaySkinTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.service = SkinService(
            root / "workspace",
            env={"RAYGENT_TUI_LIGHT": "0"},
            state_dir=root / "state",
        )
        self.events: list[dict[str, Any]] = []
        self.manager = _SessionManager()
        self.server = GatewayServer(
            event_sink=self.events.append,
            session_manager=self.manager,  # type: ignore[arg-type]
            skin_service=self.service,
        )

    def tearDown(self) -> None:
        self.server.close()
        self.temp.cleanup()

    def test_ready_frame_contains_typed_resolved_skin(self) -> None:
        event = ready_event(skin_service=self.service)
        skin = event["params"]["payload"]["skin"]
        self.assertEqual(skin["schema_version"], 1)
        self.assertEqual(skin["selection"], "auto")
        self.assertEqual(skin["id"], "raygent_dark")
        self.assertIn("selectionBg", skin["colors"])

    def test_config_set_persists_and_emits_authoritative_descriptor(self) -> None:
        response = self.server.dispatch(
            {"jsonrpc": "2.0", "method": "config.set", "params": {"key": "skin", "value": "iris"}, "id": 1}
        )

        self.assertEqual(response["result"]["value"], "iris")
        self.assertEqual(response["result"]["skin"]["id"], "iris")
        self.assertEqual(self.events[-1]["params"]["type"], "skin.changed")
        self.assertEqual(self.events[-1]["params"]["payload"], response["result"]["skin"])

    def test_profile_skin_re_resolves_on_session_transitions(self) -> None:
        self.service.set_selection("profile")
        self.server.ready_event()

        self.server.dispatch({"jsonrpc": "2.0", "method": "session.create", "params": {}, "id": 1})
        changed = [event for event in self.events if event["params"]["type"] == "skin.changed"]
        self.assertEqual(changed[-1]["params"]["payload"]["profile_preset"], "developer")
        self.assertEqual(changed[-1]["params"]["session_id"], "session-1")

        self.manager.preset = "full_agent"
        self.server.dispatch(
            {"jsonrpc": "2.0", "method": "session.activate", "params": {"session_id": "session-1"}, "id": 2}
        )
        self.assertEqual(self.events[-1]["params"]["payload"]["profile_preset"], "full_agent")


if __name__ == "__main__":
    unittest.main()
