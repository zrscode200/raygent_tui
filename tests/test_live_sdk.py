from __future__ import annotations

import unittest
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import patch

from raygent_tui.live_sdk import (
    LiveSDKLaunchConfig,
    ProviderLoadError,
    create_live_sdk_session,
)


@dataclass(frozen=True)
class FakeGoalRuntimeOptions:
    install_on_create: bool = False


class LiveSDKLaunchTests(unittest.TestCase):
    def test_live_launch_does_not_attach_goal_runtime_by_default(self) -> None:
        captured_kwargs: dict[str, object] = {}
        attached = object()

        def fake_create_raygent_sdk_session(**kwargs: object) -> object:
            captured_kwargs.update(kwargs)
            return attached

        with (
            patch("raygent_tui.live_sdk.load_provider", return_value=object()),
            patch(
                "raygent_tui.live_sdk.create_raygent_sdk_session",
                side_effect=fake_create_raygent_sdk_session,
            ),
            patch(
                "raygent_tui.live_sdk._goal_runtime_options",
                side_effect=AssertionError("goal runtime should stay disabled"),
            ),
        ):
            result = create_live_sdk_session(
                LiveSDKLaunchConfig(
                    provider="fake_provider:build",
                    model="demo-model",
                    prompt="hello",
                    cwd="/repo",
                    session_id="live-session",
                )
            )

        self.assertIs(result, attached)
        self.assertNotIn("goal_runtime_options", captured_kwargs)
        self.assertEqual(
            captured_kwargs["runtime_metadata"]["goal_runtime"],
            "disabled",
        )
        self.assertFalse(
            captured_kwargs["runtime_metadata"]["goal_runtime_install_on_create"]
        )

    def test_goal_runtime_install_metadata_is_false_when_attach_disabled(self) -> None:
        captured_kwargs: dict[str, object] = {}
        attached = object()

        def fake_create_raygent_sdk_session(**kwargs: object) -> object:
            captured_kwargs.update(kwargs)
            return attached

        with (
            patch("raygent_tui.live_sdk.load_provider", return_value=object()),
            patch(
                "raygent_tui.live_sdk.create_raygent_sdk_session",
                side_effect=fake_create_raygent_sdk_session,
            ),
            patch(
                "raygent_tui.live_sdk._goal_runtime_options",
                side_effect=AssertionError("goal runtime should stay disabled"),
            ),
        ):
            result = create_live_sdk_session(
                LiveSDKLaunchConfig(
                    provider="fake_provider:build",
                    model="demo-model",
                    prompt="hello",
                    goal_runtime_install_on_create=True,
                )
            )

        self.assertIs(result, attached)
        self.assertNotIn("goal_runtime_options", captured_kwargs)
        self.assertFalse(
            captured_kwargs["runtime_metadata"]["goal_runtime_install_on_create"]
        )

    def test_live_launch_passes_goal_runtime_options_when_enabled(self) -> None:
        captured_kwargs: dict[str, object] = {}
        attached = object()

        def fake_create_raygent_sdk_session(**kwargs: object) -> object:
            captured_kwargs.update(kwargs)
            return attached

        with (
            patch("raygent_tui.live_sdk.load_provider", return_value=object()),
            patch(
                "raygent_tui.live_sdk.create_raygent_sdk_session",
                side_effect=fake_create_raygent_sdk_session,
            ),
            patch(
                "raygent_tui.live_sdk.import_module",
                return_value=SimpleNamespace(
                    RaygentGoalRuntimeOptions=FakeGoalRuntimeOptions
                ),
            ),
        ):
            result = create_live_sdk_session(
                LiveSDKLaunchConfig(
                    provider="fake_provider:build",
                    model="demo-model",
                    prompt="hello",
                    cwd="/repo",
                    enable_goal_runtime=True,
                    goal_runtime_install_on_create=True,
                )
            )

        self.assertIs(result, attached)
        options = captured_kwargs["goal_runtime_options"]
        self.assertIsInstance(options, FakeGoalRuntimeOptions)
        self.assertTrue(options.install_on_create)
        self.assertEqual(
            captured_kwargs["runtime_metadata"]["goal_runtime"],
            "enabled",
        )
        self.assertTrue(
            captured_kwargs["runtime_metadata"]["goal_runtime_install_on_create"]
        )

    def test_live_launch_reports_missing_goal_runtime_sdk_symbol(self) -> None:
        with (
            patch("raygent_tui.live_sdk.load_provider", return_value=object()),
            patch(
                "raygent_tui.live_sdk.import_module",
                return_value=SimpleNamespace(),
            ),
        ):
            with self.assertRaisesRegex(
                ProviderLoadError,
                "RaygentGoalRuntimeOptions",
            ):
                create_live_sdk_session(
                    LiveSDKLaunchConfig(
                        provider="fake_provider:build",
                        model="demo-model",
                        prompt="hello",
                        enable_goal_runtime=True,
                    )
                )


if __name__ == "__main__":
    unittest.main()
