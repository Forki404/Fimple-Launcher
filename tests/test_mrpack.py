from __future__ import annotations

import hashlib
import json
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from launcher import config as config_mod
from launcher import fimple, instances as instmod, mrpack, paths


class FakeResponse:
    def __init__(self, status_code=200, content=b"", headers=None, chunks=None):
        self.status_code = status_code
        self._content = content
        self.headers = (dict(headers) if headers is not None
                        else ({"Content-Length": str(len(content))}
                              if status_code == 200 else {}))
        self._chunks = list(chunks) if chunks is not None else None
        self.closed = False

    def iter_content(self, chunk_size=1):
        if self._chunks is not None:
            for chunk in self._chunks:
                yield chunk
            return
        size = max(1, int(chunk_size))
        for i in range(0, len(self._content), size):
            yield self._content[i:i + size]

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self):
        self.routes = {}
        self.calls = []
        self.closed = False

    def add(self, url, content=b"", status=200, headers=None, chunks=None):
        response = FakeResponse(status, content, headers=headers, chunks=chunks)
        self.routes.setdefault(url, []).append(response)
        return response

    def add_redirect(self, url, location, status=302):
        return self.add(url, b"", status=status,
                        headers={"Location": location})

    def get(self, url, stream=True, timeout=None, allow_redirects=True):
        self.calls.append({
            "url": url,
            "stream": stream,
            "timeout": timeout,
            "allow_redirects": allow_redirects,
        })
        queue = self.routes.get(url)
        if not queue:
            raise ConnectionError(f"unexpected URL: {url}")
        return queue.pop(0)

    def close(self):
        self.closed = True


def sha1(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def sha512(data: bytes) -> str:
    return hashlib.sha512(data).hexdigest()


_DELETE = object()


class MrpackTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.data = self.root / "Minecraft"
        self.instances = self.data / "instances"
        self.instances.mkdir(parents=True)

        def fake_data_dir():
            self.data.mkdir(parents=True, exist_ok=True)
            return self.data

        def fake_instances_dir():
            self.instances.mkdir(parents=True, exist_ok=True)
            return self.instances

        self._patchers = [
            mock.patch.object(paths, "data_dir", new=fake_data_dir),
            mock.patch.object(paths, "instances_dir", new=fake_instances_dir),
        ]
        for p in self._patchers:
            p.start()
        self.addCleanup(self._stop_patchers)
        self.addCleanup(self._tmp.cleanup)

        config_mod._CONFIG = None
        instmod._REPO = None
        self.cfg = config_mod.get_config()
        self.cfg.set("language", "ru")

        self.installed_versions = set()
        self.install_vanilla_calls = []
        self.install_loader_calls = []
        self.vanilla_error = ""
        self.vanilla_noop = False
        self.loader_error = ""
        self.loader_noop = False

        def fake_installed_ok(version_id):
            return version_id in self.installed_versions

        def fake_install_vanilla(mc_version, loader_version="", progress=None,
                                 status=None, log_cb=None):
            self.install_vanilla_calls.append(mc_version)
            if progress is not None:
                progress(0, 1, 0)
                progress(0, 1, 50)
            if self.vanilla_error:
                raise RuntimeError(self.vanilla_error)
            if not self.vanilla_noop:
                self.installed_versions.add(mc_version)
            if progress is not None:
                progress(1, 1, 100)
            return mc_version

        def fake_install_loader(loader, mc_version, loader_version="",
                                progress=None, status=None, log_cb=None):
            self.install_loader_calls.append(
                (loader, mc_version, loader_version))
            if progress is not None:
                progress(0, 1, 0)
            if self.loader_error:
                raise RuntimeError(self.loader_error)
            version_id = fimple.expected_version_id(
                loader, mc_version, loader_version)
            if not self.loader_noop:
                self.installed_versions.add(version_id)
            if progress is not None:
                progress(1, 1, 100)
            return version_id

        self._patchers.extend([
            mock.patch.object(mrpack, "_installed_version_ok",
                              new=fake_installed_ok),
            mock.patch.object(instmod, "install_vanilla",
                              new=fake_install_vanilla),
            mock.patch.object(instmod, "install_loader",
                              new=fake_install_loader),
        ])
        for p in self._patchers[2:]:
            p.start()
        self.session = FakeSession()

    def _stop_patchers(self):
        for p in reversed(self._patchers):
            try:
                p.stop()
            except RuntimeError:
                pass
        config_mod._CONFIG = None
        instmod._REPO = None

    def make_manifest(self, *, remove=(), **overrides):
        data = {
            "formatVersion": 1,
            "game": "minecraft",
            "versionId": "1.0.0",
            "name": "Test Pack",
            "summary": "Test summary",
            "files": [],
            "dependencies": {"minecraft": "1.20.1"},
        }
        data.update(overrides)
        for key in remove:
            data.pop(key, None)
        return data

    def file_entry(self, path, content, urls, *, env=None, file_size=None,
                   include_size=True, sha1_value=None, sha512_value=None):
        if isinstance(urls, str):
            urls = [urls]
        entry = {
            "path": path,
            "hashes": {
                "sha1": sha1(content) if sha1_value is None else sha1_value,
                "sha512": (sha512(content) if sha512_value is None
                           else sha512_value),
            },
            "downloads": list(urls),
        }
        if file_size is not None:
            entry["fileSize"] = file_size
        elif include_size:
            entry["fileSize"] = len(content)
        if env is not None:
            entry["env"] = env
        return entry

    def write_pack(self, filename, manifest=None, entries=None,
                   manifest_raw=None, manifest_name="modrinth.index.json"):
        path = self.root / filename
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            if manifest_raw is not None:
                zf.writestr(manifest_name, manifest_raw)
            elif manifest is not None:
                zf.writestr(manifest_name,
                            json.dumps(manifest, ensure_ascii=False))
            for entry_name, data in (entries or []):
                zf.writestr(entry_name, data)
        return path

    def import_pack(self, package, instance_id="testinstance", *,
                    session=None, **kwargs):
        return mrpack.import_mrpack(
            package,
            instance_id=instance_id,
            session_factory=lambda: session or self.session,
            **kwargs,
        )

class ManifestAndFormatTests(MrpackTestBase):
    def test_parse_manifest_fields_and_env(self):
        manifest = self.make_manifest(
            name="  Cool Pack  ",
            versionId="2.0.1",
            summary="Summary text",
            dependencies={"minecraft": "1.20.1", "fabric-loader": "0.16.5"},
            files=[
                {
                    "path": "mods/a.jar",
                    "hashes": {"sha1": "a" * 40, "sha512": "b" * 128,
                               "sha256": "c" * 64},
                    "downloads": ["https://cdn.modrinth.com/data/a/a.jar"],
                },
                {
                    "path": "mods/b.jar",
                    "hashes": {"sha1": "a" * 40, "sha512": "b" * 128},
                    "downloads": ["https://cdn.modrinth.com/data/b/b.jar"],
                    "fileSize": 123,
                    "env": {"client": "optional", "server": "required"},
                },
                {
                    "path": "mods/c.jar",
                    "hashes": {"sha1": "a" * 40, "sha512": "b" * 128},
                    "downloads": ["https://cdn.modrinth.com/data/c/c.jar"],
                    "env": {"client": "unsupported", "server": "required"},
                },
            ],
        )
        info = mrpack.parse_manifest(manifest)
        self.assertEqual(info.name, "Cool Pack")
        self.assertEqual(info.version_id, "2.0.1")
        self.assertEqual(info.summary, "Summary text")
        self.assertEqual(info.format_version, 1)
        self.assertEqual(info.game, "minecraft")
        self.assertEqual(info.minecraft_version, "1.20.1")
        self.assertEqual(info.loader, "fabric")
        self.assertEqual(info.loader_version, "0.16.5")
        self.assertEqual(info.loader_key, "fabric-loader")
        self.assertEqual(info.total_files, 3)
        self.assertEqual(info.required_count, 1)
        self.assertEqual(info.optional_count, 1)
        self.assertEqual(info.unsupported_count, 1)
        self.assertEqual(info.files[0].hashes["sha256"], "c" * 64)
        self.assertEqual(info.files[0].client_env, "required")
        self.assertEqual(info.files[1].client_env, "optional")
        self.assertEqual(info.files[1].server_env, "required")
        self.assertEqual(info.files[1].file_size, 123)
        self.assertEqual(info.files[2].client_env, "unsupported")

        self.assertTrue(info.files[0].is_required)
        self.assertTrue(info.files[1].is_optional)
        self.assertTrue(info.files[2].is_unsupported)

    def test_manifest_errors(self):
        cfg = self.cfg
        cases = [
            ("format_missing", self.make_manifest(remove=["formatVersion"]),
             "mrp_err_format_missing", ()),
            ("format_string", self.make_manifest(formatVersion="1"),
             "mrp_err_format_invalid", ()),
            ("format_bool", self.make_manifest(formatVersion=True),
             "mrp_err_format_invalid", ()),
            ("format_v2", self.make_manifest(formatVersion=2),
             "mrp_err_format_unsupported", (2, 1)),
            ("game_missing", self.make_manifest(remove=["game"]),
             "mrp_err_game_missing", ()),
            ("game_other", self.make_manifest(game="terraria"),
             "mrp_err_game_unsupported", ("terraria",)),
            ("version_missing", self.make_manifest(remove=["versionId"]),
             "mrp_err_version_id_missing", ()),
            ("version_empty", self.make_manifest(versionId="  "),
             "mrp_err_version_id_missing", ()),
            ("name_missing", self.make_manifest(remove=["name"]),
             "mrp_err_name_missing", ()),
            ("name_blank", self.make_manifest(name=" "),
             "mrp_err_name_missing", ()),
            ("summary_bad", self.make_manifest(summary=123),
             "mrp_err_field_invalid", ("summary",)),
            ("files_missing", self.make_manifest(remove=["files"]),
             "mrp_err_files_invalid", ()),
            ("files_bad", self.make_manifest(files={}),
             "mrp_err_files_invalid", ()),
            ("deps_missing", self.make_manifest(remove=["dependencies"]),
             "mrp_err_dependencies_missing", ()),
            ("deps_bad", self.make_manifest(dependencies=[]),
             "mrp_err_dependencies_invalid", ()),
            ("mc_missing", self.make_manifest(dependencies={}),
             "mrp_err_minecraft_missing", ()),
            ("mc_bad", self.make_manifest(dependencies={"minecraft": "../x"}),
             "mrp_err_minecraft_invalid", ("../x",)),
            ("dep_unknown", self.make_manifest(
                dependencies={"minecraft": "1.20.1", "optifine": "1.0"}),
             "mrp_err_dependency_unsupported", ("optifine",)),
            ("loader_empty", self.make_manifest(
                dependencies={"minecraft": "1.20.1",
                              "fabric-loader": " "}),
             "mrp_err_loader_version_invalid", ("fabric-loader", "")),
            ("loader_conflict", self.make_manifest(
                dependencies={"minecraft": "1.20.1",
                              "fabric-loader": "0.16.5",
                              "forge": "47.2.0"}),
             "mrp_err_loader_conflict",
             ("fabric-loader, forge",)),
            ("quilt_unsupported", self.make_manifest(
                dependencies={"minecraft": "1.20.1",
                              "quilt-loader": "0.26.0"}),
             "mrp_err_loader_unsupported", ("Quilt",)),
        ]
        for name, manifest, key, args in cases:
            with self.subTest(name):
                with self.assertRaises(mrpack.MrpackError) as cm:
                    mrpack.parse_manifest(manifest)
                message = str(cm.exception)
                self.assertNotIn(key, message)
                self.assertEqual(message, cfg.t(key, *args))

    def test_manifest_file_errors(self):
        cfg = self.cfg
        valid_file = {
            "path": "mods/a.jar",
            "hashes": {"sha1": "a" * 40, "sha512": "b" * 128},
            "downloads": ["https://cdn.modrinth.com/a.jar"],
        }

        def with_file(**updates):
            item = json.loads(json.dumps(valid_file))
            for k, v in updates.items():
                if v is _DELETE:
                    item.pop(k, None)
                else:
                    item[k] = v
            return self.make_manifest(files=[item])

        cases = [
            ("file_not_dict", self.make_manifest(files=["bad"]),
             "mrp_err_file_invalid", (1,)),
            ("path_missing", with_file(path=_DELETE),
             "mrp_err_path_unsafe", (_DELETE,)),
            ("hashes_missing", with_file(hashes=_DELETE),
             "mrp_err_hashes_missing", (cfg.t("mrp_file_label", "mods/a.jar"),)),
            ("hashes_no_sha1", with_file(hashes={"sha512": "b" * 128}),
             "mrp_err_hashes_missing", (cfg.t("mrp_file_label", "mods/a.jar"),)),
            ("hash_bad", with_file(hashes={"sha1": "zz", "sha512": "b" * 128}),
             "mrp_err_hash_invalid",
             (cfg.t("mrp_file_label", "mods/a.jar"), "sha1")),
            ("size_negative", with_file(fileSize=-1),
             "mrp_err_file_size_invalid",
             (cfg.t("mrp_file_label", "mods/a.jar"),)),
            ("size_bool", with_file(fileSize=True),
             "mrp_err_file_size_invalid",
             (cfg.t("mrp_file_label", "mods/a.jar"),)),
            ("size_string", with_file(fileSize="10"),
             "mrp_err_file_size_invalid",
             (cfg.t("mrp_file_label", "mods/a.jar"),)),
            ("env_bad", with_file(env="required"),
             "mrp_err_env_invalid",
             (cfg.t("mrp_file_label", "mods/a.jar"),)),
            ("env_value", with_file(env={"client": "sometimes"}),
             "mrp_err_env_value",
             (cfg.t("mrp_file_label", "mods/a.jar"), "env.client",
              "sometimes")),
            ("downloads_missing", with_file(downloads=_DELETE),
             "mrp_err_downloads_missing",
             (cfg.t("mrp_file_label", "mods/a.jar"),)),
            ("downloads_empty", with_file(downloads=[]),
             "mrp_err_downloads_missing",
             (cfg.t("mrp_file_label", "mods/a.jar"),)),
            ("downloads_http", with_file(downloads=["http://cdn.modrinth.com/a.jar"]),
             "mrp_err_downloads_unavailable",
             (cfg.t("mrp_file_label", "mods/a.jar"),)),
            ("downloads_evil", with_file(downloads=["https://evil.example/a.jar"]),
             "mrp_err_downloads_unavailable",
             (cfg.t("mrp_file_label", "mods/a.jar"),)),
            ("duplicate_path", self.make_manifest(files=[
                dict(valid_file), dict(valid_file)]),
             "mrp_err_duplicate_path", ("mods/a.jar",)),
            ("path_conflict", self.make_manifest(files=[
                dict(valid_file),
                {**valid_file, "path": "mods/a.jar/inner.txt"}]),
             "mrp_err_path_conflict", ("mods/a.jar ↔ mods/a.jar/inner.txt",)),
            ("protected", with_file(path="instance.json"),
             "mrp_err_path_protected", ("instance.json",)),
        ]
        for name, manifest, key, args in cases:
            with self.subTest(name):
                with self.assertRaises(mrpack.MrpackError) as cm:
                    mrpack.parse_manifest(manifest)
                message = str(cm.exception)
                if name == "path_missing":
                    self.assertIn("Небезопасный путь", message)
                    continue
                self.assertEqual(message, cfg.t(key, *args))

    def test_hash_validation_algorithms(self):
        content = b"hello"
        base = self.make_manifest(files=[self.file_entry(
            "mods/a.jar", content, "https://cdn.modrinth.com/a.jar")])
        info = mrpack.parse_manifest(base)
        self.assertEqual(info.files[0].hashes["sha1"], sha1(content))
        self.assertEqual(info.files[0].hashes["sha512"], sha512(content))

        missing_sha512 = self.make_manifest(files=[self.file_entry(
            "mods/a.jar", content, "https://cdn.modrinth.com/a.jar",
            sha512_value="")])
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.parse_manifest(missing_sha512)
        self.assertIn("sha512", str(cm.exception))

        missing_sha1 = self.make_manifest(files=[self.file_entry(
            "mods/a.jar", content, "https://cdn.modrinth.com/a.jar",
            sha1_value="")])
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.parse_manifest(missing_sha1)
        self.assertIn("sha1", str(cm.exception))

        bad_optional = self.make_manifest(files=[self.file_entry(
            "mods/a.jar", content, "https://cdn.modrinth.com/a.jar")])
        bad_optional["files"][0]["hashes"]["sha256"] = "bad"
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.parse_manifest(bad_optional)
        self.assertIn("sha256", str(cm.exception))

    def test_download_url_validation(self):
        good = "https://cdn.modrinth.com/data/abc/versions/1/file.jar"
        self.assertEqual(mrpack.validate_download_url(good), good)
        self.assertEqual(
            mrpack.validate_download_url(
                f"https://api.modrinth.com/v2/version_file/x?algorithm=sha1"),
            "https://api.modrinth.com/v2/version_file/x?algorithm=sha1")
        bad_urls = [
            ("http://cdn.modrinth.com/a.jar", "HTTPS"),
            ("ftp://cdn.modrinth.com/a.jar", "HTTPS"),
            ("https://evil.example/a.jar", "Домен"),
            ("https://localhost/a.jar", "Домен"),
            ("https://127.0.0.1/a.jar", "Домен"),
            ("https://cdn.modrinth.com:8443/a.jar", "Недопустимая"),
            ("https://user@cdn.modrinth.com/a.jar", "Недопустимая"),
            ("https://cdn.modrinth.com/", "Недопустимая"),
            ("https://cdn.modrinth.com/a b.jar", "Недопустимая"),
            ("https://cdn.modrinth.com/a\\b.jar", "Недопустимая"),
            ("", "Недопустимая"),
        ]
        for url, expected in bad_urls:
            with self.subTest(url):
                with self.assertRaises(mrpack.MrpackError) as cm:
                    mrpack.validate_download_url(url)
                message = str(cm.exception)
                self.assertNotIn("mrp_", message)
                self.assertIn(expected, message)

    def test_detect_pack_format(self):
        fimple_pack = self.write_pack(
            "a.fimple", entries=[("manifest.json", b"{}")])
        mrpack_pack = self.write_pack("b.mrpack", manifest=self.make_manifest())
        zip_mrpack = self.write_pack("c.zip", manifest=self.make_manifest())
        zip_fimple = self.write_pack(
            "d.zip", entries=[("manifest.json", b"{}")])
        zip_unknown = self.write_pack("e.zip", entries=[("random.txt", b"x")])
        wrong_ext_fimple = self.write_pack(
            "f.mrpack", entries=[("manifest.json", b"{}")])
        wrong_ext_mrpack = self.write_pack("g.fimple", manifest=self.make_manifest())

        self.assertEqual(mrpack.detect_pack_format(fimple_pack), "fimple")
        self.assertEqual(mrpack.detect_pack_format(mrpack_pack), "mrpack")
        self.assertEqual(mrpack.detect_pack_format(zip_mrpack), "mrpack")
        self.assertEqual(mrpack.detect_pack_format(zip_fimple), "fimple")
        self.assertEqual(mrpack.detect_pack_format(zip_unknown), "")
        self.assertEqual(mrpack.detect_pack_format(wrong_ext_fimple), "fimple")
        self.assertEqual(mrpack.detect_pack_format(wrong_ext_mrpack), "mrpack")

        broken = self.root / "broken.mrpack"
        broken.write_bytes(b"not a zip")
        self.assertEqual(mrpack.detect_pack_format(broken), "mrpack")

    def test_localized_errors_ru_and_en(self):
        manifest = self.make_manifest(formatVersion=2)
        self.cfg.set("language", "ru")
        with self.assertRaises(mrpack.MrpackError) as cm_ru:
            mrpack.parse_manifest(manifest)
        self.cfg.set("language", "en")
        with self.assertRaises(mrpack.MrpackError) as cm_en:
            mrpack.parse_manifest(manifest)
        ru = str(cm_ru.exception)
        en = str(cm_en.exception)
        self.assertIn("Формат", ru)
        self.assertIn("format version", en)
        self.assertNotEqual(ru, en)
        self.assertEqual(
            en, config_mod.TRANSLATIONS["en"]["mrp_err_format_unsupported"].format(2, 1))


class ArchiveInspectionTests(MrpackTestBase):
    def test_missing_and_broken_manifest(self):
        missing = self.write_pack(
            "missing.mrpack", entries=[("overrides/config/a.txt", b"a")])
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.inspect_mrpack(missing)
        self.assertEqual(str(cm.exception), self.cfg.t("mrp_err_manifest_missing"))

        broken_json = self.write_pack(
            "broken-json.mrpack", manifest_raw=b"{not json")
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.inspect_mrpack(broken_json)
        self.assertIn("modrinth.index.json повреждён", str(cm.exception))

        not_object = self.write_pack("array.mrpack", manifest_raw=b"[1,2,3]")
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.inspect_mrpack(not_object)
        self.assertEqual(str(cm.exception),
                         self.cfg.t("mrp_err_json_not_object"))

        non_utf8 = self.write_pack("utf.mrpack",
                                   manifest_raw=b"\xff\xfe\x00")
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.inspect_mrpack(non_utf8)
        self.assertEqual(str(cm.exception),
                         self.cfg.t("mrp_err_json_invalid", "UTF-8"))

        empty = self.root / "empty.mrpack"
        empty.write_bytes(b"")
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.inspect_mrpack(empty)
        self.assertEqual(str(cm.exception), self.cfg.t("mrp_err_zip_empty"))

        garbage = self.root / "garbage.mrpack"
        garbage.write_bytes(b"not a zip at all")
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.inspect_mrpack(garbage)
        self.assertEqual(str(cm.exception), self.cfg.t("mrp_err_zip_invalid"))

        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.inspect_mrpack(self.root / "absent.mrpack")
        self.assertIn("Не удалось открыть", str(cm.exception))

        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.inspect_mrpack(self.root)
        self.assertEqual(str(cm.exception), self.cfg.t("mrp_err_not_file"))

        big_manifest = self.write_pack(
            "big-manifest.mrpack", manifest=self.make_manifest())
        with mock.patch.object(mrpack, "MAX_MANIFEST", 20):
            with self.assertRaises(mrpack.MrpackError) as cm:
                mrpack.inspect_mrpack(big_manifest)
        self.assertIn("modrinth.index.json слишком большой", str(cm.exception))

    def test_zip_path_security(self):
        cases = [
            ("../evil.txt", "Недопустимый переход"),
            ("/etc/evil.txt", "Абсолютные пути"),
            ("C:/evil.txt", "буквой диска"),
            ("C:\\evil.txt", "Обратные слэши"),
            ("..\\evil.txt", "Обратные слэши"),
            ("overrides/../evil.txt", "Недопустимый переход"),
            ("overrides/sub/../../evil.txt", "Недопустимый переход"),
            ("overrides//evil.txt", "Небезопасный путь"),
            ("overrides/C:/evil.txt", "Небезопасный путь"),
            ("/overrides/a.txt", "Абсолютные пути"),
        ]
        for raw_name, expected in cases:
            with self.subTest(raw_name):
                path = self.root / "path-test.mrpack"
                with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("modrinth.index.json",
                                json.dumps(self.make_manifest()))
                    zf.writestr(raw_name, b"evil")
                with self.assertRaises(mrpack.MrpackError) as cm:
                    mrpack.inspect_mrpack(path)
                self.assertIn(expected, str(cm.exception))
                self.assertNotIn("mrp_", str(cm.exception))

    def test_manifest_path_security(self):
        base_file = {
            "hashes": {"sha1": "a" * 40, "sha512": "b" * 128},
            "downloads": ["https://cdn.modrinth.com/a.jar"],
        }
        cases = [
            ("../evil.txt", "Недопустимый переход"),
            ("/etc/evil.txt", "Абсолютные пути"),
            ("C:/evil.txt", "буквой диска"),
            ("C:\\evil.txt", "Обратные слэши"),
            ("mods/../../evil.txt", "Недопустимый переход"),
            ("mods//evil.txt", "Небезопасный путь"),
            ("mods/./evil.txt", "Недопустимый переход"),
        ]
        for raw_path, expected in cases:
            with self.subTest(raw_path):
                entry = dict(base_file, path=raw_path)
                manifest = self.make_manifest(files=[entry])
                with self.assertRaises(mrpack.MrpackError) as cm:
                    mrpack.parse_manifest(manifest)
                self.assertIn(expected, str(cm.exception))

    def test_zip_entry_kinds_and_structure(self):
        path = self.write_pack("unexpected.mrpack", manifest=self.make_manifest(),
                               entries=[("README.md", b"hello")])
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.inspect_mrpack(path)
        self.assertIn("недопустимый элемент", str(cm.exception))

        nested = self.root / "nested.mrpack"
        with zipfile.ZipFile(nested, "w") as zf:
            zf.writestr("sub/modrinth.index.json",
                        json.dumps(self.make_manifest()))
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.inspect_mrpack(nested)
        self.assertIn("недопустимый элемент", str(cm.exception))

        symlink_pack = self.root / "symlink.mrpack"
        with zipfile.ZipFile(symlink_pack, "w") as zf:
            zf.writestr("modrinth.index.json",
                        json.dumps(self.make_manifest()))
            zi = zipfile.ZipInfo("overrides/link")
            zi.create_system = 3
            zi.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(zi, b"/etc/passwd")
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.inspect_mrpack(symlink_pack)
        self.assertIn("Символические ссылки", str(cm.exception))

        special_pack = self.root / "special.mrpack"
        with zipfile.ZipFile(special_pack, "w") as zf:
            zf.writestr("modrinth.index.json",
                        json.dumps(self.make_manifest()))
            zi = zipfile.ZipInfo("overrides/fifo")
            zi.create_system = 3
            zi.external_attr = (stat.S_IFIFO | 0o600) << 16
            zf.writestr(zi, b"")
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.inspect_mrpack(special_pack)
        self.assertIn("Специальные файлы", str(cm.exception))

        encrypted_pack = self.root / "encrypted.mrpack"
        with zipfile.ZipFile(encrypted_pack, "w") as zf:
            zf.writestr("modrinth.index.json",
                        json.dumps(self.make_manifest()))
            zf.writestr("overrides/secret.txt", b"secret")
        raw = bytearray(encrypted_pack.read_bytes())
        pos = 0
        while True:
            idx = raw.find(b"PK\x01\x02", pos)
            self.assertGreaterEqual(idx, 0)
            name_len = int.from_bytes(raw[idx + 28:idx + 30], "little")
            name = bytes(raw[idx + 46:idx + 46 + name_len]).decode("utf-8")
            if name == "overrides/secret.txt":
                flags = int.from_bytes(raw[idx + 8:idx + 10], "little") | 1
                raw[idx + 8:idx + 10] = flags.to_bytes(2, "little")
                break
            pos = idx + 4
        encrypted_pack.write_bytes(bytes(raw))
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.inspect_mrpack(encrypted_pack)
        self.assertIn("Зашифрованные файлы", str(cm.exception))

        protected = self.write_pack(
            "protected.mrpack", manifest=self.make_manifest(),
            entries=[("overrides/instance.json", b"{}")])
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.inspect_mrpack(protected)
        self.assertIn("служебным файлам", str(cm.exception))

        dup = self.root / "dup.mrpack"
        with zipfile.ZipFile(dup, "w") as zf:
            zf.writestr("modrinth.index.json",
                        json.dumps(self.make_manifest()))
            zf.writestr("overrides/a.txt", b"1")
            zf.writestr("overrides/A.txt", b"2")
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.inspect_mrpack(dup)
        self.assertIn("Дублируется путь", str(cm.exception))

        conflict_pack = self.write_pack(
            "override-conflict.mrpack", manifest=self.make_manifest(),
            entries=[("overrides/config", b"file"),
                     ("client-overrides/config/a.txt", b"nested")])
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack.inspect_mrpack(conflict_pack)
        self.assertIn("Конфликт путей", str(cm.exception))

    def test_zip_limits(self):
        manifest = self.make_manifest()
        too_many = self.write_pack(
            "many.mrpack", manifest=manifest,
            entries=[("overrides/a.txt", b"a"), ("overrides/b.txt", b"b")])
        with mock.patch.object(mrpack, "MAX_ENTRIES", 2):
            with self.assertRaises(mrpack.MrpackError) as cm:
                mrpack.inspect_mrpack(too_many)
        self.assertIn("слишком много файлов", str(cm.exception))

        large_total = self.write_pack(
            "total.mrpack", manifest=manifest,
            entries=[("overrides/big.txt", b"x" * 1000)])
        with mock.patch.object(mrpack, "MAX_TOTAL", 500):
            with self.assertRaises(mrpack.MrpackError) as cm:
                mrpack.inspect_mrpack(large_total)
        self.assertIn("превышает лимит", str(cm.exception))

        bomb = self.write_pack(
            "bomb.mrpack", manifest=manifest,
            entries=[("overrides/big.txt", b"A" * 100000)])
        with mock.patch.object(mrpack, "RATIO_MIN_SIZE", 1000), \
                mock.patch.object(mrpack, "MAX_RATIO", 10):
            with self.assertRaises(mrpack.MrpackError) as cm:
                mrpack.inspect_mrpack(bomb)
        self.assertIn("степень сжатия", str(cm.exception))

    def test_inspect_preview_counts(self):
        url = "https://cdn.modrinth.com/data/a/a.jar"
        manifest = self.make_manifest(files=[
            self.file_entry("mods/req.jar", b"r", url),
            self.file_entry("mods/opt.jar", b"o", url,
                            env={"client": "optional"}),
            self.file_entry("mods/uns.jar", b"u", url,
                            env={"client": "unsupported"}),
        ])
        path = self.write_pack(
            "preview.mrpack", manifest=manifest,
            entries=[
                ("overrides/a.txt", b"a"),
                ("client-overrides/b.txt", b"b"),
                ("server-overrides/c.txt", b"c"),
            ])
        info = mrpack.inspect_mrpack(path)
        self.assertEqual(info.total_files, 3)
        self.assertEqual(info.required_count, 1)
        self.assertEqual(info.optional_count, 1)
        self.assertEqual(info.unsupported_count, 1)
        self.assertEqual(info.overrides_count, 2)
        self.assertEqual(info.overrides_size, 2)
        self.assertEqual(info.archive_size, path.stat().st_size)
        self.assertEqual([f.path for f in info.optional_files], ["mods/opt.jar"])


class ImportFlowTests(MrpackTestBase):
    def test_import_fabric_with_progress_and_detail(self):
        url = "https://cdn.modrinth.com/data/mod/versions/1/mod.jar"
        content = b"fabric-mod-content"
        self.session.add(url, content)
        manifest = self.make_manifest(
            name="Fabric Pack",
            versionId="1.2.3",
            dependencies={"minecraft": "1.20.1", "fabric-loader": "0.16.5"},
            files=[self.file_entry("mods/mod.jar", content, url)],
        )
        package = self.write_pack("fabric.mrpack", manifest=manifest)
        events = {"statuses": [], "progress": [], "details": []}
        result = self.import_pack(
            package, "fabric-test",
            status=lambda key: events["statuses"].append(key),
            progress=lambda d, t, p: events["progress"].append((d, t, p)),
            detail=lambda text: events["details"].append(text),
        )
        self.assertEqual(result.instance.id, "fabric-test")
        self.assertEqual(result.instance.loader, "fabric")
        self.assertEqual(result.instance.mc_version,
                         "fabric-loader-0.16.5-1.20.1")
        self.assertEqual(result.instance.base_mc, "1.20.1")
        self.assertEqual(result.modpack_name, "Fabric Pack")
        self.assertEqual(result.version_id, "1.2.3")
        self.assertEqual(result.downloaded_files, 1)
        self.assertEqual(result.skipped_files, 0)
        self.assertEqual(self.install_vanilla_calls, ["1.20.1"])
        self.assertEqual(self.install_loader_calls,
                         [("fabric", "1.20.1", "0.16.5")])
        target = self.instances / "fabric-test" / "mods" / "mod.jar"
        self.assertEqual(target.read_bytes(), content)
        self.assertTrue((self.instances / "fabric-test" / "instance.json").is_file())
        self.assertIsNotNone(instmod.repo().get("fabric-test"))
        self.assertEqual(events["statuses"],
                         ["analyze", "minecraft", "loader", "files",
                          "verify", "overrides", "done"])
        self.assertEqual(events["progress"][-1][2], 100)
        self.assertEqual(events["progress"][-1][:2], (1, 1))
        self.assertIn("mods/mod.jar", "\n".join(events["details"]))
        self.assertEqual(len(self.session.calls), 1)
        self.assertFalse(self.session.calls[0]["allow_redirects"])

    def test_import_forge(self):
        manifest = self.make_manifest(
            dependencies={"minecraft": "1.20.1", "forge": "47.2.0"})
        package = self.write_pack("forge.mrpack", manifest=manifest)
        result = self.import_pack(package, "forge-test")
        self.assertEqual(result.instance.loader, "forge")
        self.assertEqual(result.instance.mc_version, "1.20.1-forge-47.2.0")
        self.assertEqual(result.instance.base_mc, "1.20.1")
        self.assertEqual(self.install_loader_calls,
                         [("forge", "1.20.1", "47.2.0")])

    def test_import_neoforge(self):
        manifest = self.make_manifest(
            dependencies={"minecraft": "1.21.1", "neoforge": "21.1.100"})
        package = self.write_pack("neo.mrpack", manifest=manifest)
        result = self.import_pack(package, "neo-test")
        self.assertEqual(result.instance.loader, "neoforge")
        self.assertEqual(result.instance.mc_version, "neoforge-21.1.100")
        self.assertEqual(result.instance.base_mc, "1.21.1")
        self.assertEqual(self.install_loader_calls,
                         [("neoforge", "1.21.1", "21.1.100")])

        legacy = self.make_manifest(
            name="Legacy Neo",
            dependencies={"minecraft": "1.20.1", "neoforge": "47.2.0"})
        package2 = self.write_pack("neo-legacy.mrpack", manifest=legacy)
        result2 = self.import_pack(package2, "neo-legacy")
        self.assertEqual(result2.instance.loader, "neoforge")
        self.assertEqual(result2.instance.mc_version, "1.20.1-forge-47.2.0")
        self.assertIn(("neoforge", "1.20.1", "47.2.0"),
                      self.install_loader_calls)

    def test_import_vanilla(self):
        manifest = self.make_manifest(
            name="Vanilla Pack",
            dependencies={"minecraft": "1.21.1"})
        package = self.write_pack("vanilla.mrpack", manifest=manifest)
        result = self.import_pack(package, "vanilla-test")
        self.assertEqual(result.instance.loader, "vanilla")
        self.assertEqual(result.instance.mc_version, "1.21.1")
        self.assertEqual(result.instance.base_mc, "1.21.1")
        self.assertEqual(self.install_vanilla_calls, ["1.21.1"])
        self.assertEqual(self.install_loader_calls, [])
        self.assertEqual(result.downloaded_files, 0)
        self.assertEqual(result.applied_overrides, 0)

    def test_import_quilt_rejected(self):
        manifest = self.make_manifest(
            dependencies={"minecraft": "1.20.1", "quilt-loader": "0.26.0"})
        package = self.write_pack("quilt.mrpack", manifest=manifest)
        with self.assertRaises(mrpack.MrpackError) as cm:
            self.import_pack(package, "quilt-test")
        self.assertIn("Quilt", str(cm.exception))
        self.assertIn("не поддерживается", str(cm.exception))
        self.assertFalse((self.instances / "quilt-test").exists())
        self.assertEqual(self.install_vanilla_calls, [])
        self.assertEqual(self.install_loader_calls, [])

    def test_import_env_required_optional_unsupported(self):
        urls = {
            "required": "https://cdn.modrinth.com/data/req.jar",
            "req_env": "https://cdn.modrinth.com/data/req_env.jar",
            "optional_a": "https://cdn.modrinth.com/data/optional_a.jar",
            "optional_b": "https://cdn.modrinth.com/data/optional_b.jar",
            "unsupported": "https://cdn.modrinth.com/data/unsupported.jar",
        }
        contents = {k: f"content-{k}".encode() for k in urls}
        manifest = self.make_manifest(
            files=[
                self.file_entry("mods/required.jar", contents["required"],
                                urls["required"]),
                self.file_entry(
                    "mods/req_env.jar", contents["req_env"], urls["req_env"],
                    env={"client": "required", "server": "unsupported"}),
                self.file_entry(
                    "mods/optional_a.jar", contents["optional_a"],
                    urls["optional_a"], env={"client": "optional"}),
                self.file_entry(
                    "mods/optional_b.jar", contents["optional_b"],
                    urls["optional_b"], include_size=False,
                    env={"client": "optional", "server": "required"}),
                self.file_entry(
                    "mods/unsupported.jar", contents["unsupported"],
                    urls["unsupported"],
                    env={"client": "unsupported", "server": "required"}),
            ])
        package = self.write_pack("env.mrpack", manifest=manifest)

        def fresh_session():
            s = FakeSession()
            for name, url in urls.items():
                s.add(url, contents[name])
            return s

        session1 = fresh_session()
        result = self.import_pack(package, "env-none",
                                  session=session1, include_optional=[])
        base = self.instances / "env-none" / "mods"
        self.assertTrue((base / "required.jar").is_file())
        self.assertTrue((base / "req_env.jar").is_file())
        self.assertFalse((base / "optional_a.jar").exists())
        self.assertFalse((base / "optional_b.jar").exists())
        self.assertFalse((base / "unsupported.jar").exists())
        self.assertEqual(result.downloaded_files, 2)
        self.assertEqual(result.skipped_files, 3)
        self.assertEqual(
            [c["url"] for c in session1.calls],
            [urls["required"], urls["req_env"]])

        session2 = fresh_session()
        result2 = self.import_pack(
            package, "env-one", session=session2,
            include_optional=["mods/optional_a.jar"])
        base2 = self.instances / "env-one" / "mods"
        self.assertTrue((base2 / "required.jar").is_file())
        self.assertTrue((base2 / "optional_a.jar").is_file())
        self.assertFalse((base2 / "optional_b.jar").exists())
        self.assertFalse((base2 / "unsupported.jar").exists())
        self.assertEqual(result2.downloaded_files, 3)
        self.assertEqual(result2.skipped_files, 2)

        session3 = fresh_session()
        result3 = self.import_pack(package, "env-all", session=session3,
                                   include_optional=None)
        base3 = self.instances / "env-all" / "mods"
        self.assertTrue((base3 / "optional_a.jar").is_file())
        self.assertTrue((base3 / "optional_b.jar").is_file())
        self.assertFalse((base3 / "unsupported.jar").exists())
        self.assertEqual(result3.downloaded_files, 4)
        self.assertEqual(result3.skipped_files, 1)

    def test_import_overrides_priority_and_server_ignored(self):
        url = "https://cdn.modrinth.com/data/shared.jar"
        self.session.add(url, b"downloaded")
        manifest = self.make_manifest(files=[self.file_entry(
            "config/shared.txt", b"downloaded", url)])
        package = self.write_pack(
            "overrides.mrpack", manifest=manifest,
            entries=[
                ("overrides/config/shared.txt", b"base"),
                ("overrides/config/base_only.txt", b"base-only"),
                ("client-overrides/config/shared.txt", b"client-wins"),
                ("client-overrides/custom/deep/nested.txt", b"nested"),
                ("server-overrides/config/server_only.txt", b"server"),
            ])
        info = mrpack.inspect_mrpack(package)
        self.assertEqual(info.overrides_count, 4)
        details = []
        result = self.import_pack(package, "overrides-test",
                                  detail=details.append)
        inst_path = self.instances / "overrides-test"
        self.assertEqual((inst_path / "config" / "shared.txt").read_bytes(),
                         b"client-wins")
        self.assertEqual(
            (inst_path / "config" / "base_only.txt").read_bytes(), b"base-only")
        self.assertEqual(
            (inst_path / "custom" / "deep" / "nested.txt").read_bytes(),
            b"nested")
        self.assertFalse((inst_path / "config" / "server_only.txt").exists())
        self.assertFalse((inst_path / "server-overrides").exists())
        self.assertEqual(result.downloaded_files, 1)
        self.assertEqual(result.applied_overrides, 4)
        self.assertEqual(result.skipped_files, 0)
        joined = "\n".join(details)
        self.assertIn("config/base_only.txt", joined)

    def test_import_hash_mismatch_rolls_back(self):
        url1 = "https://cdn.modrinth.com/data/badsha1.jar"
        url2 = "https://cdn.modrinth.com/data/badsha512.jar"
        content = b"payload"
        self.session.add(url1, content)
        self.session.add(url2, content)

        manifest1 = self.make_manifest(files=[self.file_entry(
            "mods/a.jar", content, url1, sha1_value="0" * 40)])
        package1 = self.write_pack("badsha1.mrpack", manifest=manifest1)
        with self.assertRaises(mrpack.MrpackError) as cm:
            self.import_pack(package1, "bad-sha1")
        self.assertIn("контрольная сумма", str(cm.exception))
        self.assertIn("mods/a.jar", str(cm.exception))
        self.assertFalse((self.instances / "bad-sha1").exists())
        self.assertIsNone(instmod.repo().get("bad-sha1"))

        manifest2 = self.make_manifest(files=[self.file_entry(
            "mods/b.jar", content, url2, sha512_value="0" * 128)])
        package2 = self.write_pack("badsha512.mrpack", manifest=manifest2)
        with self.assertRaises(mrpack.MrpackError) as cm:
            self.import_pack(package2, "bad-sha512")
        self.assertIn("контрольная сумма", str(cm.exception))
        self.assertIn("mods/b.jar", str(cm.exception))
        self.assertFalse((self.instances / "bad-sha512").exists())
        self.assertIsNone(instmod.repo().get("bad-sha512"))

    def test_download_fallback_and_unavailable(self):
        c1 = b"first"
        c2 = b"second"
        bad_url = "https://cdn.modrinth.com/data/404.jar"
        good_url = "https://cdn.modrinth.com/data/good.jar"
        wrong_hash_url = "https://cdn.modrinth.com/data/wronghash.jar"
        good_url2 = "https://cdn.modrinth.com/data/good2.jar"
        self.session.add(bad_url, b"not found", status=404)
        self.session.add(good_url, c1)
        self.session.add(wrong_hash_url, b"WRONG!")
        self.session.add(good_url2, c2)
        manifest = self.make_manifest(files=[
            self.file_entry("mods/fallback.jar", c1, [bad_url, good_url]),
            self.file_entry("mods/fallback2.jar", c2,
                            [wrong_hash_url, good_url2]),
        ])
        package = self.write_pack("fallback.mrpack", manifest=manifest)
        result = self.import_pack(package, "fallback-test")
        inst = self.instances / "fallback-test" / "mods"
        self.assertEqual((inst / "fallback.jar").read_bytes(), c1)
        self.assertEqual((inst / "fallback2.jar").read_bytes(), c2)
        self.assertEqual(result.downloaded_files, 2)
        self.assertEqual(
            [c["url"] for c in self.session.calls],
            [bad_url, good_url, wrong_hash_url, good_url2])

        fail_session = FakeSession()
        fail_session.add("https://cdn.modrinth.com/fail1.jar", b"", status=500)
        fail_session.add("https://cdn.modrinth.com/fail2.jar", b"", status=404)
        fail_manifest = self.make_manifest(files=[self.file_entry(
            "mods/fail.jar", b"x",
            ["https://cdn.modrinth.com/fail1.jar",
             "https://cdn.modrinth.com/fail2.jar"])])
        fail_package = self.write_pack("fail.mrpack", manifest=fail_manifest)
        with self.assertRaises(mrpack.MrpackError) as cm:
            self.import_pack(fail_package, "fail-test", session=fail_session)
        message = str(cm.exception)
        self.assertIn("mods/fail.jar", message)
        self.assertIn("HTTP 500", message)
        self.assertIn("HTTP 404", message)
        self.assertFalse((self.instances / "fail-test").exists())
        self.assertIsNone(instmod.repo().get("fail-test"))

        no_url_manifest = self.make_manifest(files=[self.file_entry(
            "mods/nourl.jar", b"x",
            ["http://cdn.modrinth.com/a.jar",
             "https://evil.example/a.jar"])])
        no_url_package = self.write_pack("nourl.mrpack",
                                         manifest=no_url_manifest)
        with self.assertRaises(mrpack.MrpackError) as cm:
            self.import_pack(no_url_package, "nourl-test")
        self.assertIn("mods/nourl.jar", str(cm.exception))
        self.assertIn("допустимых ссылок", str(cm.exception))
        self.assertFalse((self.instances / "nourl-test").exists())

        net_session = FakeSession()
        conn_manifest = self.make_manifest(files=[self.file_entry(
            "mods/net.jar", b"x",
            ["https://cdn.modrinth.com/network-down.jar"])])
        conn_package = self.write_pack("net.mrpack", manifest=conn_manifest)
        with self.assertRaises(mrpack.MrpackError) as cm:
            self.import_pack(conn_package, "net-test", session=net_session)
        self.assertIn("mods/net.jar", str(cm.exception))
        self.assertIn("network-down.jar", str(cm.exception))
        self.assertFalse((self.instances / "net-test").exists())

    def test_redirects_and_size_validation(self):
        final_content = b"final-content"
        start = "https://cdn.modrinth.com/start"
        middle = "https://github.com/redirect"
        final = "https://objects.githubusercontent.com/final.jar"
        self.session.add_redirect(start, middle, status=302)
        self.session.add_redirect(middle, final, status=301)
        self.session.add(final, final_content)
        manifest = self.make_manifest(files=[self.file_entry(
            "mods/redirect.jar", final_content, start)])
        package = self.write_pack("redirect.mrpack", manifest=manifest)
        result = self.import_pack(package, "redirect-test")
        self.assertEqual(result.downloaded_files, 1)
        self.assertEqual(
            (self.instances / "redirect-test" / "mods" /
             "redirect.jar").read_bytes(), final_content)
        self.assertEqual([c["url"] for c in self.session.calls],
                         [start, middle, final])
        self.assertTrue(all(not c["allow_redirects"]
                            for c in self.session.calls))

        bad_session = FakeSession()
        bad_start = "https://cdn.modrinth.com/bad-redirect"
        bad_session.add_redirect(bad_start, "https://localhost/evil.jar")
        bad_manifest = self.make_manifest(files=[self.file_entry(
            "mods/badredirect.jar", b"x", bad_start)])
        bad_package = self.write_pack("badredirect.mrpack",
                                      manifest=bad_manifest)
        with self.assertRaises(mrpack.MrpackError) as cm:
            self.import_pack(bad_package, "badredirect-test",
                             session=bad_session)
        self.assertIn("mods/badredirect.jar", str(cm.exception))
        self.assertIn("Домен", str(cm.exception))
        self.assertNotIn("localhost", [c["url"] for c in bad_session.calls])

        http_session = FakeSession()
        http_start = "https://cdn.modrinth.com/http-redirect"
        http_session.add_redirect(http_start, "http://cdn.modrinth.com/a.jar")
        http_package = self.write_pack(
            "httpredirect.mrpack",
            manifest=self.make_manifest(files=[self.file_entry(
                "mods/http.jar", b"x", http_start)]))
        with self.assertRaises(mrpack.MrpackError) as cm:
            self.import_pack(http_package, "httpredirect-test",
                             session=http_session)
        self.assertIn("HTTPS", str(cm.exception))

        loop_session = FakeSession()
        for i in range(6):
            url = ("https://cdn.modrinth.com/loop0" if i == 0
                   else f"https://cdn.modrinth.com/loop{i}")
            nxt = f"https://cdn.modrinth.com/loop{i + 1}"
            loop_session.add_redirect(url, nxt)
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack._request_follow(loop_session,
                                   "https://cdn.modrinth.com/loop0")
        self.assertIn("перенаправлен", str(cm.exception))

        no_loc = FakeSession()
        no_loc.add("https://cdn.modrinth.com/nolocation", b"", status=302,
                   headers={})
        with self.assertRaises(mrpack.MrpackError) as cm:
            mrpack._request_follow(no_loc,
                                   "https://cdn.modrinth.com/nolocation")
        self.assertIn("некорректное перенаправление", str(cm.exception))

        size_session = FakeSession()
        size_url = "https://cdn.modrinth.com/size.jar"
        size_session.add(size_url, b"12345")
        size_package = self.write_pack(
            "size.mrpack",
            manifest=self.make_manifest(files=[self.file_entry(
                "mods/size.jar", b"12345", size_url, file_size=100)]))
        with self.assertRaises(mrpack.MrpackError) as cm:
            self.import_pack(size_package, "size-test", session=size_session)
        self.assertIn("размер файла", str(cm.exception))
        self.assertFalse((self.instances / "size-test").exists())

        stream_session = FakeSession()
        stream_url = "https://cdn.modrinth.com/stream.jar"
        stream_session.add(stream_url, b"", headers={},
                           chunks=[b"1234", b"5678"])
        stream_package = self.write_pack(
            "stream.mrpack",
            manifest=self.make_manifest(files=[self.file_entry(
                "mods/stream.jar", b"1234", stream_url, file_size=4)]))
        with self.assertRaises(mrpack.MrpackError) as cm:
            self.import_pack(stream_package, "stream-test",
                             session=stream_session)
        self.assertIn("размер файла", str(cm.exception))
        self.assertFalse((self.instances / "stream-test").exists())

    def test_duplicate_instance_name(self):
        existing = instmod.repo().create("existing", "1.20.1", "vanilla")
        meta = self.instances / "existing" / "instance.json"
        before = meta.read_bytes()
        manifest = self.make_manifest()
        package = self.write_pack("dupname.mrpack", manifest=manifest)
        with self.assertRaises(mrpack.InstanceExistsError) as cm:
            self.import_pack(package, "existing")
        self.assertIn("existing", str(cm.exception))
        self.assertEqual(meta.read_bytes(), before)
        self.assertEqual(existing.id, "existing")
        self.assertEqual(self.install_vanilla_calls, [])

        orphan = self.instances / "orphan"
        orphan.mkdir()
        marker = orphan / "keep.txt"
        marker.write_text("keep", encoding="utf-8")
        with self.assertRaises(mrpack.InstanceExistsError) as cm:
            self.import_pack(package, "orphan")
        self.assertIn("orphan", str(cm.exception))
        self.assertEqual(marker.read_text(encoding="utf-8"), "keep")
        self.assertFalse((orphan / "instance.json").exists())
        self.assertEqual(self.install_vanilla_calls, [])

        with self.assertRaises(mrpack.MrpackError) as cm:
            self.import_pack(package, "///")
        self.assertIn("Некорректное имя", str(cm.exception))
        names = sorted(p.name for p in self.instances.iterdir())
        self.assertEqual(names, ["existing", "orphan"])

    def test_installation_errors_and_rollback(self):
        manifest = self.make_manifest(dependencies={"minecraft": "1.20.1"})
        package = self.write_pack("mc-fail.mrpack", manifest=manifest)
        self.vanilla_error = "mc-install-boom"
        with self.assertRaises(mrpack.MrpackError) as cm:
            self.import_pack(package, "mc-fail")
        message = str(cm.exception)
        self.assertIn("Minecraft 1.20.1", message)
        self.assertIn("mc-install-boom", message)
        self.assertFalse((self.instances / "mc-fail").exists())
        self.assertIsNone(instmod.repo().get("mc-fail"))
        self.assertEqual(self.install_loader_calls, [])
        self.vanilla_error = ""

        self.vanilla_noop = True
        with self.assertRaises(mrpack.MrpackError) as cm:
            self.import_pack(package, "mc-missing")
        self.assertIn("не установлен после завершения установки",
                      str(cm.exception))
        self.assertFalse((self.instances / "mc-missing").exists())
        self.assertIsNone(instmod.repo().get("mc-missing"))
        self.vanilla_noop = False

        loader_manifest = self.make_manifest(
            dependencies={"minecraft": "1.20.1", "fabric-loader": "0.16.5"})
        loader_package = self.write_pack("loader-fail.mrpack",
                                         manifest=loader_manifest)
        self.loader_error = "loader-install-boom"
        with self.assertRaises(mrpack.MrpackError) as cm:
            self.import_pack(loader_package, "loader-fail")
        message = str(cm.exception)
        self.assertIn("Fabric 0.16.5", message)
        self.assertIn("loader-install-boom", message)
        self.assertFalse((self.instances / "loader-fail").exists())
        self.assertIsNone(instmod.repo().get("loader-fail"))
        self.loader_error = ""

        self.loader_noop = True
        with self.assertRaises(mrpack.MrpackError) as cm:
            self.import_pack(loader_package, "loader-missing")
        self.assertIn("не найдена в папке versions", str(cm.exception))
        self.assertFalse((self.instances / "loader-missing").exists())
        self.assertIsNone(instmod.repo().get("loader-missing"))
        self.loader_noop = False

        url = "https://cdn.modrinth.com/data/file.jar"
        self.session.add(url, b"data")
        ov_manifest = self.make_manifest(files=[self.file_entry(
            "mods/file.jar", b"data", url)])
        ov_package = self.write_pack("ov-fail.mrpack", manifest=ov_manifest)
        with mock.patch.object(mrpack, "_apply_overrides",
                               side_effect=RuntimeError("override-boom")):
            with self.assertRaises(mrpack.MrpackError) as cm:
                self.import_pack(ov_package, "ov-fail")
        self.assertIn("override-boom", str(cm.exception))
        self.assertFalse((self.instances / "ov-fail").exists())
        self.assertIsNone(instmod.repo().get("ov-fail"))

    def test_cancellation_and_cleanup(self):
        url1 = "https://cdn.modrinth.com/data/c1.jar"
        url2 = "https://cdn.modrinth.com/data/c2.jar"
        self.session.add(url1, b"one")
        self.session.add(url2, b"two")
        manifest = self.make_manifest(files=[
            self.file_entry("mods/one.jar", b"one", url1),
            self.file_entry("mods/two.jar", b"two", url2),
        ])
        package = self.write_pack("cancel.mrpack", manifest=manifest)

        with self.assertRaises(mrpack.OperationCancelled):
            self.import_pack(package, "cancel0", cancelled=lambda: True)
        self.assertFalse((self.instances / "cancel0").exists())
        self.assertEqual(self.install_vanilla_calls, [])

        state = {"cancel": False}

        def on_progress(done, total, percent):
            if total == 2 and done >= 1:
                state["cancel"] = True

        with self.assertRaises(mrpack.OperationCancelled):
            self.import_pack(package, "cancel1", progress=on_progress,
                             cancelled=lambda: state["cancel"])
        self.assertFalse((self.instances / "cancel1").exists())
        self.assertIsNone(instmod.repo().get("cancel1"))
        self.assertEqual(len(self.session.calls), 1)

    def test_path_traversal_import_does_not_create_instance(self):
        cases = [
            "../evil.txt",
            "/tmp/evil-absolute.txt",
            "C:/evil.txt",
            "C:\\evil.txt",
            "mods/../../evil.txt",
        ]
        for raw_path in cases:
            with self.subTest(raw_path):
                manifest = self.make_manifest(files=[self.file_entry(
                    raw_path, b"x", "https://cdn.modrinth.com/evil.jar")])
                package = self.write_pack("evilpath.mrpack", manifest=manifest)
                with self.assertRaises(mrpack.MrpackError):
                    self.import_pack(package, "evil-instance")
                self.assertFalse((self.instances / "evil-instance").exists())
                self.assertFalse((self.instances / "evil.txt").exists())
                self.assertFalse((self.root / "evil.txt").exists())
                self.assertEqual(self.install_vanilla_calls, [])


if __name__ == "__main__":
    unittest.main()
