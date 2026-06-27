from __future__ import annotations

import unittest

from raygent_tui.profiles import (
    PROVIDER_PROFILES,
    RaygentRuntimeProfile,
    provider_profile_choices,
    resolve_model_for_profile,
    resolve_provider_for_profile,
)


class RuntimeProfileTests(unittest.TestCase):
    def test_custom_profile_requires_explicit_model(self) -> None:
        with self.assertRaisesRegex(ValueError, "--model is required"):
            resolve_model_for_profile("custom", None)

    def test_deepseek_profile_supplies_default_model(self) -> None:
        self.assertEqual(
            resolve_model_for_profile("deepseek", None),
            "deepseek-v4-flash",
        )
        self.assertEqual(
            resolve_model_for_profile("deepseek", "deepseek-chat"),
            "deepseek-chat",
        )

    def test_deepseek_profile_lists_flash_and_pro_models(self) -> None:
        self.assertEqual(
            PROVIDER_PROFILES["deepseek"].models,
            ("deepseek-v4-flash", "deepseek-v4-pro"),
        )

    def test_openai_and_anthropic_profiles_supply_default_models(self) -> None:
        self.assertEqual(resolve_model_for_profile("openai", None), "gpt-5.5")
        self.assertEqual(
            resolve_model_for_profile("anthropic", None),
            "claude-sonnet-4-6",
        )

    def test_provider_profiles_supply_default_providers(self) -> None:
        self.assertEqual(
            resolve_provider_for_profile("deepseek", None),
            "raygent_tui.providers.deepseek:build_provider",
        )
        self.assertEqual(
            resolve_provider_for_profile("openai", None),
            "raygent_tui.providers.openai:build_provider",
        )
        self.assertEqual(
            resolve_provider_for_profile("anthropic", None),
            "raygent_tui.providers.anthropic:build_provider",
        )

    def test_explicit_provider_overrides_profile_default_provider(self) -> None:
        self.assertEqual(
            resolve_provider_for_profile("deepseek", "my_provider:build_provider"),
            "my_provider:build_provider",
        )

    def test_custom_profile_requires_explicit_provider(self) -> None:
        with self.assertRaisesRegex(ValueError, "--provider is required"):
            resolve_provider_for_profile("custom", None)

    def test_runtime_profile_metadata_describes_operator_wiring(self) -> None:
        profile = RaygentRuntimeProfile(
            provider_import="my_deepseek:build_provider",
            provider_profile="deepseek",
            model="deepseek-v4-flash",
            prompt="Inspect this project",
            cwd="/repo",
            context="project",
            tools="project",
            permission_mode="plan",
        )

        metadata = profile.runtime_metadata()

        self.assertEqual(metadata["provider_profile"], "DeepSeek")
        self.assertEqual(metadata["provider_profile_id"], "deepseek")
        self.assertEqual(metadata["provider_import"], "my_deepseek:build_provider")
        self.assertEqual(metadata["credential_hint"], "DEEPSEEK_API_KEY")
        self.assertEqual(metadata["model"], "deepseek-v4-flash")
        self.assertEqual(metadata["tools"], "project")
        self.assertEqual(metadata["context"], "project")
        self.assertEqual(metadata["permissions"], "mode=plan; modal handler")
        self.assertEqual(metadata["memory"], "not configured")
        self.assertEqual(metadata["coordinator"], "not configured")
        self.assertEqual(
            metadata["config_style"],
            "RaygentFactoryConfig grouped options",
        )

    def test_provider_profile_choices_are_stable(self) -> None:
        self.assertEqual(
            provider_profile_choices(),
            ("custom", "deepseek", "openai", "anthropic"),
        )


if __name__ == "__main__":
    unittest.main()
