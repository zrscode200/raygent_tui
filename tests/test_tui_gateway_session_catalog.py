"""RTUIH-014A workspace session catalog tests."""

from __future__ import annotations

import json
import multiprocessing
import os
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tui_gateway.session_catalog import (
    CATALOG_SCHEMA_VERSION,
    SessionCatalogError,
    SessionCatalogStore,
    catalog_path_for_workspace,
    new_catalog_record,
    record_from_json_dict,
    to_json_dict,
    workspace_profile_fingerprint,
)
from tui_gateway.state_paths import session_catalog_path


def _process_catalog_upsert(
    workspace_root: str,
    catalog_path: str,
    start: multiprocessing.synchronize.Event,
    session_id: str,
) -> None:
    store = SessionCatalogStore(workspace_root, catalog_path=catalog_path)
    original_write = store._write_all

    def delayed_write(records: tuple[object, ...]) -> None:
        time.sleep(0.1)
        original_write(records)  # type: ignore[arg-type]

    store._write_all = delayed_write  # type: ignore[method-assign]
    if not start.wait(timeout=5.0):
        raise RuntimeError("catalog process start was not released")
    result = store.upsert(new_catalog_record(session_id=session_id))
    if not result.ok:
        raise RuntimeError(f"catalog process upsert failed: {result.warnings}")


class SessionCatalogStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._state_tmp = tempfile.TemporaryDirectory()
        self._env_patch = patch.dict(os.environ, {"RAYGENT_STATE_DIR": self._state_tmp.name})
        self._env_patch.start()

    def tearDown(self) -> None:
        self._env_patch.stop()
        self._state_tmp.cleanup()

    def test_catalog_path_defaults_to_state_root_and_rejects_workspace_output(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            expected = session_catalog_path(root)

            self.assertEqual(catalog_path_for_workspace(root), expected)
            outside = Path(self._state_tmp.name) / "explicit-catalog.json"
            self.assertEqual(
                catalog_path_for_workspace(root, catalog_path=outside),
                outside.resolve(),
            )
            with self.assertRaisesRegex(SessionCatalogError, "outside the workspace"):
                catalog_path_for_workspace(root, catalog_path=root / ".state" / "catalog.json")

    def test_record_round_trips_through_schema_file(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            store = SessionCatalogStore(root)
            record = new_catalog_record(
                session_id="session-1",
                created_at=10.0,
                last_active_at=12.0,
                message_count=3,
                model="deepseek-v4-flash",
                provider_profile="deepseek",
                runtime_profile={
                    "preset": "long_running_task",
                    "tools": "none",
                },
                workspace_profile={
                    "config_present": True,
                    "name": "Clean Space",
                    "session_defaults": {"provider_profile": "deepseek"},
                },
                title="Plan cleanup",
            )

            result = store.upsert(record)

            self.assertTrue(result.ok)
            raw_payload = json.loads(session_catalog_path(root).read_text(encoding="utf-8"))
            self.assertEqual(raw_payload["schema_version"], CATALOG_SCHEMA_VERSION)
            self.assertEqual(raw_payload["sessions"][0]["creation_snapshot_version"], 1)
            [loaded] = store.list_records().records
            self.assertEqual(loaded.session_id, "session-1")
            self.assertEqual(loaded.creation_snapshot_version, 1)
            self.assertEqual(loaded.model, "deepseek-v4-flash")
            self.assertEqual(loaded.provider_profile, "deepseek")
            self.assertEqual(loaded.runtime_profile["preset"], "long_running_task")
            self.assertEqual(loaded.workspace_profile["name"], "Clean Space")
            self.assertEqual(
                loaded.workspace_profile_hash,
                workspace_profile_fingerprint(record.workspace_profile),
            )

            encoded = to_json_dict(loaded)
            self.assertEqual(record_from_json_dict(encoded), loaded)

    def test_store_ignores_repo_local_legacy_catalog(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            legacy_path = root / ".raygent" / "tui" / "session-catalog.json"
            legacy_path.parent.mkdir(parents=True)
            legacy_path.write_text(
                json.dumps(
                    {
                        "schema_version": CATALOG_SCHEMA_VERSION,
                        "sessions": [
                            to_json_dict(
                                new_catalog_record(
                                    session_id="legacy-session",
                                    model="demo-model",
                                )
                            )
                        ],
                    }
                ),
                encoding="utf-8",
            )
            store = SessionCatalogStore(root)

            result = store.list_records()

            self.assertEqual(result.records, ())
            self.assertFalse(session_catalog_path(root).exists())

    def test_list_records_sorts_by_last_active_descending(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            store = SessionCatalogStore(raw)
            store.upsert(
                new_catalog_record(
                    session_id="older",
                    created_at=1.0,
                    last_active_at=1.0,
                )
            )
            store.upsert(
                new_catalog_record(
                    session_id="newer",
                    created_at=2.0,
                    last_active_at=4.0,
                )
            )
            store.upsert(
                new_catalog_record(
                    session_id="middle",
                    created_at=3.0,
                    last_active_at=3.0,
                )
            )

            self.assertEqual(
                [record.session_id for record in store.list_records().records],
                ["newer", "middle", "older"],
            )

    def test_direct_string_fields_are_normalized_and_bounded(self) -> None:
        record = new_catalog_record(
            session_id=" session-1 ",
            model=" demo-model ",
            provider_profile=" deepseek ",
            preview="x" * 3000,
            source=" raygent_tui ",
            title=" A compact title ",
        )

        self.assertEqual(record.session_id, "session-1")
        self.assertEqual(record.model, "demo-model")
        self.assertEqual(record.provider_profile, "deepseek")
        self.assertEqual(record.source, "raygent_tui")
        self.assertEqual(record.title, "A compact title")
        self.assertLess(len(record.preview), 2100)
        self.assertTrue(record.preview.endswith("…"))

    def test_rejects_bool_and_non_finite_numeric_record_fields(self) -> None:
        with self.assertRaisesRegex(SessionCatalogError, "created_at"):
            new_catalog_record(session_id="bad-created", created_at=True)

        with self.assertRaisesRegex(SessionCatalogError, "last_active_at"):
            new_catalog_record(session_id="bad-active", last_active_at=float("nan"))

        with self.assertRaisesRegex(SessionCatalogError, "message_count"):
            new_catalog_record(session_id="bad-count", message_count=True)

        with self.assertRaisesRegex(SessionCatalogError, "closed_at"):
            new_catalog_record(session_id="bad-closed", closed_at=float("inf"))

    def test_rejects_bool_and_non_finite_numeric_schema_fields(self) -> None:
        with self.assertRaisesRegex(SessionCatalogError, "created_at"):
            record_from_json_dict(
                {
                    "created_at": True,
                    "last_active_at": 1.0,
                    "session_id": "bad-created",
                }
            )

        with self.assertRaisesRegex(SessionCatalogError, "last_active_at"):
            record_from_json_dict(
                {
                    "created_at": 1.0,
                    "last_active_at": float("nan"),
                    "session_id": "bad-active",
                }
            )

        with self.assertRaisesRegex(SessionCatalogError, "message_count"):
            record_from_json_dict(
                {
                    "created_at": 1.0,
                    "last_active_at": 1.0,
                    "message_count": True,
                    "session_id": "bad-count",
                }
            )

        with self.assertRaisesRegex(SessionCatalogError, "closed_at"):
            record_from_json_dict(
                {
                    "closed_at": float("inf"),
                    "created_at": 1.0,
                    "last_active_at": 1.0,
                    "session_id": "bad-closed",
                }
            )

    def test_corrupt_catalog_degrades_to_empty_with_warning_and_can_be_replaced(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            path = session_catalog_path(root)
            path.parent.mkdir(parents=True)
            path.write_text("{not-json", encoding="utf-8")
            store = SessionCatalogStore(root)

            first = store.list_records()
            write_result = store.upsert(new_catalog_record(session_id="replacement"))

            self.assertEqual(first.records, ())
            self.assertIn("unreadable", first.warnings[0])
            self.assertTrue(write_result.ok)
            self.assertIn("unreadable", write_result.warnings[0])
            self.assertEqual(
                [record.session_id for record in store.list_records().records],
                ["replacement"],
            )

    def test_delete_removes_catalog_rows_without_claiming_live_session_authority(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            store = SessionCatalogStore(raw)
            store.upsert(new_catalog_record(session_id="keep", last_active_at=1.0))
            store.upsert(new_catalog_record(session_id="drop", last_active_at=2.0))

            deleted = store.delete("drop")
            missing = store.delete("missing")

            self.assertTrue(deleted.ok)
            self.assertFalse(missing.ok)
            self.assertEqual(
                [record.session_id for record in store.list_records().records],
                ["keep"],
            )

    def test_deleted_session_id_can_be_reused_without_tombstones(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            store = SessionCatalogStore(raw)
            store.upsert(new_catalog_record(session_id="old", last_active_at=1.0))

            result = store.delete("old")
            replacement = store.upsert(
                new_catalog_record(session_id="old", last_active_at=2.0)
            )

            self.assertTrue(result.ok)
            self.assertTrue(replacement.ok)
            [current] = store.list_records().records
            self.assertEqual(current.session_id, "old")
            self.assertEqual(current.last_active_at, 2.0)

    def test_independent_thread_writers_retain_every_row(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            catalog_path = Path(self._state_tmp.name) / "thread-session-catalog.json"
            stores = [
                SessionCatalogStore(root, catalog_path=catalog_path)
                for _ in range(8)
            ]
            start = threading.Barrier(len(stores))
            original_write = SessionCatalogStore._write_all

            def delayed_write(
                store: SessionCatalogStore,
                records: tuple[object, ...],
            ) -> None:
                time.sleep(0.05)
                original_write(store, records)  # type: ignore[arg-type]

            def write(index: int) -> None:
                start.wait(timeout=5.0)
                result = stores[index].upsert(
                    new_catalog_record(session_id=f"thread-{index}")
                )
                self.assertTrue(result.ok)

            with patch.object(SessionCatalogStore, "_write_all", delayed_write):
                with ThreadPoolExecutor(max_workers=len(stores)) as pool:
                    list(pool.map(write, range(len(stores))))

            payload = json.loads(catalog_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["schema_version"], CATALOG_SCHEMA_VERSION)
            self.assertEqual(
                {record.session_id for record in stores[0].list_records().records},
                {f"thread-{index}" for index in range(len(stores))},
            )

    def test_independent_process_writers_retain_every_row(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            catalog_path = Path(self._state_tmp.name) / "process-session-catalog.json"
            context = multiprocessing.get_context("spawn")
            start = context.Event()
            processes = [
                context.Process(
                    target=_process_catalog_upsert,
                    args=(str(root), str(catalog_path), start, f"process-{index}"),
                )
                for index in range(8)
            ]
            for process in processes:
                process.start()
            start.set()
            for process in processes:
                process.join(timeout=10.0)
                self.assertFalse(process.is_alive())
                self.assertEqual(process.exitcode, 0)

            payload = json.loads(catalog_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["schema_version"], CATALOG_SCHEMA_VERSION)
            self.assertEqual(
                {
                    record.session_id
                    for record in SessionCatalogStore(
                        root,
                        catalog_path=catalog_path,
                    ).list_records().records
                },
                {f"process-{index}" for index in range(len(processes))},
            )

    def test_repo_local_row_cannot_resurrect_or_block_external_row(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            legacy_path = root / ".raygent" / "tui" / "session-catalog.json"
            legacy_path.parent.mkdir(parents=True)
            legacy_path.write_text(
                json.dumps(
                    {
                        "schema_version": CATALOG_SCHEMA_VERSION,
                        "sessions": [
                            to_json_dict(
                                new_catalog_record(
                                    session_id="legacy-session",
                                    last_active_at=1.0,
                                )
                            )
                        ],
                    }
                ),
                encoding="utf-8",
            )
            store = SessionCatalogStore(root)

            self.assertTrue(
                store.upsert(
                    new_catalog_record(
                        session_id="unrelated",
                        last_active_at=2.0,
                    )
                ).ok
            )
            accepted = store.upsert(
                new_catalog_record(
                    session_id="legacy-session",
                    last_active_at=3.0,
                )
            )

            self.assertTrue(accepted.ok)
            restarted = SessionCatalogStore(root)
            self.assertEqual(
                {record.session_id for record in restarted.list_records().records},
                {"legacy-session", "unrelated"},
            )
            self.assertTrue(legacy_path.exists())

    def test_rejects_secret_like_catalog_metadata(self) -> None:
        with self.assertRaisesRegex(SessionCatalogError, "secret field"):
            new_catalog_record(
                session_id="secret-key",
                runtime_profile={"api_key": "redacted"},
            )

        with self.assertRaisesRegex(SessionCatalogError, "secret value"):
            new_catalog_record(
                session_id="secret-value",
                workspace_profile={"note": "token=abc123"},
            )

        for preview in (
            "Authorization: Bearer abcdefghijklmnop",
            "use Bearer abcdefghijklmnop",
            "ghp_1234567890abcdef",
            "AKIA1234567890ABCDEF",
            "AIzaABCDEFGHIJKLMNOPQRSTUVWXYZ1234",
        ):
            with self.subTest(preview=preview):
                with self.assertRaisesRegex(SessionCatalogError, "secret value"):
                    new_catalog_record(
                        session_id="structured-secret-value",
                        preview=preview,
                    )

        sanitized = new_catalog_record(
            session_id="redacted-secret-value",
            preview="Authorization: [redacted] API_KEY=[redacted]",
        )
        self.assertIn("[redacted]", sanitized.preview)

    def test_rejects_raw_absolute_paths_in_catalog_metadata(self) -> None:
        with self.assertRaisesRegex(SessionCatalogError, "raw local path"):
            new_catalog_record(
                session_id="raw-path",
                runtime_identity={"transcript_path": "/tmp/session.jsonl"},
            )

        with self.assertRaisesRegex(SessionCatalogError, "raw local path"):
            new_catalog_record(
                session_id="raw-memory-path",
                runtime_profile={
                    "preset": "full_agent",
                    "preset_options": {"memory_dir": "/tmp/private-memory"},
                },
            )

    def test_invalid_rows_are_skipped_with_warning(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            path = session_catalog_path(root)
            path.parent.mkdir(parents=True)
            path.write_text(
                json.dumps(
                    {
                        "schema_version": CATALOG_SCHEMA_VERSION,
                        "sessions": [
                            {
                                "created_at": 1.0,
                                "last_active_at": 1.0,
                                "session_id": "valid",
                                "source": "raygent_tui",
                                "status": "cataloged",
                                "title": "",
                            },
                            {
                                "created_at": 1.0,
                                "last_active_at": 1.0,
                                "session_id": "",
                                "status": "cataloged",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )

            result = SessionCatalogStore(root).list_records()

            self.assertEqual([record.session_id for record in result.records], ["valid"])
            self.assertEqual(result.records[0].creation_snapshot_version, 0)
            self.assertIn("row 1 skipped", result.warnings[0])

    def test_workspace_profile_fingerprint_is_stable_and_sensitive_to_defaults(self) -> None:
        left = {
            "config_present": True,
            "session_defaults": {"model": "deepseek-v4-flash"},
        }
        right = {
            "session_defaults": {"model": "deepseek-v4-flash"},
            "config_present": True,
        }
        changed = {
            "config_present": True,
            "session_defaults": {"model": "deepseek-v4-pro"},
        }

        self.assertEqual(
            workspace_profile_fingerprint(left),
            workspace_profile_fingerprint(right),
        )
        self.assertNotEqual(
            workspace_profile_fingerprint(left),
            workspace_profile_fingerprint(changed),
        )


if __name__ == "__main__":
    unittest.main()
